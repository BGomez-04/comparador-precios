"""Pages: home with search and filters, product page, favorites and admin login.

Reading is public. Every write (favorites, demo prices, logout) requires the admin key.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import tasks
from app.admin import AdminAuth, key_matches
from app.alerts import remove_favorite, save_favorite
from app.catalog import SORTS, Filters, apply_filters, load_cards, load_detail, product_offers, store_statuses
from app.categories import CATEGORY_LABELS, load_rules
from app.charts import history_svg
from app.db import utcnow
from app.db_session import get_db
from app.demo import ensure_seed, rebaseline_demo_favorites, refresh_demo, reset_prices, set_price
from app.formatting import clp, local_time
from app.models import Alert, DemoProduct, Favorite, Listing, Product, Store
from app.settings import get_settings
from app.store_config import StoreConfig, load_store_configs
from app.telegram import TelegramSender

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
    return AdminAuth(settings.admin_key, settings.cookie_secure, public_origin=settings.public_base_url)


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


# --- demo store ---------------------------------------------------------------------------


@dataclass
class DemoEnv:
    cfg: StoreConfig | None
    rules: list
    send: Callable[[str], None]
    user_agent: str
    demo_url: str


def get_demo_env() -> DemoEnv:
    settings = get_settings()
    cfg = next((c for c in load_store_configs(settings.stores_file) if c.is_demo), None)
    return DemoEnv(
        cfg=cfg,
        rules=load_rules(settings.categories_file),
        send=TelegramSender(settings.telegram_bot_token, settings.telegram_chat_id),
        user_agent=settings.user_agent,
        demo_url=f"{settings.public_base_url}/demo",
    )


def _demo_rows(db: Session, cfg: StoreConfig | None) -> list[tuple]:
    """(demo product, product id on the site or None, current offer or None, favorite or None)."""
    ensure_seed(db)
    db.commit()
    listings = {}
    if cfg is not None:
        listings = {
            l.external_id: l
            for l in db.scalars(select(Listing).join(Store, Store.id == Listing.store_id).where(Store.slug == cfg.slug))
        }
    rows = []
    for demo in db.scalars(select(DemoProduct).order_by(DemoProduct.id)):
        listing = listings.get(str(demo.variant_id))
        product_id = listing.product_id if listing else None
        offer = None
        favorite = None
        if product_id:
            offer = next((o for o in product_offers(db, product_id) if o.listing_id == listing.id), None)
            favorite = db.scalar(select(Favorite).where(Favorite.product_id == product_id))
        rows.append((demo, product_id, offer, favorite))
    return rows


@router.get("/demo", response_class=HTMLResponse)
def demo_page(request: Request, db: Session = Depends(get_db), auth: AdminAuth = Depends(get_auth),
              env: DemoEnv = Depends(get_demo_env), avisos: int | None = None, enviados: int | None = None,
              fallidos: int | None = None, estado: str = ""):
    demo_alerts = db.scalars(
        select(Alert).where(Alert.is_demo).order_by(Alert.created_at.desc(), Alert.id.desc()).limit(10)
    ).all()
    return templates.TemplateResponse(
        request, "demo.html",
        {**_store_context(db, request, auth), "q": "", "enabled": env.cfg is not None,
         "rows": _demo_rows(db, env.cfg), "alerts": demo_alerts,
         "result": None if avisos is None else (avisos, enviados or 0, fallidos or 0),
         "estado": estado if estado in ("restablecido", "falla", "precio") else ""},
    )


def _run_demo(db: Session, env: DemoEnv) -> str:
    result = refresh_demo(_session_factory_of(db), env.cfg, env.rules, env.send, env.user_agent,
                          demo_url=env.demo_url)
    if not result.stores[0].ok:
        return urlencode({"estado": "falla"})
    return urlencode({"avisos": result.alerts_created, "enviados": result.alerts_sent,
                      "fallidos": result.alerts_failed})


@router.post("/demo/{demo_id}")
def demo_set_price(request: Request, demo_id: int, csrf: str = Form(""), precio: str = Form(""),
                   disponible: str = Form(""), db: Session = Depends(get_db),
                   auth: AdminAuth = Depends(get_auth), env: DemoEnv = Depends(get_demo_env)):
    if not auth.may_write(request, csrf):
        return _forbidden(request, db, auth)
    if env.cfg is None:
        raise HTTPException(status_code=404, detail="La tienda demo no está configurada")
    price = parse_price(precio)
    if price is None or price <= 0:
        return RedirectResponse("/demo?estado=precio", status_code=303)
    try:
        set_price(db, demo_id, price, available=disponible == "si")
    except LookupError:
        raise HTTPException(status_code=404, detail="Producto demo no encontrado") from None
    except ValueError:
        return RedirectResponse("/demo?estado=precio", status_code=303)
    db.commit()
    return RedirectResponse(f"/demo?{_run_demo(db, env)}", status_code=303)


@router.post("/demo-restablecer")
def demo_reset(request: Request, csrf: str = Form(""), db: Session = Depends(get_db),
               auth: AdminAuth = Depends(get_auth), env: DemoEnv = Depends(get_demo_env)):
    if not auth.may_write(request, csrf):
        return _forbidden(request, db, auth)
    if env.cfg is None:
        raise HTTPException(status_code=404, detail="La tienda demo no está configurada")
    ensure_seed(db)
    reset_prices(db)
    db.commit()
    _run_demo(db, env)
    rebaseline_demo_favorites(db)
    db.commit()
    return RedirectResponse("/demo?estado=restablecido", status_code=303)


def _session_factory_of(db: Session) -> sessionmaker[Session]:
    """A factory bound to the same engine as the request's session."""
    return sessionmaker(bind=db.get_bind(), expire_on_commit=False)


# --- update started from outside (scheduler) or from the admin page -------------------------


@router.post("/tareas/actualizar")
def task_update(request: Request, auth: AdminAuth = Depends(get_auth)):
    """For a scheduler: header 'Authorization: Bearer <ADMIN_KEY>'. Starts one update."""
    header = request.headers.get("authorization", "")
    token = header[len("Bearer "):] if header.startswith("Bearer ") else ""
    if not auth.enabled or auth.limiter.blocked() or not key_matches(auth.key, token[:500]):
        if auth.enabled and token:
            auth.limiter.failed()
        return JSONResponse({"estado": "no autorizado"}, status_code=401)
    state = tasks.start_update()
    status = {"iniciada": 202, "en curso": 409, "reciente": 200}[state]
    return JSONResponse({"estado": state}, status_code=status)


@router.post("/admin/actualizar", response_class=HTMLResponse)
def admin_update(request: Request, csrf: str = Form(""), db: Session = Depends(get_db),
                 auth: AdminAuth = Depends(get_auth)):
    if not auth.may_write(request, csrf):
        return _forbidden(request, db, auth)
    state = tasks.start_update()
    text = {
        "iniciada": "Actualización iniciada. Toma un par de minutos; recarga el catálogo después.",
        "en curso": "Ya hay una actualización en curso.",
        "reciente": "La última actualización fue hace menos de una hora. Se omite para no recargar a las tiendas.",
    }[state]
    return templates.TemplateResponse(
        request, "message.html",
        {**_store_context(db, request, auth), "q": "", "title": "Actualizar precios", "text": text, "link": "/"},
    )
