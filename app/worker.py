"""Background loop: a full update every REFRESH_INTERVAL_HOURS (6 by default).

The next run is computed from the last refresh saved in the database, so restarting
the container does not hit the stores again before it is due. Config and rules are
re-read on every run, so editing them needs no restart.

python -m app.worker
"""

import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.categories import load_rules
from app.connectors import build_connectors
from app.cycle import run_cycle
from app.demo import with_demo
from app.db import make_engine, make_session_factory, utcnow
from app.http import PoliteClient
from app.models import FetchRun, Store
from app.settings import get_settings
from app.store_config import load_store_configs
from app.telegram import TelegramSender

log = logging.getLogger("app.worker")
MAX_SLEEP_SECONDS = 15 * 60  # wake up regularly to re-check (e.g. after a manual refresh)


def seconds_until_due(session_factory: sessionmaker[Session], interval: timedelta, now: datetime) -> float:
    with session_factory() as session:
        # Only real stores: demo actions also record runs, but they are not a full update.
        last = session.scalar(
            select(func.max(FetchRun.started_at)).join(Store, Store.id == FetchRun.store_id).where(~Store.is_demo)
        )
    if last is None:
        return 0.0
    return max(0.0, (last + interval - now).total_seconds())


def run_once(session_factory: sessionmaker[Session]) -> None:
    settings = get_settings()
    configs = load_store_configs(settings.stores_file)
    rules = load_rules(settings.categories_file)
    send = TelegramSender(settings.telegram_bot_token, settings.telegram_chat_id)
    if not send.configured:
        log.warning("Telegram no está configurado: los avisos quedan pendientes hasta configurarlo")
    with PoliteClient(settings.user_agent, pause_seconds=settings.request_pause_seconds) as client:
        connectors = with_demo(build_connectors(client), configs, session_factory, settings.user_agent)
        result = run_cycle(session_factory, configs, connectors, rules, send, demo_url=f"{settings.public_base_url}/demo")
    for r in result.stores:
        if r.ok:
            log.info("OK %s: %d publicaciones, %d precios", r.store_slug, r.listings_seen, r.readings_saved)
        else:
            log.warning("FALLA %s%s: %s", r.store_slug, " (con problemas)" if r.has_problems else "", r.error)
    log.info("Avisos: %d nuevos, %d enviados, %d con error",
             result.alerts_created, result.alerts_sent, result.alerts_failed)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    interval = timedelta(hours=settings.refresh_interval_hours)
    session_factory = make_session_factory(make_engine(settings.database_url))
    log.info("Worker iniciado: actualiza cada %s horas", settings.refresh_interval_hours)
    while True:
        try:
            wait = seconds_until_due(session_factory, interval, utcnow())
            if wait > 0:
                log.info("Próxima actualización en %.0f minutos", wait / 60)
                time.sleep(min(wait, MAX_SLEEP_SECONDS))
                continue
            run_once(session_factory)
        except Exception:  # keep the loop alive; the next attempt comes after a pause
            log.exception("Falló la actualización")
            time.sleep(MAX_SLEEP_SECONDS)


if __name__ == "__main__":
    main()
