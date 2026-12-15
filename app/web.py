"""Public pages: home with search and filters, and the product page."""

import math
import re
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.catalog import SORTS, Filters, apply_filters, load_cards, load_detail, store_statuses
from app.categories import CATEGORY_LABELS
from app.charts import history_svg
from app.db_session import get_db
from app.formatting import clp, local_time

PAGE_SIZE = 48
MAX_SLOTS = 8

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["clp"] = clp
templates.env.filters["local_time"] = local_time
templates.env.globals["CATEGORY_LABELS"] = CATEGORY_LABELS
templates.env.globals["SORTS"] = SORTS

router = APIRouter()


def parse_price(value: str | None) -> int | None:
    """Accepts '20000', '20.000' or '$20.000'. Anything else is ignored."""
    digits = re.sub(r"[^\d]", "", value or "")
    if not digits or len(digits) > 9:
        return None
    return int(digits)


def _store_context(db: Session) -> dict:
    stores = store_statuses(db)
    slots = {s.name: (i % MAX_SLOTS) + 1 for i, s in enumerate(sorted(stores, key=lambda s: s.id))}
    last_update = max((s.last_success_at for s in stores if s.last_success_at), default=None)
    return {
        "stores": stores,
        "slots": slots,
        "problem_stores": [s for s in stores if s.has_problems],
        "last_update": last_update,
    }


@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    db: Session = Depends(get_db),
    q: str = "",
    categoria: str | None = None,
    tienda: list[str] = Query(default=[]),
    desde: str | None = None,
    hasta: str | None = None,
    orden: str = "precio",
    sin_stock: bool = False,
    pagina: int = 1,
):
    context = _store_context(db)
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
def product_page(request: Request, product_id: int, db: Session = Depends(get_db)):
    detail = load_detail(db, product_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    context = _store_context(db)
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
        },
    )


def _query_without(request: Request, *names: str) -> str:
    return urlencode([(k, v) for k, v in request.query_params.multi_items() if k not in names])
