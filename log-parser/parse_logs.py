#!/usr/bin/env python3
"""Parse structured server/application logs and produce a summary.

The summary includes:
  * Event counts grouped by severity level (INFO, WARNING, ERROR, ...).
  * The most frequent error/critical messages (lightly normalised so that
    near-identical messages that differ only in IDs, numbers or IPs are
    grouped together).
  * The time range covered by the file (first and last parseable timestamp).

The default line format targets the very common application-log layout::

    2026-06-28 10:15:32,481 ERROR sshd: Failed password for invalid user

but the regex and timestamp format are both overridable from the CLI so the
script also works against syslog-style or custom layouts.

Usage examples::

    python3 parse_logs.py sample.log
    python3 parse_logs.py /var/log/myapp.log --top 5 --json
    python3 parse_logs.py app.log --pattern '<custom regex>' --time-format '%b %d %H:%M:%S'
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator, Optional

# Default pattern: Fecha en formato tipo ISO, separador 'T' opcional, milisegundos opcionales
DEFAULT_PATTERN = (
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})(?:[.,]\d+)?\s+"
    r"(?P<level>[A-Z]+)\b\s*(?P<message>.*)$"
)

DEFAULT_TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")

# niveles de error
ERROR_LEVELS = frozenset({"ERROR", "ERR", "CRITICAL", "CRIT", "FATAL", "ALERT", "EMERG"})

_NORMALISERS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<ip>"),  # IPv4
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<hex>"),  # hex
    (re.compile(r"\b\d+\b"), "<num>"),  # any standalone integer
)

@dataclass
class ParseResult:
    """Aggregated result of parsing a log file."""

    level_counts: Counter[str] = field(default_factory=Counter)
    error_messages: Counter[str] = field(default_factory=Counter)
    first_timestamp: Optional[datetime] = None
    last_timestamp: Optional[datetime] = None
    total_lines: int = 0
    matched_lines: int = 0
    unparsed_timestamps: int = 0

    @property
    def unmatched_lines(self) -> int:
        """Lines that did not match the log pattern at all."""
        return self.total_lines - self.matched_lines


class LogFormatError(ValueError):
    """Raised when the supplied regex is invalid or missing required groups."""


def compile_pattern(pattern: str) -> re.Pattern[str]:
    """Compile *pattern* and validate that it exposes the required groups.

    The pattern must define at least the named groups ``level`` and
    ``message``; ``timestamp`` is optional but needed for time-range output.

    Raises:
        LogFormatError: if the regex is invalid or lacks the required groups.
    """
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise LogFormatError(f"invalid log pattern regex: {exc}") from exc

    missing = {"level", "message"} - set(compiled.groupindex)
    if missing:
        raise LogFormatError(
            "log pattern is missing required named group(s): "
            + ", ".join(sorted(missing))
        )
    return compiled


def parse_timestamp(raw: str, time_formats: Iterable[str]) -> Optional[datetime]:
    """Parse *raw* against each format in *time_formats*, returning the first hit.

    Returns ``None`` when no format matches, leaving the caller to decide how to
    treat an unparseable timestamp (here: count it, but do not crash).
    """
    for fmt in time_formats:
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def normalise_message(message: str) -> str:
    """Collapse variable parts of *message* so similar errors group together."""
    normalised = message.strip()
    for regex, replacement in _NORMALISERS:
        normalised = regex.sub(replacement, normalised)
    return normalised


def iter_lines(path: Path) -> Iterator[str]:
    """Yield lines from *path*, decoding leniently to survive odd log bytes.

    ``errors="replace"`` is deliberate: a single malformed byte in a large log
    should not abort the whole run, which a strict decode would do.
    """
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        yield from handle


def parse_log(
    lines: Iterable[str],
    pattern: re.Pattern[str],
    time_formats: Iterable[str] = DEFAULT_TIME_FORMATS,
) -> ParseResult:
    """Parse an iterable of log *lines* into a :class:`ParseResult`."""
    result = ParseResult()
    has_timestamp_group = "timestamp" in pattern.groupindex
    time_formats = tuple(time_formats)

    for line in lines:
        line = line.rstrip("\n")
        if not line.strip():
            continue
        result.total_lines += 1

        match = pattern.match(line)
        if match is None:
            continue
        result.matched_lines += 1

        level = match.group("level").upper()
        result.level_counts[level] += 1

        if level in ERROR_LEVELS:
            result.error_messages[normalise_message(match.group("message"))] += 1

        if has_timestamp_group:
            ts = parse_timestamp(match.group("timestamp"), time_formats)
            if ts is None:
                result.unparsed_timestamps += 1
            else:
                if result.first_timestamp is None or ts < result.first_timestamp:
                    result.first_timestamp = ts
                if result.last_timestamp is None or ts > result.last_timestamp:
                    result.last_timestamp = ts

    return result


def result_to_dict(result: ParseResult, top: int) -> dict[str, object]:
    """Build a JSON-serialisable dict from *result*."""
    return {
        "total_lines": result.total_lines,
        "matched_lines": result.matched_lines,
        "unmatched_lines": result.unmatched_lines,
        "unparsed_timestamps": result.unparsed_timestamps,
        "time_range": {
            "start": result.first_timestamp.isoformat()
            if result.first_timestamp
            else None,
            "end": result.last_timestamp.isoformat()
            if result.last_timestamp
            else None,
        },
        "level_counts": dict(result.level_counts.most_common()),
        "top_errors": [
            {"count": count, "message": message}
            for message, count in result.error_messages.most_common(top)
        ],
    }


def format_text_report(result: ParseResult, top: int) -> str:
    """Render a human-readable report for terminal output."""
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("LOG SUMMARY")
    lines.append("=" * 60)

    start = result.first_timestamp.isoformat(sep=" ") if result.first_timestamp else "n/a"
    end = result.last_timestamp.isoformat(sep=" ") if result.last_timestamp else "n/a"
    lines.append(f"Time range : {start}  ->  {end}")
    lines.append(
        f"Lines      : {result.matched_lines} parsed / {result.total_lines} total"
        f" ({result.unmatched_lines} unmatched)"
    )
    if result.unparsed_timestamps:
        lines.append(f"  (warning: {result.unparsed_timestamps} timestamps unparseable)")

    lines.append("")
    lines.append("Events by level:")
    if result.level_counts:
        width = max(len(level) for level in result.level_counts)
        for level, count in result.level_counts.most_common():
            lines.append(f"  {level:<{width}}  {count}")
    else:
        lines.append("  (none)")

    lines.append("")
    lines.append(f"Top {top} errors:")
    if result.error_messages:
        for message, count in result.error_messages.most_common(top):
            lines.append(f"  {count:>5}x  {message}")
    else:
        lines.append("  (none)")

    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Parse structured logs and summarise levels, errors and time range.",
    )
    parser.add_argument("logfile", type=Path, help="path to the log file to parse")
    parser.add_argument(
        "-t", "--top", type=int, default=10,
        help="number of most-frequent errors to show (default: 10)",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="emit the summary as JSON instead of a text report",
    )
    parser.add_argument(
        "--pattern", default=DEFAULT_PATTERN,
        help="override the line regex (must expose named groups level/message; "
        "timestamp optional)",
    )
    parser.add_argument(
        "--time-format", action="append", dest="time_formats", metavar="FMT",
        help="strptime format for the timestamp group; repeatable. "
        "Defaults to ISO date with space or 'T' separator.",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point. Returns a process exit code."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.top < 1:
        parser.error("--top must be a positive integer")

    try:
        pattern = compile_pattern(args.pattern)
    except LogFormatError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    time_formats = args.time_formats or list(DEFAULT_TIME_FORMATS)

    try:
        result = parse_log(iter_lines(args.logfile), pattern, time_formats)
    except FileNotFoundError:
        print(f"error: log file not found: {args.logfile}", file=sys.stderr)
        return 2
    except PermissionError:
        print(f"error: permission denied reading: {args.logfile}", file=sys.stderr)
        return 2
    except IsADirectoryError:
        print(f"error: expected a file but got a directory: {args.logfile}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result_to_dict(result, args.top), indent=2))
    else:
        print(format_text_report(result, args.top))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
