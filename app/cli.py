"""Command line.

python -m app.cli refresh [--store SLUG]   read stores now, then check favorites and send alerts
python -m app.cli reclassify               re-apply category rules and grouping, no network
python -m app.cli telegram-test            send a test message to check the Telegram settings
"""

import argparse
import logging
import sys

from app.categories import load_rules
from app.connectors import build_connectors
from app.cycle import run_cycle
from app.demo import with_demo
from app.db import make_engine, make_session_factory
from app.http import PoliteClient
from app.ingest import reclassify_all
from app.settings import get_settings
from app.store_config import load_store_configs
from app.telegram import TelegramError, TelegramSender


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    refresh = sub.add_parser("refresh", help="actualiza precios ahora y revisa favoritos")
    refresh.add_argument("--store", help="solo esta tienda (slug)")
    sub.add_parser("reclassify", help="vuelve a aplicar categorías y agrupación")
    sub.add_parser("telegram-test", help="envía un mensaje de prueba por Telegram")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    send = TelegramSender(settings.telegram_bot_token, settings.telegram_chat_id)

    if args.command == "telegram-test":
        try:
            send("Prueba del comparador de precios: Telegram está bien configurado.")
        except TelegramError as exc:
            print(f"FALLA {exc.safe_message}", file=sys.stderr)
            return 1
        print("OK    mensaje de prueba enviado")
        return 0

    rules = load_rules(settings.categories_file)
    session_factory = make_session_factory(make_engine(settings.database_url))

    if args.command == "reclassify":
        count = reclassify_all(session_factory, rules)
        print(f"OK    {count} publicaciones reclasificadas y agrupadas")
        return 0

    configs = load_store_configs(settings.stores_file)
    if args.store:
        configs = [c for c in configs if c.slug == args.store]
        if not configs:
            print(f"No existe la tienda '{args.store}'", file=sys.stderr)
            return 2

    with PoliteClient(settings.user_agent, pause_seconds=settings.request_pause_seconds) as client:
        connectors = with_demo(build_connectors(client), configs, session_factory, settings.user_agent)
        result = run_cycle(session_factory, configs, connectors, rules, send, demo_url=f"{settings.public_base_url}/demo")

    for r in result.stores:
        if r.ok:
            print(f"OK    {r.store_slug}: {r.listings_seen} publicaciones, {r.readings_saved} precios")
        else:
            flag = " (con problemas)" if r.has_problems else ""
            print(f"FALLA {r.store_slug}{flag}: {r.error}")
    print(f"AVISOS {result.alerts_created} nuevos, {result.alerts_sent} enviados, {result.alerts_failed} con error")
    return 0 if all(r.ok for r in result.stores) else 1


if __name__ == "__main__":
    sys.exit(main())
