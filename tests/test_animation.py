"""Verify the calendar's playback independently of any browser or network."""

from datetime import date, timedelta
import unittest
import xml.etree.ElementTree as ET

from scripts.minesweeper.animation import CYCLE_MS, MAX_CLICKS, plan_animation
from scripts.minesweeper.board import Day, FlagSnapshot, build_board
from scripts.minesweeper.svg import render_svg


def calendar(active, flag_count):
    end = date(2026, 12, 16)
    days = [Day(end - timedelta(days=i), int(i in active),
                "FIRST_QUARTILE" if i in active else "NONE") for i in range(365)]
    return build_board(days, "example", end, FlagSnapshot(end, flag_count))


class AnimationTests(unittest.TestCase):
    def test_empty_board_stays_static(self):
        field = calendar([], 0)
        timeline = plan_animation(field)
        self.assertEqual(timeline.counts, {0: 0})
        self.assertFalse(timeline.reveals)
        root = ET.fromstring(render_svg(field, "light"))
        self.assertIsNone(root.find("{*}style"))
        self.assertIsNone(root.find("./*[@class='cursor']"))

    def test_single_click_reveals_nearby_numbers_after_the_flag(self):
        field = calendar([90], 1)
        timeline = plan_animation(field)
        self.assertEqual(len(timeline.clicks), 1)
        pos, start = next(iter(timeline.clicks.items()))
        self.assertEqual(timeline.counts, {0: 0, start: 1})
        self.assertEqual(timeline.reveals[pos], start)
        self.assertEqual(len(timeline.reveals), 9)
        self.assertTrue(all(t > start for p, t in timeline.reveals.items() if p != pos))

    def test_cascades_cover_each_flag_and_number_and_count_simultaneous_flags(self):
        for field in (calendar(range(0, 365, 3), 45), calendar(range(365), 365)):
            timeline = plan_animation(field)
            flagged = {pos for pos, day in field.grid.items() if day.date in field.flags}
            numbers = {pos for pos, day in field.grid.items() if not day.count and field.sums[pos]}
            self.assertEqual(set(timeline.reveals), flagged | numbers)
            self.assertTrue(set(timeline.clicks) <= flagged)
            self.assertLessEqual(len(timeline.clicks), MAX_CLICKS)
            self.assertGreaterEqual(min(timeline.reveals.values()), min(timeline.clicks.values()))
            self.assertLess(max(timeline.reveals.values()) + 5000, CYCLE_MS)
            times = [timeline.reveals[p] for p in flagged]
            self.assertEqual(timeline.counts, {t: sum(x <= t for x in times) for t in [0, *times]})

    def test_both_themes_play_the_same_sequence_with_a_complete_static_fallback(self):
        field = calendar(range(0, 365, 4), 35)
        roots = [ET.fromstring(render_svg(field, theme)) for theme in ("light", "dark")]
        css = roots[0].findtext("{*}style")
        self.assertEqual(css, roots[1].findtext("{*}style"))
        self.assertIn("@media (prefers-reduced-motion:no-preference)", css)
        self.assertIn("@keyframes move", css)
        for root in roots:
            self.assertEqual(root.find("./*[@class='cursor']").get("opacity"), "0")
            labels = root.findall("{*}text[@opacity]")
            self.assertEqual([n.text for n in labels if n.get("opacity") == "1"], ["35 flags"])
            for label in labels:
                self.assertIn("@keyframes " + label.get("class").split()[1] + "{", css)
            for group in root.findall("{*}g[@data-date]"):
                for child in group.findall("./*[@class]"):
                    self.assertEqual(child.get("opacity", "1"), "1")
                    self.assertIn("." + child.get("class").split()[1] + "{", css)
