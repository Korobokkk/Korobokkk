"""Offline tests. Synthetic fixture activity must never ship as a snapshot."""

from copy import deepcopy
from datetime import date, timedelta
from http.client import IncompleteRead
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
import xml.etree.ElementTree as ET

from scripts.minesweeper import board, daily, github
from scripts.minesweeper.svg import PALETTES, render_svg


AS_OF = date(2026, 12, 16)
NS = {"svg": "http://www.w3.org/2000/svg"}


def synthetic_calendar(as_of=AS_OF):
    """Generate a full GraphQL response without any local or private data."""
    weeks = []
    activity = [(1, "FIRST_QUARTILE"), (0, "NONE"), (3, "SECOND_QUARTILE"),
                (0, "NONE"), (0, "NONE"), (7, "THIRD_QUARTILE"),
                (0, "NONE"), (12, "FOURTH_QUARTILE"), (0, "NONE")]
    for index in range(365):
        day = as_of - timedelta(days=364 - index)
        weekday = day.isoweekday() % 7
        if not weeks or weekday == 0:
            weeks.append({"contributionDays": []})
        count, level = activity[index % len(activity)]
        weeks[-1]["contributionDays"].append({
            "date": str(day), "weekday": weekday,
            "contributionCount": count, "contributionLevel": level,
        })
    return {"_fixture": "Synthetic data for offline tests only", "data": {"user": {
        "contributionsCollection": {"contributionCalendar": {"weeks": weeks}},
    }}}


def entries(payload):
    return [item for week in payload["data"]["user"]["contributionsCollection"]
            ["contributionCalendar"]["weeks"] for item in week["contributionDays"]]


