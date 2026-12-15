from collections.abc import Iterator
from functools import lru_cache

from fastapi import Depends, FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.db import make_engine, make_session_factory
from app.models import Listing, Store
from app.settings import get_settings

app = FastAPI(title="Comparador de precios")


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return make_session_factory(make_engine(get_settings().database_url))


def get_db() -> Iterator[Session]:
    with _session_factory()() as session:
        yield session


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
