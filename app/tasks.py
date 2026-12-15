"""One update started from the web (hosting without a background worker, e.g. Render free).

A scheduler outside the app (GitHub Actions, every 6 hours) calls the protected
endpoint; the update runs in a background thread so the request returns at once.
Only one update runs at a time, and a call soon after the last update is skipped,
so repeated calls can never make the app hit the stores more often.
"""

import logging
import threading
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.db import utcnow
from app.db_session import _session_factory as _default_session_factory
from app.worker import run_once, seconds_until_due

log = logging.getLogger(__name__)

# Skip if the last update started less than this long ago.
MIN_GAP = timedelta(hours=1)

_lock = threading.Lock()


def _session_factory() -> sessionmaker[Session]:
    return _default_session_factory()


def _run_update(session_factory: sessionmaker[Session]) -> None:
    run_once(session_factory)


def _start(target: Callable[[], None]) -> None:
    threading.Thread(target=target, name="update", daemon=True).start()


def start_update() -> str:
    """Returns 'iniciada', 'en curso' or 'reciente'."""
    if not _lock.acquire(blocking=False):
        return "en curso"
    try:
        factory = _session_factory()
        if seconds_until_due(factory, MIN_GAP, utcnow()) > 0:
            _lock.release()
            return "reciente"
    except Exception:
        _lock.release()
        raise

    def job() -> None:
        try:
            _run_update(factory)
        except Exception:
            log.exception("Falló la actualización iniciada desde la web")
        finally:
            _lock.release()

    _start(job)
    return "iniciada"
