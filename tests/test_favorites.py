"""Favorites and alerts end to end against the database, with fake stores and a fake Telegram."""

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.alerts import MAX_SEND_ATTEMPTS, alert_text, remove_favorite, save_favorite
from app.categories import Rule
from app.connectors.base import RawListing
from app.cycle import run_alerts
from app.ingest import reclassify_all, refresh_store
from app.models import Alert, Favorite, Listing
from app.settings import Settings
from app.store_config import StoreConfig
from app.telegram import TelegramError, TelegramSender

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
RULES = [Rule(category="mouse", title_any=("mouse",))]
TOKEN = "123456:FAKE-token-for-tests"


def cfg(slug="tienda", is_demo=False):
    return StoreConfig(slug=slug, name=slug.title(), platform="vtex", base_url=f"https://{slug}.example",
                       categories=("/1/",), is_demo=is_demo)


def raw(external_id, title, price, available=True, store="tienda"):
    return RawListing(external_id=external_id, title=title, url=f"https://{store}.example/{external_id}/p",
                      brand="Logitech", price_clp=price if available else None, available=available)


class Prices:
    """A store whose next refresh returns the given listings."""

    def __init__(self):
        self.next = []

    def fetch(self, store):
        return iter(self.next)


class Inbox:
    def __init__(self):
        self.messages = []

    def __call__(self, text):
        self.messages.append(text)


@pytest.fixture
def world(session_factory):
    store = Prices()
    inbox = Inbox()
    clock = [T0]

    def refresh(*listings, slug="tienda", is_demo=False):
        store.next = list(listings)
        clock[0] += timedelta(hours=6)
        refresh_store(session_factory, cfg(slug, is_demo), store, RULES, now=clock[0])
        return run_alerts(session_factory, inbox, now=clock[0])

    return session_factory, refresh, inbox


def product_of(session_factory, external_id):
    with session_factory() as s:
        return s.scalar(select(Listing.product_id).where(Listing.external_id == external_id))


def favorite(session_factory, external_id, target=None):
    with session_factory() as s:
        save_favorite(s, product_of(session_factory, external_id), target, T0)
        s.commit()


def test_drop_sends_one_alert_with_old_and_new_price_percent_and_link(world):
    db, refresh, inbox = world
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    favorite(db, "g305")
    result = refresh(raw("g305", "Mouse Logitech G305 Negro", 45_000))
    assert (result.alerts_created, result.alerts_sent) == (1, 1)
    [message] = inbox.messages
    assert "Mouse Logitech G305 Negro" in message
    assert "$50.000 → $45.000 (-10%)" in message
    assert "https://tienda.example/g305/p" in message
    # Same price again: nothing new.
    refresh(raw("g305", "Mouse Logitech G305 Negro", 45_000))
    assert len(inbox.messages) == 1


def test_out_of_stock_and_back_is_not_an_alert(world):
    db, refresh, inbox = world
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    favorite(db, "g305")
    refresh(raw("g305", "Mouse Logitech G305 Negro", None, available=False))
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    assert inbox.messages == []


def test_failed_store_is_not_a_drop(world):
    db, refresh, inbox = world
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    favorite(db, "g305")
    refresh()  # empty catalog -> store refresh fails, previous price stays
    assert inbox.messages == []
    with db() as s:
        assert s.scalar(select(Favorite)).reference_price == 50_000


def test_target_alert_and_rearm(world):
    db, refresh, inbox = world
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    favorite(db, "g305", target=49_000)
    refresh(raw("g305", "Mouse Logitech G305 Negro", 48_900))
    refresh(raw("g305", "Mouse Logitech G305 Negro", 48_800))
    assert len(inbox.messages) == 1 and "Llegó a tu precio objetivo de $49.000" in inbox.messages[0]
    refresh(raw("g305", "Mouse Logitech G305 Negro", 49_500))
    refresh(raw("g305", "Mouse Logitech G305 Negro", 48_700))
    assert len(inbox.messages) == 2


def test_alert_uses_best_store_link(world):
    db, refresh, inbox = world
    refresh(raw("a", "Mouse Logitech G305 Negro", 50_000, store="tienda"))
    refresh(raw("b", "Mouse Logitech G305 Negro", 52_000, store="otra"), slug="otra")
    favorite(db, "a")
    assert product_of(db, "a") == product_of(db, "b")
    refresh(raw("b", "Mouse Logitech G305 Negro", 44_000, store="otra"), slug="otra")
    [message] = inbox.messages
    assert "Otra: $50.000 → $44.000 (-12%)" in message and "https://otra.example/b/p" in message


def test_demo_alert_is_marked(world):
    db, refresh, inbox = world
    refresh(raw("d", "Mouse Logitech G305 Negro", 50_000, store="demo"), slug="demo", is_demo=True)
    favorite(db, "d")
    refresh(raw("d", "Mouse Logitech G305 Negro", 40_000, store="demo"), slug="demo", is_demo=True)
    assert inbox.messages[0].startswith("[DEMO]")


def test_alert_text_is_plain_text():
    alert = Alert(product_name="<b>Mouse</b> *x*", store_name="T", is_demo=False, reasons="baja",
                  old_price=100, new_price=90, percent=10, url="https://t.example/p")
    assert "<b>Mouse</b> *x*" in alert_text(alert)  # sent without parse_mode: shown literally


