"""Update both themes from a single daily GitHub snapshot."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import os
import sys
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from .board import FlagSnapshot, build_board
from .github import CalendarError, fetch_calendar, normalize_calendar
from .svg import PALETTES, render_svg


def read_snapshot(output_dir: Path, username: str) -> FlagSnapshot | None:
    """Use the published SVGs as history. The first run has no flag metadata."""
    for theme in PALETTES:
        path = output_dir / f"contribution-minesweeper-{theme}.svg"
        try:
            root = ET.parse(path).getroot()
            if root.get("data-username") == username:
                return FlagSnapshot(date.fromisoformat(root.attrib["data-as-of"]),
                                    int(root.attrib["data-flag-count"]))
        except (FileNotFoundError, ET.ParseError, KeyError, ValueError):
            continue
    return None


def generate(payload: dict, username: str, as_of: date, output_dir: Path) -> list[Path]:
    days = normalize_calendar(payload, as_of)
    board = build_board(days, username, as_of, read_snapshot(output_dir, username))
    rendered = {f"contribution-minesweeper-{theme}.svg": render_svg(board, theme)
                for theme in PALETTES}
    return publish(rendered, output_dir)


def publish(rendered: dict[str, str], output_dir: Path) -> list[Path]:
    for content in rendered.values():
        ET.fromstring(content)
    output_dir.mkdir(parents=True, exist_ok=True)
    staged = []
    try:
        # Stage both complete files before replacing either published snapshot.
        for name, content in rendered.items():
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output_dir,
                                             prefix=".minesweeper-", delete=False) as handle:
                staged.append((Path(handle.name), output_dir / name))
                handle.write(content)
            Path(handle.name).chmod(0o644)
        for temporary, destination in staged:
            temporary.replace(destination)
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
    return [destination for _, destination in staged]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", default="Korobokkk")
    parser.add_argument("--output-dir", type=Path, default=Path("assets"))
    parser.add_argument("--input-json", type=Path, help="GitHub GraphQL response; disables network access")
    parser.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    args = parser.parse_args(argv)
    try:
        if args.input_json:
            payload = json.loads(args.input_json.read_text(encoding="utf-8"))
        else:
            token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
            if not token:
                raise CalendarError("Set GH_TOKEN or GITHUB_TOKEN, or use --input-json for offline generation.")
            payload = fetch_calendar(args.username, args.as_of, token)
        paths = generate(payload, args.username, args.as_of, args.output_dir)
    except (ET.ParseError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print("Generated " + ", ".join(str(path) for path in paths))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
