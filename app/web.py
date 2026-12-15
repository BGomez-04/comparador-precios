"""Pages: home with search and filters, product page, favorites and admin login.

Reading is public. Every write (favorites, logout) requires the admin key.
"""

import math
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.admin import AdminAuth, key_matches
from app.alerts import remove_favorite, save_favorite
from app.catalog import SORTS, Filters, apply_filters, load_cards, load_detail, store_statuses
from app.categories import CATEGORY_LABELS
from app.charts import history_svg
from app.db import utcnow
from app.db_session import get_db
from app.formatting import clp, local_time
from app.models import Alert, Favorite, Product
from app.settings import get_settings

PAGE_SIZE = 48
MAX_SLOTS = 8

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["clp"] = clp
templates.env.filters["local_time"] = local_time
templates.env.globals["CATEGORY_LABELS"] = CATEGORY_LABELS
templates.env.globals["SORTS"] = SORTS

router = APIRouter()


@lru_cache
def get_auth() -> AdminAuth:
    settings = get_settings()
    return AdminAuth(settings.admin_key, settings.cookie_secure)


def parse_price(value: str | None) -> int | None:
    """Accepts '20000', '20.000' or '$20.000'. Anything else is ignored."""
    digits = re.sub(r"[^\d]", "", value or "")
    if not digits or len(digits) > 9:
        return None
    return int(digits)


def _store_context(db: Session, request: Request, auth: AdminAuth) -> dict:
    stores = store_statuses(db)
    slots = {s.name: (i % MAX_SLOTS) + 1 for i, s in enumerate(sorted(stores, key=lambda s: s.id))}
    last_update = max((s.last_success_at for s in stores if s.last_success_at), default=None)
    return {
        "is_admin": auth.is_admin(request),
        "csrf": auth.csrf_for(request),
        "current_path": request.url.path,
        "stores": stores,
        "slots": slots,
        "problem_stores": [s for s in stores if s.has_problems],
        "last_update": last_update,
    }


@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    db: Session = Depends(get_db),
    auth: AdminAuth = Depends(get_auth),
    q: str = "",
    categoria: str | None = None,
    tienda: list[str] = Query(default=[]),
    desde: str | None = None,
    hasta: str | None = None,
    orden: str = "precio",
    sin_stock: bool = False,
    pagina: int = 1,
):
    context = _store_context(db, request, auth)
    known_stores = {s.slug for s in context["stores"]}
    filters = Filters(
        q=q.strip()[:100],
        category=categoria if categoria in CATEGORY_LABELS else None,
        stores=frozenset(t for t in tienda if t in known_stores),
        min_price=parse_price(desde),
        max_price=parse_price(hasta),
        sort=orden if orden in SORTS else "precio",
        include_unavailable=sin_stock,
    )
    cards = load_cards(db)
    results = apply_filters(cards, filters)
    counts = {
        key: len(apply_filters(cards, replace(filters, category=key)))
        for key in CATEGORY_LABELS
    }
    pages = max(1, math.ceil(len(results) / PAGE_SIZE))
    page = min(max(1, pagina), pages)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            **context,
            "filters": filters,
            "q": filters.q,
            "results": results[(page - 1) * PAGE_SIZE : page * PAGE_SIZE],
            "total": len(results),
            "counts": counts,
            "page": page,
            "pages": pages,
            "query_without_page": _query_without(request, "pagina"),
            "query_without_category": _query_without(request, "categoria", "pagina"),
        },
    )


