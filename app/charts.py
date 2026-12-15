"""Price history as a small server-rendered SVG step chart (no JavaScript).

One step line per store. Colour follows the store (fixed slot per store), never
its rank. Each reading has a marker with a native tooltip; the page also shows
the same data as a table.
"""

from datetime import datetime

from markupsafe import Markup, escape

from app.formatting import clp, local_date, local_time

WIDTH, HEIGHT = 640, 220
LEFT, RIGHT, TOP, BOTTOM = 110, 150, 14, 34
LABEL_GAP = 22  # minimum vertical distance between end labels (fits the larger mobile font)


def history_svg(series: dict[str, list[tuple[datetime, int]]], slots: dict[str, int]) -> Markup | None:
    """series: store name -> [(read_at, price)] oldest first. slots: store name -> colour slot 1..3.

    Returns None when there is not enough history to draw a line.
    """
    points = [p for pts in series.values() for p in pts]
    times = sorted({t for t, _ in points})
    if len(times) < 2:
        return None

    t0, t1 = times[0].timestamp(), times[-1].timestamp()
    prices = [price for _, price in points]
    low, high = min(prices), max(prices)
    pad = max((high - low) * 0.1, low * 0.05, 1000)
    y_min, y_max = max(0, low - pad), high + pad
    plot_w, plot_h = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM

    def x(t: datetime) -> float:
        return LEFT + (t.timestamp() - t0) / (t1 - t0) * plot_w

    def y(price: int) -> float:
        return TOP + (y_max - price) / (y_max - y_min) * plot_h

    parts = [
        f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        f'aria-label="Historial de precios por tienda">'
    ]
    # Recessive grid with three price levels.
    for level in (low, (low + high) // 2, high) if high != low else (low,):
        ly = y(level)
        parts.append(f'<line class="gridline" x1="{LEFT}" x2="{LEFT + plot_w}" y1="{ly:.1f}" y2="{ly:.1f}"/>')
        parts.append(f'<text class="axis" x="{LEFT - 8}" y="{ly + 4:.1f}" text-anchor="end">{clp(level)}</text>')
    # Short ranges need the hour, or both ends read the same date.
    with_time = (t1 - t0) < 2 * 24 * 3600
    first, last = local_date(times[0], with_time), local_date(times[-1], with_time)
    parts.append(f'<text class="axis" x="{LEFT}" y="{HEIGHT - 8}">{escape(first)}</text>')
    parts.append(f'<text class="axis" x="{LEFT + plot_w}" y="{HEIGHT - 8}" text-anchor="end">{escape(last)}</text>')

    end_labels = []
    for name, pts in series.items():
        if not pts:
            continue
        slot = slots.get(name, 1)
        d = f"M{x(pts[0][0]):.1f},{y(pts[0][1]):.1f}"
        for t, price in pts[1:]:
            d += f" H{x(t):.1f} V{y(price):.1f}"
        parts.append(f'<path class="line s{slot}" d="{d}"/>')
        for t, price in pts:
            tip = f"{name} · {local_time(t)} · {clp(price)}"
            parts.append(
                f'<circle class="dot s{slot}" cx="{x(t):.1f}" cy="{y(price):.1f}" r="4">'
                f"<title>{escape(tip)}</title></circle>"
            )
        end_labels.append([y(pts[-1][1]), name, pts[-1][1]])

    # Direct labels at the right edge, nudged apart so they never overlap.
    end_labels.sort()
    for i in range(1, len(end_labels)):
        end_labels[i][0] = max(end_labels[i][0], end_labels[i - 1][0] + LABEL_GAP)
    for label_y, name, price in end_labels:
        parts.append(
            f'<text class="label" x="{LEFT + plot_w + 8}" y="{label_y + 4:.1f}">'
            f'{escape(name)}<tspan class="label-price"> {clp(price)}</tspan></text>'
        )
    parts.append("</svg>")
    return Markup("".join(parts))
