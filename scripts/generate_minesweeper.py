#!/usr/bin/env python3
"""Command-line entry point for the daily contribution calendar."""

if __name__ == "__main__":
    if __package__:
        from .minesweeper.daily import main
    else:
        from minesweeper.daily import main

    raise SystemExit(main())
