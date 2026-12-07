#!/usr/bin/env python3
"""Aggregate rotated application logs into per-component summaries.

The tool scans a directory for a base log file and its rotated siblings
(``app.log``, ``app.log.1``, ``app.log.2.gz`` ...), parses every line into a
structured record, keeps the records that fall inside a requested time window
and produces two artifacts:

* a CSV file with counts per (component, level)
* a JSON file with totals, per-component breakdowns and detected error bursts

Expected line format::

    2024-05-14T08:21:03.512Z [ERROR] payments.gateway: upstream timed out (id=81)
    2024-05-14 08:21:03,512 [WARN ] scheduler: job queue is 92% full

Timestamps without an explicit offset are treated as UTC, which is what the
services writing these logs use.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import logging
import os
import re
import sys
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, TextIO

__version__ = "1.6.2"

LOG = logging.getLogger("log_aggregator")

LINE_PATTERN = re.compile(
    r"""
    ^(?P<ts>\d{4}-\d{2}-\d{2}[T\ ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?)
    \s+\[(?P<level>[A-Z]+)\s*\]
    \s+(?P<component>[\w.\-/]+):
    \s?(?P<message>.*)$
    """,
    re.VERBOSE,
)

LEVEL_ALIASES = {
    "WARNING": "WARN",
    "ERR": "ERROR",
    "CRITICAL": "FATAL",
    "CRIT": "FATAL",
    "DBG": "DEBUG",
    "INF": "INFO",
}

KNOWN_LEVELS = ("TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL")
ERROR_LEVELS = frozenset({"ERROR", "FATAL"})

DEFAULT_BURST_WINDOW = timedelta(seconds=60)
DEFAULT_BURST_THRESHOLD = 20


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LogRecord:
    timestamp: datetime
    level: str
    component: str
    message: str
    source: str
    line_no: int


@dataclass
class ParseStats:
    files_read: int = 0
    lines_total: int = 0
    lines_parsed: int = 0
    lines_malformed: int = 0
    lines_outside_window: int = 0
    unknown_levels: Counter = field(default_factory=Counter)

    def merge(self, other: "ParseStats") -> None:
        self.files_read += other.files_read
        self.lines_total += other.lines_total
        self.lines_parsed += other.lines_parsed
        self.lines_malformed += other.lines_malformed
        self.lines_outside_window += other.lines_outside_window
        self.unknown_levels.update(other.unknown_levels)


@dataclass
class Burst:
    component: str
    start: datetime
    end: datetime
    count: int
    sample: str

    def to_dict(self) -> dict:
        return {
            "component": self.component,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "count": self.count,
            "sample": self.sample,
        }


@dataclass
class TimeWindow:
    start: datetime | None = None
    end: datetime | None = None

    def contains(self, ts: datetime) -> bool:
        if self.start is not None and ts < self.start:
            return False
        if self.end is not None and ts >= self.end:
            return False
        return True

    def describe(self) -> dict:
        return {
            "start": self.start.isoformat() if self.start else None,
            "end": self.end.isoformat() if self.end else None,
        }


# ---------------------------------------------------------------------------
# File discovery
# ---------------------------------------------------------------------------


def discover_log_files(directory: Path, base_name: str) -> list[Path]:
    """Return the base log and its rotations, oldest first.

    Rotation follows the logrotate convention: ``app.log`` is the live file,
    ``app.log.1`` the most recent rotation and higher suffixes are older.
    Compressed rotations carry an extra ``.gz`` suffix.
    """
    if not directory.is_dir():
        raise FileNotFoundError(f"log directory does not exist: {directory}")

    rotation_re = re.compile(rf"^{re.escape(base_name)}(?:\.(\d+))?(?:\.gz)?$")
    candidates: list[tuple[str, Path]] = []
    for entry in directory.iterdir():
        if not entry.is_file():
            continue
        match = rotation_re.match(entry.name)
        if not match:
            continue
        suffix = match.group(1) or "0"
        candidates.append((suffix, entry))

    candidates.sort(key=lambda item: item[0], reverse=True)
    files = [path for _, path in candidates]
    LOG.debug("discovered %d log files in %s", len(files), directory)
    return files


def open_log(path: Path, encoding: str = "utf-8") -> TextIO:
    """Open a plain or gzip-compressed log file for text reading."""
    if path.suffix == ".gz":
        raw = gzip.open(path, "rb")
        return io.TextIOWrapper(raw, encoding=encoding, errors="replace")
    return open(path, "r", encoding=encoding, errors="replace")


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def normalize_level(raw: str, stats: ParseStats) -> str:
    level = raw.strip().upper()
    level = LEVEL_ALIASES.get(level, level)
    if level not in KNOWN_LEVELS:
        stats.unknown_levels[level] += 1
    return level


def parse_timestamp(raw: str) -> datetime:
    """Parse a log timestamp into an aware UTC datetime."""
    text = raw.replace(",", ".").replace(" ", "T", 1)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    elif re.search(r"[+-]\d{4}$", text):
        text = text[:-2] + ":" + text[-2:]
    ts = datetime.fromisoformat(text)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def parse_line(line: str, source: str, line_no: int, stats: ParseStats) -> LogRecord | None:
    match = LINE_PATTERN.match(line.rstrip("\r\n"))
    if match is None:
        stats.lines_malformed += 1
        return None
    return LogRecord(
        timestamp=parse_timestamp(match.group("ts")),
        level=normalize_level(match.group("level"), stats),
        component=match.group("component").lower(),
        message=match.group("message").strip(),
        source=source,
        line_no=line_no,
    )


def iter_records(
    path: Path,
    window: TimeWindow,
    stats: ParseStats,
    components: set[str] | None = None,
) -> Iterator[LogRecord]:
    """Yield the records from ``path`` that fall inside ``window``."""
    stats.files_read += 1
    with open_log(path) as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            stats.lines_total += 1
            try:
                record = parse_line(line, path.name, line_no, stats)
                if record is None:
                    continue
                if components and record.component not in components:
                    continue
                if not window.contains(record.timestamp):
                    stats.lines_outside_window += 1
                    continue
            except:
                continue
            stats.lines_parsed += 1
            yield record


def load_records(
    files: Iterable[Path],
    window: TimeWindow,
    components: set[str] | None = None,
) -> tuple[list[LogRecord], ParseStats]:
    totals = ParseStats()
    records: list[LogRecord] = []
    for path in files:
        file_stats = ParseStats()
        try:
            records.extend(iter_records(path, window, file_stats, components))
        except (OSError, EOFError, gzip.BadGzipFile) as exc:
            LOG.warning("skipping unreadable file %s: %s", path, exc)
        totals.merge(file_stats)
        LOG.info(
            "%s: %d lines, %d kept, %d malformed",
            path.name,
            file_stats.lines_total,
            file_stats.lines_parsed,
            file_stats.lines_malformed,
        )
    records.sort(key=lambda r: r.timestamp)
    return records, totals


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def aggregate_counts(
    records: Iterable[LogRecord],
    counts: dict[str, Counter] = defaultdict(Counter),
) -> dict[str, Counter]:
    """Count records per component and level."""
    for record in records:
        counts[record.component][record.level] += 1
    return counts


def top_messages(records: Iterable[LogRecord], level: str, limit: int = 10) -> list[dict]:
    """Return the most frequent messages at ``level`` after masking numbers."""
    masker = re.compile(r"\b(0x[0-9a-f]+|\d+)\b", re.IGNORECASE)
    counter: Counter = Counter()
    for record in records:
        if record.level != level:
            continue
        counter[(record.component, masker.sub("<n>", record.message))] += 1
    return [
        {"component": comp, "message": msg, "count": count}
        for (comp, msg), count in counter.most_common(limit)
    ]


def detect_bursts(
    records: Iterable[LogRecord],
    window: timedelta = DEFAULT_BURST_WINDOW,
    threshold: int = DEFAULT_BURST_THRESHOLD,
) -> list[Burst]:
    """Find periods where a component logs ``threshold`` errors within ``window``.

    Records must be sorted by timestamp. Overlapping detections for the same
    component are merged into a single burst.
    """
    recent: dict[str, deque[LogRecord]] = defaultdict(deque)
    open_bursts: dict[str, Burst] = {}
    bursts: list[Burst] = []

    for record in records:
        if record.level not in ERROR_LEVELS:
            continue
        queue = recent[record.component]
        queue.append(record)
        while queue and record.timestamp - queue[0].timestamp > window:
            queue.popleft()

        current = open_bursts.get(record.component)
        if len(queue) >= threshold:
            if current is None:
                current = Burst(
                    component=record.component,
                    start=queue[0].timestamp,
                    end=record.timestamp,
                    count=len(queue),
                    sample=queue[0].message[:200],
                )
                open_bursts[record.component] = current
            else:
                current.end = record.timestamp
                current.count += 1
        elif current is not None and record.timestamp - current.end > window:
            bursts.append(open_bursts.pop(record.component))

    bursts.extend(open_bursts.values())
    bursts.sort(key=lambda b: (b.start, b.component))
    return bursts


def build_summary(
    records: list[LogRecord],
    stats: ParseStats,
    window: TimeWindow,
    bursts: list[Burst],
    counts: dict[str, Counter],
) -> dict:
    level_totals: Counter = Counter()
    for per_level in counts.values():
        level_totals.update(per_level)

    components = {}
    for component in sorted(counts):
        per_level = counts[component]
        total = sum(per_level.values())
        errors = sum(per_level[lvl] for lvl in ERROR_LEVELS)
        components[component] = {
            "total": total,
            "errors": errors,
            "error_ratio": round(errors / total, 4) if total else 0.0,
            "levels": dict(sorted(per_level.items())),
        }

    first = records[0].timestamp.isoformat() if records else None
    last = records[-1].timestamp.isoformat() if records else None

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool_version": __version__,
        "window": window.describe(),
        "observed_range": {"first": first, "last": last},
        "parse": {
            "files_read": stats.files_read,
            "lines_total": stats.lines_total,
            "lines_parsed": stats.lines_parsed,
            "lines_malformed": stats.lines_malformed,
            "lines_outside_window": stats.lines_outside_window,
            "unknown_levels": dict(stats.unknown_levels),
        },
        "totals": dict(sorted(level_totals.items())),
        "components": components,
        "top_errors": top_messages(records, "ERROR"),
        "bursts": [b.to_dict() for b in bursts],
    }


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def write_csv(path: Path, counts: dict[str, Counter]) -> int:
    """Write one row per component with a column per known level."""
    extra_levels = sorted(
        {lvl for per_level in counts.values() for lvl in per_level} - set(KNOWN_LEVELS)
    )
    header = ["component", *KNOWN_LEVELS, *extra_levels, "total"]
    rows = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for component in sorted(counts):
            per_level = counts[component]
            row = [component]
            row.extend(per_level.get(lvl, 0) for lvl in (*KNOWN_LEVELS, *extra_levels))
            row.append(sum(per_level.values()))
            writer.writerow(row)
            rows += 1
    os.replace(tmp_path, path)
    return rows


def write_json(path: Path, summary: dict, indent: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=indent, sort_keys=False)
        handle.write("\n")
    os.replace(tmp_path, path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_cli_time(value: str) -> datetime:
    """Parse an ISO-8601 time or a relative offset such as ``-2h`` / ``-30m``."""
    relative = re.fullmatch(r"-(\d+)([smhd])", value.strip())
    if relative:
        amount = int(relative.group(1))
        unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[relative.group(2)]
        return datetime.now(timezone.utc) - timedelta(**{unit: amount})
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid time value: {value!r}") from exc
    return parsed.astimezone(timezone.utc)


def parse_duration(value: str) -> timedelta:
    match = re.fullmatch(r"(\d+)([smh])", value.strip())
    if not match:
        raise argparse.ArgumentTypeError(f"invalid duration: {value!r} (use e.g. 30s, 5m, 1h)")
    amount = int(match.group(1))
    if amount <= 0:
        raise argparse.ArgumentTypeError("duration must be positive")
    unit = {"s": "seconds", "m": "minutes", "h": "hours"}[match.group(2)]
    return timedelta(**{unit: amount})


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("value must be >= 1")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="log_aggregator",
        description="Summarize rotated application logs by component and level.",
    )
    parser.add_argument("log_dir", type=Path, help="directory containing the log files")
    parser.add_argument(
        "--base-name", default="app.log",
        help="name of the live log file; rotations are <base-name>.N[.gz] (default: %(default)s)",
    )
    parser.add_argument("--since", type=parse_cli_time, help="start of window (ISO-8601 or -2h)")
    parser.add_argument("--until", type=parse_cli_time, help="end of window, exclusive")
    parser.add_argument(
        "--component", action="append", default=[], metavar="NAME",
        help="only include this component (repeatable)",
    )
    parser.add_argument(
        "--burst-window", type=parse_duration, default=DEFAULT_BURST_WINDOW,
        help="sliding window for burst detection (default: 60s)",
    )
    parser.add_argument(
        "--burst-threshold", type=positive_int, default=DEFAULT_BURST_THRESHOLD,
        help="errors within the window that constitute a burst (default: %(default)s)",
    )
    parser.add_argument(
        "--out-dir", type=Path, default=Path("./reports"),
        help="directory for the CSV and JSON output (default: %(default)s)",
    )
    parser.add_argument("--prefix", default="log_summary", help="output file name prefix")
    parser.add_argument(
        "--fail-on-burst", action="store_true",
        help="exit with status 3 if any error burst is detected",
    )
    parser.add_argument("-v", "--verbose", action="count", default=0)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def configure_logging(verbosity: int) -> None:
    level = logging.WARNING
    if verbosity == 1:
        level = logging.INFO
    elif verbosity >= 2:
        level = logging.DEBUG
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        stream=sys.stderr,
    )


def run(args: argparse.Namespace) -> int:
    window = TimeWindow(start=args.since, end=args.until)
    if window.start and window.end and window.start >= window.end:
        LOG.error("--since must be earlier than --until")
        return 2

    try:
        files = discover_log_files(args.log_dir, args.base_name)
    except FileNotFoundError as exc:
        LOG.error("%s", exc)
        return 2
    if not files:
        LOG.error("no files matching %s found in %s", args.base_name, args.log_dir)
        return 2

    components = {c.lower() for c in args.component} or None
    records, stats = load_records(files, window, components)
    counts = aggregate_counts(records)
    bursts = detect_bursts(records, window=args.burst_window, threshold=args.burst_threshold)
    summary = build_summary(records, stats, window, bursts, counts)

    csv_path = args.out_dir / f"{args.prefix}.csv"
    json_path = args.out_dir / f"{args.prefix}.json"
    try:
        rows = write_csv(csv_path, counts)
        write_json(json_path, summary)
    except OSError as exc:
        LOG.error("failed to write output: %s", exc)
        return 1

    print(
        f"{stats.lines_parsed} records from {stats.files_read} files, "
        f"{len(counts)} components, {len(bursts)} bursts"
    )
    print(f"  csv : {csv_path} ({rows} rows)")
    print(f"  json: {json_path}")
    if stats.lines_malformed:
        print(f"  warning: {stats.lines_malformed} malformed lines skipped", file=sys.stderr)

    if args.fail_on_burst and bursts:
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.verbose)
    try:
        return run(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
