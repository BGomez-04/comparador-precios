"""One full update: read every store, decide alerts for favorites, send pending alerts.

Each step commits on its own: a store failing, or Telegram being down, never undoes
the prices already saved or the alerts already decided.
"""

import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from app.alerts import check_favorites, send_pending
from app.categories import Rule
from app.connectors.base import Connector
from app.db import utcnow
from app.ingest import RefreshResult, refresh_all
from app.store_config import StoreConfig

log = logging.getLogger(__name__)


@dataclass
class CycleResult:
    stores: list[RefreshResult] = field(default_factory=list)
    alerts_created: int = 0
    alerts_sent: int = 0
    alerts_failed: int = 0


def run_alerts(
    session_factory: sessionmaker[Session],
    send: Callable[[str], None],
    now: datetime | None = None,
    demo_url: str | None = None,
) -> CycleResult:
    result = CycleResult()
    now = now or utcnow()
    with session_factory() as session:
        result.alerts_created = len(check_favorites(session, now, demo_url))
        session.commit()
    with session_factory() as session:
        result.alerts_sent, result.alerts_failed = send_pending(session, send, now)
        session.commit()
    return result


def run_cycle(
    session_factory: sessionmaker[Session],
    configs: Iterable[StoreConfig],
    connectors: Mapping[str, Connector],
    rules: Sequence[Rule],
    send: Callable[[str], None],
    demo_url: str | None = None,
) -> CycleResult:
    stores = refresh_all(session_factory, configs, connectors, rules)
    try:
        result = run_alerts(session_factory, send, demo_url=demo_url)
    except Exception:
        log.exception("No se pudieron revisar los favoritos")
        result = CycleResult()
    result.stores = stores
    return result
