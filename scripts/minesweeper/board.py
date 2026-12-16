"""Calendar geometry, contribution totals and daily flag placement."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from random import Random


LEVELS = (
    "NONE", "FIRST_QUARTILE", "SECOND_QUARTILE",
    "THIRD_QUARTILE", "FOURTH_QUARTILE",
)


@dataclass(frozen=True)
class Day:
    date: date
    count: int
    level: str


def period_start(as_of: date) -> date:
    return as_of - timedelta(days=364)


def build_grid(days: list[Day]) -> dict[tuple[int, int], Day]:
    start = min(day.date for day in days)
    sunday = start - timedelta(days=(start.weekday() + 1) % 7)
    return {((day.date - sunday).days // 7, (day.date.weekday() + 1) % 7): day for day in days}


def neighbor_sums(grid: dict[tuple[int, int], Day]) -> dict[tuple[int, int], int]:
    return {
        (x, y): sum(
            grid[(x + dx, y + dy)].count
            for dx in (-1, 0, 1) for dy in (-1, 0, 1)
            if (dx or dy) and (x + dx, y + dy) in grid
        )
        for x, y in grid
    }


@dataclass(frozen=True)
class FlagSnapshot:
    as_of: date
    count: int


@dataclass(frozen=True)
class Board:
    username: str
    as_of: date
    grid: dict[tuple[int, int], Day]
    sums: dict[tuple[int, int], int]
    flags: frozenset[date]


def choose_flags(days: list[Day], username: str, as_of: date,
                 previous: FlagSnapshot | None = None) -> frozenset[date]:
    """Sample active dates without replacement, keeping same-day reruns stable."""
    active = sorted(day.date for day in days if day.count > 0)
    n = len(active)
    if n <= 1:
        return frozenset(active)

    minimum = (n + 4) // 5  # Round 20% up, even on a sparse calendar.
    seed = f"{username.lower()}:{as_of}"
    if previous and previous.as_of == as_of and minimum <= previous.count <= n:
        count = previous.count
    else:
        choices = list(range(minimum, n + 1))
        if previous and previous.as_of < as_of and previous.count in choices:
            choices.remove(previous.count)
        count = Random(f"count:{seed}").choice(choices)

    # Sampling must not depend on whether the count was reused or drawn.
    return frozenset(Random(f"flags:{seed}").sample(active, count))


def build_board(days: list[Day], username: str, as_of: date,
                previous: FlagSnapshot | None = None) -> Board:
    grid = build_grid(days)
    flags = choose_flags(days, username, as_of, previous)
    return Board(username, as_of, grid, neighbor_sums(grid), flags)
