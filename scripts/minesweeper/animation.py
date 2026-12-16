"""Plan and draw the cursor, cascades and flag counter in a standalone SVG."""

from collections import Counter
from dataclasses import dataclass
from math import dist
import xml.etree.ElementTree as ET

from .board import Board


Position = tuple[int, int]
CYCLE_MS = 12_000
RESET_MS = CYCLE_MS - 50
MAX_CLICKS = 7


@dataclass(frozen=True)
class Timeline:
    """All times are milliseconds from the start of the same loop."""

    clicks: dict[Position, int]
    reveals: dict[Position, int]
    counts: dict[int, int]


def plan_animation(board: Board) -> Timeline:
    flags = sorted(pos for pos, day in board.grid.items() if day.date in board.flags)
    if not flags:
        return Timeline({}, {}, {0: 0})

    # Spread clicks across the flagged areas, avoiding repeated taps in a cluster.
    targets = [flags[0]]

    def nearest(pos: Position) -> float:
        return min(dist(pos, target) for target in targets)

    while len(targets) < MAX_CLICKS:
        candidate = max(flags, key=nearest)
        if nearest(candidate) < 3:
            break
        targets.append(candidate)

    clicks = {pos: 550 + i * 800 for i, pos in enumerate(sorted(targets))}
    reveals = {}
    increments = Counter()
    for pos, day in board.grid.items():
        flagged = day.date in board.flags
        if not flagged and (day.count or not board.sums[pos]):
            continue
        origin = min(clicks, key=lambda target: dist(pos, target))
        # Quantize the wave into 50 ms steps so adjacent cells share keyframes.
        delay = min(650, 50 * round(1.5 * dist(pos, origin)))
        reveals[pos] = clicks[origin] + delay
        if flagged:
            increments[reveals[pos]] += 1

    counts = {0: 0}
    total = 0
    for time, increment in sorted(increments.items()):
        total += increment
        counts[time] = total
    return Timeline(clicks, reveals, counts)


def _keyframes(name: str, frames: dict[int, str]) -> str:
    body = "".join(f"{time * 100 / CYCLE_MS:.3f}%{{{style}}}" for time, style in frames.items())
    return f"@keyframes {name}{{{body}}}"


def add_animation(root: ET.Element, timeline: Timeline, centers: dict[Position, tuple[float, float]],
                  ink: str, background: str) -> None:
    """Leave the completed board visible in static viewers and reduced-motion mode."""
    if not timeline.clicks:
        return

    rules = [f".reveal,.counter,.cursor,.pulse{{animation:{CYCLE_MS}ms ease-in-out infinite}}",
             ".counter{animation-timing-function:steps(1,end)}"]
    for start in sorted(set(timeline.reveals.values())):
        rules.append(f".at{start}{{animation-name:open{start}}}")
        rules.append(_keyframes(f"open{start}", {
            0: "opacity:0",
            start: "opacity:0;translate:0 -4px",
            start + 150: "opacity:1;translate:0 1px",
            start + 250: "opacity:1;translate:0 0",
            CYCLE_MS - 450: "opacity:1",
            RESET_MS: "opacity:0",
            CYCLE_MS: "opacity:0",
        }))

    starts = list(timeline.counts)
    for start, end in zip(starts, starts[1:] + [RESET_MS]):
        name = f"count{start}"
        rules.append(f".{name}{{animation-name:{name}}}")
        if start == 0:
            frames = {0: "opacity:1", end: "opacity:0", RESET_MS: "opacity:1", CYCLE_MS: "opacity:1"}
        else:
            frames = {0: "opacity:0", start: "opacity:1", end: "opacity:0", CYCLE_MS: "opacity:0"}
        rules.append(_keyframes(name, frames))

    rules.extend(_draw_cursor(root, timeline.clicks, centers, ink, background))
    ET.SubElement(root, "style").text = (
        "@media (prefers-reduced-motion:no-preference){\n" + "\n".join(rules) + "\n}"
    )


def _draw_cursor(root, clicks, centers, ink, background) -> list[str]:
    rules = []
    first_x, first_y = centers[next(iter(clicks))]
    motion = {0: f"opacity:0;transform:translate({first_x - 26}px,{first_y + 18}px)"}
    for pos, time in clicks.items():
        x, y = centers[pos]
        move = f"transform:translate({x + 2}px,{y + 2}px)"
        motion[time - 150] = f"opacity:1;{move}"
        motion[time] = f"opacity:1;{move} scale(.78)"
        motion[time + 160] = f"opacity:1;{move}"
        name = f"pulse{time}"
        ET.SubElement(root, "circle", {
            "class": f"pulse {name}", "cx": str(x), "cy": str(y), "r": "6",
            "fill": "none", "stroke": ink, "opacity": "0", "aria-hidden": "true",
        })
        rules.append(f".{name}{{animation-name:{name}}}")
        rules.append(_keyframes(name, {
            0: "opacity:0", time: "opacity:0;r:5px",
            time + 80: "opacity:.9", time + 470: "opacity:0;r:23px", CYCLE_MS: "opacity:0",
        }))

    motion[time + 550] = f"opacity:0;transform:translate({x + 12}px,{y + 16}px)"
    motion[CYCLE_MS] = "opacity:0"
    ET.SubElement(root, "path", {
        "class": "cursor", "d": "M0 0 V19 L5 14 L9 22 L13 20 L9 12 H16 Z",
        "fill": ink, "stroke": background, "stroke-width": "1.7", "stroke-linejoin": "round",
        "opacity": "0", "aria-hidden": "true",
    })
    rules.extend([".cursor{animation-name:move}", _keyframes("move", motion)])
    return rules
