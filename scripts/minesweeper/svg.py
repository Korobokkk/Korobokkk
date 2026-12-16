"""Self-contained light and dark calendar images with a static fallback."""

import xml.etree.ElementTree as ET

from .animation import add_animation, plan_animation
from .board import Board, LEVELS, period_start


PALETTES = {
    "light": ("#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"),
    "dark": ("#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"),
}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def define_flag(root: ET.Element) -> None:
    """A 14-unit pennant with a contrasting rim on every shade of green."""
    flag = ET.SubElement(ET.SubElement(root, "defs"), "g", {"id": "flag"})
    ET.SubElement(flag, "path", {
        "d": "M9 2h1.6v8H13v2H6.5v-2H9z",
        "fill": "#18212c", "stroke": "#fff", "stroke-width": "1.2", "paint-order": "stroke",
    })
    ET.SubElement(flag, "path", {
        "d": "M9.8 1.3v7.2L1 5z", "fill": "#ff3547",
        "stroke": "#fff", "stroke-width": ".8", "stroke-linejoin": "round",
    })


def render_svg(board: Board, theme: str) -> str:
    grid, sums = board.grid, board.sums
    username, as_of = board.username, board.as_of
    flag_count = len(board.flags)
    timeline = plan_animation(board)
    # All days have tooltips, but only printed numbers affect the cell size.
    largest = max((sums[pos] for pos, day in grid.items() if day.count == 0), default=0)
    digits = len(str(largest))
    cell = max(14, 5 * digits + 4)
    gap, left, top = 3, 47, 66
    pitch = cell + gap
    columns = max(x for x, _ in grid) + 1
    width = left + columns * pitch - gap + 18
    height = top + 7 * pitch - gap + cell + 32
    palette = PALETTES[theme]
    ink = "#1f2328" if theme == "light" else "#e6edf3"
    muted = "#59636e" if theme == "light" else "#9198a1"
    background = "#ffffff" if theme == "light" else "#0d1117"
    border = "#d1d9e0" if theme == "light" else "#30363d"
    root = ET.Element("svg", {
        "xmlns": "http://www.w3.org/2000/svg", "viewBox": f"0 0 {width} {height}",
        "width": str(width), "height": str(height), "role": "img",
        "aria-labelledby": "calendar-title calendar-description",
        "data-username": username, "data-as-of": str(as_of), "data-flag-count": str(flag_count),
    })
    ET.SubElement(root, "title", {"id": "calendar-title"}).text = f"{username} · Contribution Minesweeper"
    ET.SubElement(root, "desc", {"id": "calendar-description"}).text = (
        f"GitHub contributions from {period_start(as_of)} to {as_of}. "
        "Green cells show activity. Numbers in empty cells sum the contributions "
        "in their eight surrounding cells. Red flags mark a daily selection of active days. "
        f"Flagged days: {flag_count}."
    )
    ET.SubElement(root, "rect", {
        "x": ".5", "y": ".5", "width": str(width - 1), "height": str(height - 1),
        "rx": "10", "fill": background, "stroke": border,
    })

    def text_at(x, y, value, size=13, fill=muted, **attrs):
        attributes = {
            "x": str(x), "y": str(y), "fill": fill, "font-size": str(size),
            "font-family": "system-ui, sans-serif", "dominant-baseline": "central", **attrs,
        }
        ET.SubElement(root, "text", attributes).text = str(value)

    define_flag(root)
    total = sum(day.count for day in grid.values())
    noun = "contribution" if total == 1 else "contributions"
    text_at(16, 23, f"{total:,} {noun} in the last 365 days", 18, ink, **{"font-weight": "600"})
    ET.SubElement(root, "use", {"href": "#flag", "transform": f"translate({width - 102} 12) scale(1.5)"})
    for start, count in timeline.counts.items():
        text_at(width - 76, 23, f"{count} {'flag' if count == 1 else 'flags'}", 15, ink,
                **{"font-weight": "600", "class": f"counter count{start}",
                   "opacity": "1" if count == flag_count else "0", "aria-hidden": "true"})

    # Prefer a full month over a short initial fragment. Keep the last
    # label inside the frame even when the month starts in the last week.
    start = period_start(as_of)
    labels = [(left + x * pitch, MONTHS[day.date.month - 1])
              for (x, _), day in sorted(grid.items())
              if day.date == start or day.date.day == 1]
    if len(labels) > 1 and labels[1][0] - labels[0][0] < 32:
        labels.pop(0)
    for x, label in labels:
        text_at(min(x, width - 38), top - 14, label)
    for row, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        text_at(12, top + row * pitch + cell / 2, label)

    square = {"width": str(cell), "height": str(cell), "rx": "2.5"}
    # Reserve 0.62 em per digit for a typical system monospace font.
    size = min(12, (cell - 1) / (0.62 * digits))
    centers = {}
    for (x, y), day in sorted(grid.items()):
        surrounding = sums[x, y]
        group = ET.SubElement(root, "g", {
            "data-date": day.date.isoformat(), "data-count": str(day.count),
            "data-level": day.level, "data-neighbor-sum": str(surrounding),
        })
        noun = "contribution" if day.count == 1 else "contributions"
        tooltip = ET.SubElement(group, "title")
        tooltip.text = (
            f"{day.date}: {day.count} {noun}. Surrounding contributions: {surrounding}."
        )
        px, py = left + x * pitch, top + y * pitch
        centers[x, y] = (px + cell / 2, py + cell / 2)
        ET.SubElement(group, "rect", {
            **square, "x": str(px), "y": str(py), "fill": palette[LEVELS.index(day.level)],
            "stroke": border, "stroke-width": ".4",
        })
        if day.date in board.flags:
            group.set("data-flagged", "true")
            tooltip.text += " Flagged."
            ET.SubElement(group, "use", {
                "class": f"reveal at{timeline.reveals[x, y]}",
                "href": "#flag", "transform": f"translate({px} {py}) scale({cell / 14:.4g})",
            })
        elif day.count == 0 and surrounding:
            ET.SubElement(group, "text", {
                "class": f"reveal at{timeline.reveals[x, y]}",
                "x": str(px + cell / 2), "y": str(py + cell / 2),
                "text-anchor": "middle", "dominant-baseline": "central",
                "font-size": f"{size:.1f}", "font-weight": "600", "fill": ink,
                "font-family": "ui-monospace, SFMono-Regular, Consolas, monospace",
            }).text = str(surrounding)

    footer_y = height - 16 - cell / 2
    text_at(16, footer_y, f"Updated {as_of} UTC")
    legend_x = width - 57 - 5 * pitch
    text_at(legend_x - 9, footer_y, "Less", **{"text-anchor": "end"})
    for i, color in enumerate(palette):
        ET.SubElement(root, "rect", {
            **square, "x": str(legend_x + i * pitch), "y": str(footer_y - cell / 2), "fill": color,
        })
    text_at(legend_x + 5 * pitch + 6, footer_y, "More")
    add_animation(root, timeline, centers, ink, background)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode") + "\n"