def xml_days(svg):
    return {node.attrib["data-date"]: node for node in ET.fromstring(svg).findall("svg:g", NS)}


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.payload = synthetic_calendar()
        self.days = github.normalize_calendar(self.payload, AS_OF)

    def test_complete_sorted_period_and_shuffled_api_order(self):
        self.assertEqual(len(self.days), 365)
        self.assertEqual(self.days[0].date, date(2025, 12, 17))
        self.assertEqual(self.days[-1].date, AS_OF)
        weeks = self.payload["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
        weeks.reverse()
        for week in weeks:
            week["contributionDays"].reverse()
        self.assertEqual(github.normalize_calendar(self.payload, AS_OF), self.days)

    def test_invalid_fields_rejected(self):
        mutations = [dict(contributionCount=-1), dict(contributionCount=True),
                     dict(contributionCount=1.5), dict(weekday=9), dict(weekday=True),
                     dict(contributionLevel="UNKNOWN"), dict(date="invalid"),
                     dict(contributionCount=0, contributionLevel="FIRST_QUARTILE")]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                payload = deepcopy(self.payload)
                entries(payload)[0].update(mutation)
                with self.assertRaises(github.CalendarError):
                    github.normalize_calendar(payload, AS_OF)

    def test_duplicates_and_missing_dates_rejected(self):
        first_week = self.payload["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"][0]
        first_week["contributionDays"].append(deepcopy(entries(self.payload)[0]))
        with self.assertRaisesRegex(github.CalendarError, "Duplicate"):
            github.normalize_calendar(self.payload, AS_OF)
        first_week["contributionDays"].pop()
        first_week["contributionDays"].pop()
        with self.assertRaisesRegex(github.CalendarError, "missing"):
            github.normalize_calendar(self.payload, AS_OF)

    def test_api_errors_and_missing_user_rejected(self):
        for payload in ({"errors": [{"message": "denied"}], "data": {}},
                        {"data": {"user": None}}, {}, [], {"data": None}):
            with self.subTest(payload=payload), self.assertRaises(github.CalendarError):
                github.normalize_calendar(payload, AS_OF)

    def test_eight_neighbors_are_weighted_including_diagonals(self):
        grid = {(1, 1): board.Day(AS_OF, 0, "NONE")}
        values = iter((3, 5, 12, 1, 2, 7, 4, 9))
        for x in range(3):
            for y in range(3):
                if (x, y) != (1, 1):
                    grid[(x, y)] = board.Day(AS_OF, next(values), "FIRST_QUARTILE")
        grid[(9, 9)] = board.Day(AS_OF, 5000, "FOURTH_QUARTILE")
        sums = board.neighbor_sums(grid)
        self.assertEqual(sums[(1, 1)], 43)
        self.assertEqual(sums[(0, 0)], 6)
        self.assertEqual(sums[(9, 9)], 0)

    def test_every_tooltip_has_both_counts_but_only_empty_cells_show_numbers(self):
        grid = board.build_grid(self.days)
        sums = board.neighbor_sums(grid)
        for theme in PALETTES:
            nodes = xml_days(render_svg(board.build_board(self.days, "test", AS_OF), theme))
            self.assertEqual(len(nodes), 365)
            for pos, day in grid.items():
                node = nodes[str(day.date)]
                tooltip = node.findtext("svg:title", namespaces=NS)
                self.assertIn(f"{day.date}: {day.count} contribution", tooltip)
                self.assertIn(f"Surrounding contributions: {sums[pos]}.", tooltip)
                expected = str(sums[pos]) if not day.count and sums[pos] else None
                self.assertEqual(node.findtext("svg:text", namespaces=NS), expected)

    def test_tooltip_only_counts_do_not_expand_grid(self):
        days = [board.Day(day.date, 12345, "FOURTH_QUARTILE") for day in self.days]
        nodes = xml_days(render_svg(board.build_board(days, "test", AS_OF), "light"))
        for node in nodes.values():
            self.assertEqual(node.find("svg:rect", NS).get("width"), "14")
            self.assertIsNone(node.find("svg:text", NS))

    def test_counts_are_not_neighbor_population(self):
        grid = {(0, 0): board.Day(AS_OF, 0, "NONE"),
                (0, 1): board.Day(AS_OF, 3, "FIRST_QUARTILE"),
                (1, 1): board.Day(AS_OF, 5, "FIRST_QUARTILE")}
        self.assertEqual(board.neighbor_sums(grid)[(0, 0)], 8)
        grid.pop((1, 1))
        grid[(0, 1)] = board.Day(AS_OF, 12, "FIRST_QUARTILE")
        self.assertEqual(board.neighbor_sums(grid)[(0, 0)], 12)

    def test_no_wrapping_at_any_corner(self):
        for corner in ((0, 0), (0, 6), (52, 0), (52, 6)):
            with self.subTest(corner=corner):
                grid = {point: board.Day(AS_OF, 100, "FOURTH_QUARTILE")
                        for point in ((0, 0), (0, 6), (52, 0), (52, 6))}
                grid[corner] = board.Day(AS_OF, 0, "NONE")
                self.assertEqual(board.neighbor_sums(grid)[corner], 0)

    def test_grid_uses_geometry_not_chronological_neighbors(self):
        days = [board.Day(date(2026, 12, 12), 12, "FIRST_QUARTILE"),
                board.Day(date(2026, 12, 13), 0, "NONE"),
                board.Day(date(2026, 12, 14), 3, "FIRST_QUARTILE")]
        grid = board.build_grid(days)
        self.assertEqual(grid[(0, 6)].count, 12)
        self.assertEqual(board.neighbor_sums(grid)[(1, 0)], 3)

    def test_padding_and_all_boundary_neighbor_counts(self):
        grid = board.build_grid(self.days)
        self.assertEqual(len(grid), 365)
        self.assertNotIn((0, 0), grid)
        self.assertEqual(grid[(0, 3)].date, date(2025, 12, 17))
        self.assertNotIn((max(x for x, _ in grid), 6), grid)
        for (x, y), total in board.neighbor_sums(grid).items():
            expected = sum(day.count for (gx, gy), day in grid.items()
                           if abs(x - gx) <= 1 and abs(y - gy) <= 1 and (gx, gy) != (x, y))
            self.assertEqual(total, expected)

    def test_month_year_and_leap_day_boundaries(self):
        end = date(2024, 12, 31)
        days = [board.Day(board.period_start(end) + timedelta(days=i), 0, "NONE") for i in range(365)]
        grid = board.build_grid(days)
        self.assertIn(date(2024, 2, 29), [day.date for day in grid.values()])
        self.assertEqual(len(grid), 365)
        svg = render_svg(board.build_board(days, "test", end), "light")
        self.assertIn("Feb", svg)
        self.assertIn("Dec", svg)
        self.assertIn("2024-02-29", xml_days(svg))

    def test_large_numbers_are_not_capped_and_cells_expand(self):
        days = [board.Day(day.date, 0, "NONE") for day in self.days]
        days[100] = board.Day(days[100].date, 12345, "FOURTH_QUARTILE")
        nodes = xml_days(render_svg(board.build_board(days, "test", AS_OF), "light"))
        numbered = [node for node in nodes.values() if node.attrib.get("data-neighbor-sum") == "12345"]
        self.assertTrue(numbered)
        for node in numbered:
            self.assertEqual(node.find("svg:text", NS).text, "12345")
            self.assertEqual(node.find("svg:rect", NS).attrib["width"], "29")
        self.assertIsNone(nodes[days[100].date.isoformat()].find("svg:text", NS))

    def test_zero_calendar_is_valid_and_has_no_cell_numbers(self):
        for item in entries(self.payload):
            item.update(contributionCount=0, contributionLevel="NONE")
        days = github.normalize_calendar(self.payload, AS_OF)
        nodes = xml_days(render_svg(board.build_board(days, "test", AS_OF), "dark"))
        self.assertEqual(len(nodes), 365)
        self.assertTrue(all(node.find("svg:text", NS) is None for node in nodes.values()))

    def test_themes_share_data_geometry_and_accessible_safe_xml(self):
        roots = [ET.fromstring(render_svg(board.build_board(self.days, "A&B <test>", AS_OF), theme))
                 for theme in ("light", "dark")]
        self.assertEqual(roots[0].attrib["viewBox"], roots[1].attrib["viewBox"])
        for root in roots:
            self.assertEqual(root.attrib["role"], "img")
            self.assertIn("A&B <test>", root.find("svg:title", NS).text)
            self.assertIsNotNone(root.find("svg:desc", NS))
            self.assertFalse(root.findall(".//svg:script", NS))
            self.assertFalse(root.findall(".//svg:animate", NS))
        for light, dark in zip(roots[0].findall("svg:g", NS), roots[1].findall("svg:g", NS)):
            self.assertEqual(light.attrib, dark.attrib)
            for key in ("x", "y", "width", "height"):
                self.assertEqual(light.find("svg:rect", NS).attrib[key], dark.find("svg:rect", NS).attrib[key])
            self.assertEqual(light.find("svg:title", NS).text, dark.find("svg:title", NS).text)

    def test_api_levels_control_color_not_local_thresholds(self):
        days = [board.Day(day.date, 1, "FOURTH_QUARTILE") for day in self.days]
        node = next(iter(xml_days(render_svg(board.build_board(days, "test", AS_OF), "light")).values()))
        self.assertEqual(node.find("svg:rect", NS).attrib["fill"], "#216e39")

    def test_generation_is_deterministic(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = daily.generate(self.payload, "test", AS_OF, Path(directory))
            before = [p.read_bytes() for p in paths]
            daily.generate(self.payload, "test", AS_OF, Path(directory))
            self.assertEqual(before, [p.read_bytes() for p in paths])

    def test_validation_and_second_render_failure_preserve_snapshots(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = daily.generate(self.payload, "test", AS_OF, Path(directory))
            before = [p.read_bytes() for p in paths]
            with self.assertRaises(github.CalendarError):
                daily.generate({}, "test", AS_OF, Path(directory))
            self.assertEqual(before, [p.read_bytes() for p in paths])
            with patch.object(daily, "render_svg", side_effect=["<svg/>", "<svg>"]):
                with self.assertRaises(ET.ParseError):
                    daily.generate(self.payload, "test", AS_OF, Path(directory))
            self.assertEqual(before, [p.read_bytes() for p in paths])
            with patch.object(daily, "render_svg", side_effect=["<svg/>", github.CalendarError("failed")]):
                with self.assertRaises(github.CalendarError):
                    daily.generate(self.payload, "test", AS_OF, Path(directory))
            self.assertEqual(before, [p.read_bytes() for p in paths])

    def test_offline_cli_needs_no_token_and_never_contacts_api(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True), \
                patch.object(github, "urlopen") as request, patch("sys.stdout", new_callable=io.StringIO):
            fixture = Path(directory) / "synthetic.json"
            fixture.write_text(json.dumps(self.payload))
            self.assertEqual(daily.main(["--input-json", str(fixture), "--as-of", str(AS_OF),
                                         "--output-dir", directory]), 0)
            request.assert_not_called()
            self.assertEqual(len(list(Path(directory).glob("*.svg"))), 2)

    def test_cli_api_failure_preserves_images_and_hides_token(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = daily.generate(self.payload, "test", AS_OF, Path(directory))
            before = [p.read_bytes() for p in paths]
            secret = "test-secret-never-print"
            with patch.dict(os.environ, {"GH_TOKEN": secret}, clear=True), \
                    patch.object(github, "urlopen", side_effect=HTTPError("url", 401, "denied", {}, None)), \
                    patch("sys.stderr", new_callable=io.StringIO) as stderr:
                self.assertEqual(daily.main(["--as-of", "2024-12-31", "--output-dir", directory]), 1)
                self.assertNotIn(secret, stderr.getvalue())
            self.assertEqual(before, [p.read_bytes() for p in paths])


class DailyFlagTests(unittest.TestCase):
    def test_only_active_dates_within_bounds_for_all_possible_field_sizes(self):
        days = [board.Day(AS_OF - timedelta(days=i), 20, "FOURTH_QUARTILE") for i in range(365)]
        for n in range(366):
            active = days[:n]
            empty = [board.Day(day.date, 0, "NONE") for day in days[n:]]
            flags = board.choose_flags(active + empty, "test", AS_OF)
            self.assertTrue(flags <= {day.date for day in active})
            self.assertGreaterEqual(len(flags) * 5, n)
            self.assertLessEqual(len(flags), n)

    def test_two_active_days_force_alternating_counts(self):
        days = [board.Day(AS_OF - timedelta(days=i), 1, "FIRST_QUARTILE") for i in range(2)]
        for previous, expected in ((1, 2), (2, 1)):
            history = board.FlagSnapshot(AS_OF - timedelta(days=1), previous)
            self.assertEqual(len(board.choose_flags(days, "test", AS_OF, history)), expected)

    def test_same_day_rechecks_bounds_after_activity_changes(self):
        days = [board.Day(AS_OF - timedelta(days=i), 1, "FIRST_QUARTILE") for i in range(6)]
        for previous in (1, 7):
            flags = board.choose_flags(days, "test", AS_OF, board.FlagSnapshot(AS_OF, previous))
            self.assertIn(len(flags), range(2, 7))

    def test_flags_are_identical_across_themes_and_preserve_activity(self):
        days = github.normalize_calendar(synthetic_calendar(), AS_OF)
        field = board.build_board(days, "test", AS_OF)
        self.assertEqual(field.flags, board.choose_flags(days[::-1], "test", AS_OF))
        for theme, colors in PALETTES.items():
            svg = render_svg(field, theme)
            nodes = xml_days(svg)
            marked = {date.fromisoformat(d) for d, node in nodes.items()
                      if node.find("svg:use[@href='#flag']", NS) is not None}
            self.assertEqual(marked, field.flags)
            self.assertEqual(int(ET.fromstring(svg).get("data-flag-count")), len(marked))
            for day in days:
                node = nodes[str(day.date)]
                self.assertEqual(node.get("data-flagged") == "true", day.date in marked)
                self.assertEqual(node.find("svg:rect", NS).get("fill"), colors[board.LEVELS.index(day.level)])

    def test_daily_updates_fetch_once_and_reuse_published_history(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"GH_TOKEN": "test"}), \
                patch.object(daily, "fetch_calendar") as fetch, patch("sys.stdout", new_callable=io.StringIO):
            out = Path(directory)
            yesterday = None
            for offset in range(4):
                today = AS_OF + timedelta(days=offset)
                fetch.return_value = synthetic_calendar(today)
                args = ["--as-of", str(today), "--output-dir", directory]
                self.assertEqual(daily.main(args), 0)
                fetch.assert_called_once_with("Korobokkk", today, "test")
                snapshot = daily.read_snapshot(out, "Korobokkk")
                self.assertEqual(snapshot.as_of, today)
                self.assertNotEqual(snapshot.count, yesterday)
                self.assertIsNone(daily.read_snapshot(out, "other"))
                yesterday = snapshot.count
                before = {path: path.read_bytes() for path in out.glob("*.svg")}
                self.assertEqual(len(before), 2)
                self.assertEqual(daily.main(args), 0)
                self.assertTrue(all(path.read_bytes() == data for path, data in before.items()))
                fetch.reset_mock()


class FetchTests(unittest.TestCase):
    def test_malformed_token_is_never_printed_or_sent(self):
        with patch.dict(os.environ, {"GH_TOKEN": "secret\nvalue"}, clear=True), \
                patch.object(github, "urlopen") as request, patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(daily.main(["--as-of", "2024-12-31"]), 1)
            self.assertNotIn("secret", stderr.getvalue())
            request.assert_not_called()

    def test_interrupted_response_body_is_retried(self):
        response = MagicMock()
        response.__enter__.return_value.read.side_effect = [IncompleteRead(b"{"), b'{"data": {}}']
        with patch.object(github, "urlopen", return_value=response) as request, patch.object(github.clock, "sleep") as sleep:
            self.assertEqual(github.fetch_calendar("test", date(2024, 12, 31), "secret"), {"data": {}})
            self.assertEqual(request.call_count, 2)
            sleep.assert_called_once_with(2)

    def test_temporary_failures_retry_with_backoff(self):
        with patch.object(github, "urlopen", side_effect=URLError("temporary")) as request, \
                patch.object(github.clock, "sleep") as sleep:
            with self.assertRaises(github.CalendarError):
                github.fetch_calendar("test", date(2024, 12, 31), "secret")
            self.assertEqual(request.call_count, 3)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 5])

    def test_http_5xx_retries_and_recovers_with_correct_period(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"data": {}}'
        with patch.object(github, "urlopen", side_effect=[HTTPError("url", 503, "down", {}, None), response]) as request, \
                patch.object(github.clock, "sleep") as sleep:
            self.assertEqual(github.fetch_calendar("test", date(2024, 12, 31), "secret"), {"data": {}})
            self.assertEqual(request.call_count, 2)
            sleep.assert_called_once_with(2)
            body = json.loads(request.call_args.args[0].data)
            self.assertEqual(body["variables"]["from"], "2024-01-02T00:00:00+00:00")
            self.assertTrue(body["variables"]["to"].startswith("2024-12-31T23:59:59"))

    def test_access_and_rate_limit_errors_do_not_retry(self):
        for status in (401, 403, 429):
            with self.subTest(status=status), \
                    patch.object(github, "urlopen", side_effect=HTTPError("url", status, "denied", {}, None)) as request, \
                    patch.object(github.clock, "sleep") as sleep:
                with self.assertRaises(github.CalendarError):
                    github.fetch_calendar("test", date(2024, 12, 31), "secret")
                self.assertEqual(request.call_count, 1)
                sleep.assert_not_called()

    def test_malformed_json_does_not_retry(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'<html>not json</html>'
        with patch.object(github, "urlopen", return_value=response) as request, patch.object(github.clock, "sleep") as sleep:
            with self.assertRaises(github.CalendarError):
                github.fetch_calendar("test", date(2024, 12, 31), "secret")
            self.assertEqual(request.call_count, 1)
            sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
