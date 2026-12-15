from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db_session import get_db
from app.models import Listing, Store
from app.web import router

# No published API schema: the site is HTML pages, and the schema would only list routes.
app = FastAPI(title="Comparador de precios", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
app.include_router(router)

# Pages use no scripts; images come from the stores over https.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' https:; style-src 'self'; script-src 'none'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    # Behind Render the scheme is https (proxy headers); locally it is plain http.
    if request.url.scheme == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/stores")
def list_stores(db: Session = Depends(get_db)) -> list[dict]:
    counts = dict(
        db.execute(
            select(Listing.store_id, func.count()).where(Listing.available).group_by(Listing.store_id)
        ).all()
    )
    stores = db.scalars(select(Store).order_by(Store.name))
    return [
        {
            "slug": s.slug,
            "name": s.name,
            "platform": s.platform,
            "is_demo": s.is_demo,
            "has_problems": s.has_problems,
            "last_success_at": s.last_success_at,
            "available_listings": counts.get(s.id, 0),
        }
        for s in stores
    ]
