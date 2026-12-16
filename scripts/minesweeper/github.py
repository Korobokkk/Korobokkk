"""Fetch and validate GitHub's aggregate contribution calendar."""

from datetime import date, datetime, time, timedelta, timezone
from http.client import IncompleteRead
import json
import time as clock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .board import Day, LEVELS, period_start


QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks {
          contributionDays { date weekday contributionCount contributionLevel }
        }
      }
    }
  }
}
"""


class CalendarError(ValueError):
    """A calendar cannot be fetched, validated, or rendered safely."""


def fetch_calendar(username: str, as_of: date, token: str) -> dict:
    """Fetch aggregate activity, retrying only temporary failures."""
    now = datetime.now(timezone.utc)
    if as_of > now.date():
        raise CalendarError("The snapshot date cannot be in the future.")
    if not token.isascii() or any(char.isspace() or not char.isprintable() for char in token):
        raise CalendarError("Invalid GitHub token format.")
    start = datetime.combine(period_start(as_of), time.min, timezone.utc)
    end = now if as_of == now.date() else datetime.combine(as_of, time.max, timezone.utc)
    body = json.dumps({
        "query": QUERY,
        "variables": {"login": username, "from": start.isoformat(), "to": end.isoformat()},
    }).encode("utf-8")
    request = Request(
        "https://api.github.com/graphql", data=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "Accept": "application/vnd.github+json", "User-Agent": "contribution-minesweeper"},
    )
    delays = (2, 5)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                payload = response.read()
        except HTTPError as exc:
            exc.close()
            if not 500 <= exc.code < 600:
                message = "GitHub API rate limit or access denied" if exc.code in (403, 429) else "GitHub API request rejected"
                raise CalendarError(f"{message} (HTTP {exc.code}).") from None
            if attempt == 2:
                raise CalendarError(f"GitHub API unavailable (HTTP {exc.code}) after 3 attempts.") from None
            clock.sleep(delays[attempt])
            continue
        except (IncompleteRead, OSError):
            if attempt == 2:
                raise CalendarError("Cannot reach GitHub API after 3 attempts.") from None
            clock.sleep(delays[attempt])
            continue
        try:
            return json.loads(payload)
        except (ValueError, UnicodeError):
            raise CalendarError("GitHub API returned invalid JSON.") from None
    raise CalendarError("Cannot fetch calendar.")


def normalize_calendar(payload: dict, as_of: date) -> list[Day]:
    """Require complete, unique days; never infer missing activity as zero."""
    if not isinstance(payload, dict) or payload.get("errors"):
        raise CalendarError("GitHub returned GraphQL errors or an invalid response.")
    try:
        user = payload["data"]["user"]
        if not user:
            raise CalendarError("GitHub user was not found.")
        weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
        if not isinstance(weeks, list):
            raise TypeError
        days = {}
        for week in weeks:
            entries = week["contributionDays"]
            if not isinstance(entries, list):
                raise TypeError
            for item in entries:
                raw_date = item["date"]
                day_date = date.fromisoformat(raw_date)
                if raw_date != day_date.isoformat():
                    raise CalendarError("Dates must use YYYY-MM-DD.")
                if day_date in days:
                    raise CalendarError(f"Duplicate date: {day_date}.")
                weekday = item["weekday"]
                count = item["contributionCount"]
                level = item["contributionLevel"]
                if type(weekday) is not int or weekday != (day_date.weekday() + 1) % 7:
                    raise CalendarError(f"Invalid weekday: {day_date}.")
                if type(count) is not int or count < 0:
                    raise CalendarError(f"Invalid contribution count: {day_date}.")
                if level not in LEVELS or (count == 0) != (level == "NONE"):
                    raise CalendarError(f"Invalid contribution level: {day_date}.")
                days[day_date] = Day(day_date, count, level)
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, CalendarError):
            raise
        raise CalendarError("Malformed contribution calendar.") from None
    expected = [period_start(as_of) + timedelta(days=i) for i in range(365)]
    missing = [d for d in expected if d not in days]
    if missing:
        raise CalendarError(f"Calendar is missing {len(missing)} day(s), starting at {missing[0]}.")
    return [days[d] for d in expected]