@router.get("/producto/{product_id}", response_class=HTMLResponse)
def product_page(request: Request, product_id: int, db: Session = Depends(get_db),
                 auth: AdminAuth = Depends(get_auth)):
    detail = load_detail(db, product_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    context = _store_context(db, request, auth)
    series = {name: [(p.read_at, p.price) for p in pts] for name, pts in detail.history.items()}
    readings = sorted(
        ((p.read_at, name, p.price) for name, pts in detail.history.items() for p in pts),
        reverse=True,
    )[:100]
    offers = sorted(detail.card.offers, key=lambda o: (o.price is None, o.price or 0, o.store_name))
    return templates.TemplateResponse(
        request,
        "product.html",
        {
            **context,
            "q": "",
            "product": detail.card,
            "offers": offers,
            "best": detail.card.best(),
            "lowest": detail.lowest,
            "chart": history_svg(series, context["slots"]),
            "series_names": [n for n in series if series[n]],
            "readings": readings,
            "favorite": db.scalar(select(Favorite).where(Favorite.product_id == product_id)),
        },
    )


def _query_without(request: Request, *names: str) -> str:
    return urlencode([(k, v) for k, v in request.query_params.multi_items() if k not in names])


# --- admin and favorites (every write needs the admin key) -------------------------


def _safe_next(value: str | None) -> str:
    """Only local paths, so the login form cannot redirect elsewhere."""
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


def _forbidden(request: Request, db: Session, auth: AdminAuth) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "message.html",
        {**_store_context(db, request, auth), "q": "", "title": "Necesitas la clave de administrador",
         "text": "Esta acción cambia datos del sitio. Ingresa la clave e inténtalo otra vez.",
         "link": "/admin"},
        status_code=403,
    )


@router.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request, db: Session = Depends(get_db), auth: AdminAuth = Depends(get_auth),
               next: str = "/", error: str = ""):
    return templates.TemplateResponse(
        request, "admin.html",
        {**_store_context(db, request, auth), "q": "", "enabled": auth.enabled, "next": _safe_next(next),
         "error": error if error in ("clave", "bloqueado") else ""},
    )


@router.post("/admin")
def admin_login(key: str = Form(""), next: str = Form("/"), auth: AdminAuth = Depends(get_auth)):
    target = _safe_next(next)
    if not auth.enabled:
        return RedirectResponse("/admin", status_code=303)
    if auth.limiter.blocked():
        return RedirectResponse(f"/admin?{urlencode({'error': 'bloqueado', 'next': target})}", status_code=303)
    if not key_matches(auth.key, key[:500]):
        auth.limiter.failed()
        return RedirectResponse(f"/admin?{urlencode({'error': 'clave', 'next': target})}", status_code=303)
    response = RedirectResponse(target, status_code=303)
    auth.login(response)
    return response


@router.post("/salir")
def admin_logout(request: Request, csrf: str = Form(""), auth: AdminAuth = Depends(get_auth)):
    response = RedirectResponse("/", status_code=303)
    if auth.may_write(request, csrf):
        auth.logout(response)
    return response


@router.post("/favoritos/{product_id}")
def favorite_save(request: Request, product_id: int, csrf: str = Form(""), objetivo: str = Form(""),
                  db: Session = Depends(get_db), auth: AdminAuth = Depends(get_auth)):
    if not auth.may_write(request, csrf):
        return _forbidden(request, db, auth)
    if db.get(Product, product_id) is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    save_favorite(db, product_id, parse_price(objetivo), utcnow())
    db.commit()
    return RedirectResponse(f"/producto/{product_id}", status_code=303)


@router.post("/favoritos/{product_id}/quitar")
def favorite_remove(request: Request, product_id: int, csrf: str = Form(""), volver: str = Form(""),
                    db: Session = Depends(get_db), auth: AdminAuth = Depends(get_auth)):
    if not auth.may_write(request, csrf):
        return _forbidden(request, db, auth)
    remove_favorite(db, product_id)
    db.commit()
    return RedirectResponse(_safe_next(volver) if volver else f"/producto/{product_id}", status_code=303)


@router.get("/favoritos", response_class=HTMLResponse)
def favorites_page(request: Request, db: Session = Depends(get_db), auth: AdminAuth = Depends(get_auth)):
    rows = []
    for favorite in db.scalars(select(Favorite).order_by(Favorite.created_at.desc())):
        detail = load_detail(db, favorite.product_id)
        if detail is not None:
            rows.append((favorite, detail.card, detail.card.best()))
    alerts = db.scalars(select(Alert).order_by(Alert.created_at.desc(), Alert.id.desc()).limit(30)).all()
    return templates.TemplateResponse(
        request, "favorites.html",
        {**_store_context(db, request, auth), "q": "", "rows": rows, "alerts": alerts},
    )
