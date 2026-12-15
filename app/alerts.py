"""When a favorite deserves an alert. Pure rules first, then the database side.

Rules (from the project spec):
- Reference: the price when the favorite was marked, then the price of the last alert.
- Alert when the price is at least 5% below the reference (integer maths).
- Alert when the price crosses the target, only while armed. It re-arms when the
  price goes back above the target.
- Never two alerts in a row for the same price.
- No stock, an error or a price <= 0 is not a drop: nothing changes.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog import product_offers
from app.formatting import clp
from app.models import Alert, Favorite, Product

DROP_PERCENT = 5
MAX_SEND_ATTEMPTS = 5


@dataclass(frozen=True)
class AlertState:
    reference_price: int | None
    target_price: int | None
    target_armed: bool
    last_price: int | None
    last_alert_price: int | None


@dataclass(frozen=True)
class Decision:
    reasons: tuple[str, ...]  # "baja" and/or "objetivo"
    old_price: int
    new_price: int
    percent: int  # whole percent below old_price, rounded down


def start_state(current: int | None, target: int | None) -> AlertState:
    current = _valid(current)
    return AlertState(
        reference_price=current,
        target_price=target,
        target_armed=_armed_for(current, target),
        last_price=current,
        last_alert_price=None,
    )


def with_target(state: AlertState, target: int | None, current: int | None) -> AlertState:
    """Change the target. A target below the current price can be crossed; one above cannot until it rises."""
    return replace(state, target_price=target, target_armed=_armed_for(_valid(current), target))


def evaluate(state: AlertState, current: int | None) -> tuple[AlertState, Decision | None]:
    current = _valid(current)
    if current is None:
        return state, None
    if state.reference_price is None:  # marked while out of stock: first price is the reference
        return replace(state, reference_price=current, last_price=current,
                       target_armed=_armed_for(current, state.target_price)), None

    target, armed = state.target_price, state.target_armed
    reasons = []
    if current * 100 <= state.reference_price * (100 - DROP_PERCENT):
        reasons.append("baja")
    if target is not None:
        if current > target:
            armed = True
        elif armed:
            reasons.append("objetivo")
            armed = False

    new_state = replace(state, target_armed=armed, last_price=current)
    if not reasons or current == state.last_alert_price:
        return new_state, None

    old = state.reference_price if "baja" in reasons else (state.last_price or state.reference_price)
    decision = Decision(tuple(reasons), old, current, max(0, (old - current) * 100 // old))
    return replace(new_state, reference_price=current, last_alert_price=current), decision


def _valid(price: int | None) -> int | None:
    return price if price is not None and price > 0 else None


def _armed_for(current: int | None, target: int | None) -> bool:
    return target is None or current is None or current > target


# --- database ---------------------------------------------------------------------


def _state(f: Favorite) -> AlertState:
    return AlertState(f.reference_price, f.target_price, f.target_armed, f.last_price, f.last_alert_price)


def _store_state(f: Favorite, s: AlertState) -> None:
    f.reference_price = s.reference_price
    f.target_price = s.target_price
    f.target_armed = s.target_armed
    f.last_price = s.last_price
    f.last_alert_price = s.last_alert_price


def _best_offer(session: Session, product_id: int):
    priced = [o for o in product_offers(session, product_id) if o.price is not None]
    return min(priced, key=lambda o: (o.price, o.store_name)) if priced else None


def save_favorite(session: Session, product_id: int, target: int | None, now: datetime) -> Favorite:
    """Mark a product as favorite, or change the target of an existing one."""
    best = _best_offer(session, product_id)
    current = best.price if best else None
    favorite = session.scalar(select(Favorite).where(Favorite.product_id == product_id))
    if favorite is None:
        favorite = Favorite(product_id=product_id, created_at=now)
        _store_state(favorite, start_state(current, target))
        session.add(favorite)
    else:
        _store_state(favorite, with_target(_state(favorite), target, current))
    session.flush()
    return favorite


def remove_favorite(session: Session, product_id: int) -> None:
    favorite = session.scalar(select(Favorite).where(Favorite.product_id == product_id))
    if favorite is not None:
        session.delete(favorite)
        session.flush()


def check_favorites(session: Session, now: datetime, demo_url: str | None = None) -> list[Alert]:
    """Evaluate every favorite against its current best price and save the alerts it produces.

    demo_url: link used for demo offers, whose store address is not a real site.
    """
    created = []
    for favorite in session.scalars(select(Favorite).order_by(Favorite.id)):
        best = _best_offer(session, favorite.product_id)
        state, decision = evaluate(_state(favorite), best.price if best else None)
        _store_state(favorite, state)
        if decision is None:
            continue
        product = session.get(Product, favorite.product_id)
        alert = Alert(
            favorite_id=favorite.id,
            product_id=favorite.product_id,
            product_name=product.name,
            store_name=best.store_name,
            is_demo=best.store_is_demo,
            reasons=",".join(decision.reasons),
            old_price=decision.old_price,
            new_price=decision.new_price,
            percent=decision.percent,
            target_price=favorite.target_price,
            url=demo_url if best.store_is_demo and demo_url else best.url,
            created_at=now,
            attempts=0,
        )
        session.add(alert)
        created.append(alert)
    session.flush()
    return created


def alert_text(alert: Alert) -> str:
    """Plain text (no Telegram formatting), so store content can never inject markup."""
    lines = []
    if alert.is_demo:
        lines.append("[DEMO] Precio de la tienda de demostración, no es real.")
    lines.append(f"Bajó de precio: {alert.product_name}")
    lines.append(f"{alert.store_name}: {clp(alert.old_price)} → {clp(alert.new_price)} (-{alert.percent}%)")
    if "objetivo" in alert.reasons.split(",") and alert.target_price:
        lines.append(f"Llegó a tu precio objetivo de {clp(alert.target_price)}.")
    lines.append(alert.url)
    return "\n".join(lines)


def send_pending(session: Session, send: Callable[[str], None], now: datetime) -> tuple[int, int]:
    """Send alerts not sent yet. A failure is recorded and retried next time, up to a limit.

    Returns (sent, failed).
    """
    sent = failed = 0
    pending = session.scalars(
        select(Alert)
        .where(Alert.sent_at.is_(None), Alert.attempts < MAX_SEND_ATTEMPTS)
        .order_by(Alert.id)
    ).all()
    for alert in pending:
        alert.attempts += 1
        try:
            send(alert_text(alert))
        except Exception as exc:  # recorded without details that could carry secrets
            alert.last_error = getattr(exc, "safe_message", type(exc).__name__)[:500]
            failed += 1
        else:
            alert.sent_at = now
            alert.last_error = None
            sent += 1
        session.flush()
    return sent, failed