def test_failed_send_is_retried_later_and_not_decided_twice(world):
    db, refresh, inbox = world
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    favorite(db, "g305")

    def down(text):
        raise TelegramError("Telegram respondió 502")

    store = Prices()
    store.next = [raw("g305", "Mouse Logitech G305 Negro", 45_000)]
    refresh_store(db, cfg(), store, RULES, now=T0 + timedelta(days=1))
    result = run_alerts(db, down, now=T0 + timedelta(days=1))
    assert (result.alerts_created, result.alerts_sent, result.alerts_failed) == (1, 0, 1)
    with db() as s:
        assert s.scalar(select(Alert)).last_error == "Telegram respondió 502"

    result = run_alerts(db, inbox, now=T0 + timedelta(days=1, hours=6))
    assert (result.alerts_created, result.alerts_sent) == (0, 1)
    assert len(inbox.messages) == 1


def test_sending_gives_up_after_the_limit(world):
    db, refresh, inbox = world
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    favorite(db, "g305")

    def down(text):
        raise RuntimeError("x")

    store = Prices()
    store.next = [raw("g305", "Mouse Logitech G305 Negro", 45_000)]
    refresh_store(db, cfg(), store, RULES, now=T0 + timedelta(days=1))
    for _ in range(MAX_SEND_ATTEMPTS + 2):
        run_alerts(db, down)
    with db() as s:
        assert s.scalar(select(Alert)).attempts == MAX_SEND_ATTEMPTS


def test_favorite_follows_its_listing_when_regrouped(session_factory):
    # A listing without model code gets its own product; a later rule change (here: new title)
    # makes it group with another store's listing. The favorite must survive.
    a, b = Prices(), Prices()
    a.next = [raw("a", "Mouse Logitech Inalámbrico Negro", 50_000)]
    refresh_store(session_factory, cfg(), a, RULES, now=T0)
    favorite(session_factory, "a", target=40_000)
    b.next = [raw("b", "Mouse Logitech G305 Negro", 52_000, store="otra")]
    refresh_store(session_factory, cfg("otra"), b, RULES, now=T0)
    with session_factory() as s:
        s.scalar(select(Listing).where(Listing.external_id == "a")).title = "Mouse Logitech G305 Negro"
        s.commit()
    reclassify_all(session_factory, RULES)
    with session_factory() as s:
        [fav] = s.scalars(select(Favorite)).all()
        assert fav.product_id == product_of(session_factory, "a") == product_of(session_factory, "b")
        assert fav.target_price == 40_000


def test_remove_favorite_keeps_alert_history(world):
    db, refresh, inbox = world
    refresh(raw("g305", "Mouse Logitech G305 Negro", 50_000))
    favorite(db, "g305")
    refresh(raw("g305", "Mouse Logitech G305 Negro", 40_000))
    with db() as s:
        remove_favorite(s, product_of(db, "g305"))
        s.commit()
        assert s.scalar(select(Favorite)) is None
        assert s.scalar(select(Alert)).favorite_id is None


# --- Telegram client -------------------------------------------------------------

def test_telegram_sends_plain_text_to_the_chat():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    TelegramSender(TOKEN, "42", transport=httpx.MockTransport(handler))("hola <b>")
    body = json.loads(seen[0].content)
    assert seen[0].url.path == f"/bot{TOKEN}/sendMessage"
    assert body["chat_id"] == "42" and body["text"] == "hola <b>" and "parse_mode" not in body


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(401, json={"ok": False, "description": "Unauthorized"}),
        lambda r: httpx.Response(500, text="oops"),
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("failed for " + str(r.url))),
    ],
)
def test_telegram_errors_never_contain_the_token(handler, caplog):
    sender = TelegramSender(TOKEN, "42", transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.DEBUG), pytest.raises(TelegramError) as info:
        sender("hola")
    assert TOKEN not in str(info.value) and "FAKE" not in info.value.safe_message
    # A wrapped httpx error (whose text holds the URL) must not be chained into the traceback.
    assert info.value.__cause__ is None
    assert info.value.__context__ is None or info.value.__suppress_context__
    assert TOKEN not in caplog.text
    assert TOKEN not in repr(sender)


def test_telegram_not_configured():
    with pytest.raises(TelegramError, match="no está configurado"):
        TelegramSender("", "")("hola")


def test_settings_repr_hides_secrets():
    s = Settings(database_url="postgresql://u:pw@h/db", user_agent="x", request_pause_seconds=1,
                 stores_file="s", categories_file="c", admin_key="adminsecret", telegram_bot_token=TOKEN)
    assert "adminsecret" not in repr(s) and TOKEN not in repr(s) and "pw@" not in repr(s)


# --- worker schedule ----------------------------------------------------------------------

def test_worker_runs_at_once_on_an_empty_database_then_waits_for_the_interval(session_factory):
    from app.worker import seconds_until_due

    interval = timedelta(hours=6)
    assert seconds_until_due(session_factory, interval, T0) == 0
    refresh_store(session_factory, cfg(), One(), RULES, now=T0)
    assert seconds_until_due(session_factory, interval, T0 + timedelta(hours=1)) == 5 * 3600
    assert seconds_until_due(session_factory, interval, T0 + timedelta(hours=7)) == 0


class One:
    def fetch(self, store):
        yield raw("g305", "Mouse Logitech G305 Negro", 50_000)
