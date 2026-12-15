"""Command line.

python -m app.cli refresh [--store SLUG]   read stores now
python -m app.cli reclassify               re-apply category rules and grouping, no network
"""

import argparse
import logging
import sys

from app.categories import load_rules
from app.connectors import build_connectors
from app.db import make_engine, make_session_factory
from app.http import PoliteClient
from app.ingest import reclassify_all, refresh_all
from app.settings import get_settings
from app.store_config import load_store_configs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    refresh = sub.add_parser("refresh", help="actualiza precios ahora")
    refresh.add_argument("--store", help="solo esta tienda (slug)")
    sub.add_parser("reclassify", help="vuelve a aplicar categorías y agrupación")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = get_settings()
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
        results = refresh_all(session_factory, configs, build_connectors(client), rules)

    for r in results:
        if r.ok:
            print(f"OK    {r.store_slug}: {r.listings_seen} publicaciones, {r.readings_saved} precios")
        else:
            flag = " (con problemas)" if r.has_problems else ""
            print(f"FALLA {r.store_slug}{flag}: {r.error}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
