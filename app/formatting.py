from datetime import datetime
from zoneinfo import ZoneInfo

SANTIAGO = ZoneInfo("America/Santiago")


def clp(price: int | None) -> str:
    """46990 -> '$46.990'."""
    if price is None:
        return "—"
    return "$" + f"{price:,}".replace(",", ".")


def local_time(moment: datetime | None) -> str:
    """UTC in the database, Santiago time on screen."""
    if moment is None:
        return "—"
    return moment.astimezone(SANTIAGO).strftime("%d-%m-%Y %H:%M")


def local_date(moment: datetime, with_time: bool = False) -> str:
    return moment.astimezone(SANTIAGO).strftime("%d-%m %H:%M" if with_time else "%d-%m")
