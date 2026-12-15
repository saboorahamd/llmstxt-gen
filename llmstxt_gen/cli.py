"""Command-line interface for llmstxt-gen."""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__
from .core import GenerateError, generate


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="llmstxt-gen",
        description="Generate an llms.txt file for a website.",
    )
    p.add_argument("url", help="Site to read, e.g. https://example.com")
    p.add_argument("-o", "--output", help="Write to this file instead of printing")
    p.add_argument("--max-pages", type=int, default=50, help="Maximum pages to list (default: 50)")
    p.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                   help="Skip URL paths matching this pattern, e.g. '/tag/*' (repeatable)")
    p.add_argument("--name", help="Site name for the H1 heading (default: detected)")
    p.add_argument("--summary", help="One-line summary for the blockquote (default: homepage description)")
    p.add_argument("--delay", type=float, default=0.5, help="Seconds between requests (default: 0.5)")
    p.add_argument("--ignore-robots", action="store_true", help="Do not obey robots.txt")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_pages < 1:
        print("error: --max-pages must be at least 1", file=sys.stderr)
        return 2
    try:
        text = generate(
            args.url,
            max_pages=args.max_pages,
            exclude=args.exclude,
            delay=max(args.delay, 0),
            name=args.name,
            summary=args.summary,
            respect_robots=not args.ignore_robots,
        )
    except GenerateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0
