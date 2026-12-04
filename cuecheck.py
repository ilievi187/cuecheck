#!/usr/bin/env python3
"""Offline quality checks for SubRip (.srt) subtitles."""
import argparse
from dataclasses import asdict, dataclass
import html
import json
from pathlib import Path
import re
import sys

STAMP = r"([0-9]{2,}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})"
TIMING = re.compile(rf"{STAMP}\s+-->\s+{STAMP}(?:\s+.*)?")
MARKUP = re.compile(r"</?[A-Za-z][^>]*>|\{\\[^}]*\}")


@dataclass(frozen=True)
class Issue:
    cue: int
    line: int
    level: str
    code: str
    message: str


def milliseconds(groups):
    h, m, s, ms = map(int, groups)
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def inspect(text, max_cps=20.0, max_line=42):
    issues = []
    intervals = []
    previous_start = None
    if text.startswith("\ufeff"):
        text = text[1:]
    blocks = []
    block = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if line.strip():
            block.append((line_no, line.strip()))
        elif block:
            blocks.append(block)
            block = []
    if block:
        blocks.append(block)
    if not blocks:
        return [Issue(0, 1, "error", "empty-file", "No subtitle cues found.")]

    for cue, block in enumerate(blocks, 1):
        first_line, index = block[0]

        def flag(level, code, message, line=first_line):
            issues.append(Issue(cue, line, level, code, message))

        if not re.fullmatch(r"[0-9]+", index):
            flag("error", "bad-index", "Expected a numeric SRT cue index.")
            # Recover when the timing line itself starts the block.
            timing_offset = 0 if TIMING.fullmatch(index) else 1
        else:
            timing_offset = 1
        if timing_offset >= len(block):
            flag("error", "bad-timing", "Missing SRT timing line.")
            continue
        timing_line, timing = block[timing_offset]
        match = TIMING.fullmatch(timing)
        if not match:
            flag("error", "bad-timing", "Expected HH:MM:SS,mmm --> HH:MM:SS,mmm.", timing_line)
            continue
        start = milliseconds(match.groups()[:4])
        end = milliseconds(match.groups()[4:])
        if previous_start is not None and start < previous_start:
            flag("error", "out-of-order", "Start time is earlier than the previous cue.", timing_line)
        previous_start = start
        if end <= start:
            flag("error", "bad-duration", "End time must be after start time.", timing_line)
        else:
            intervals.append((start, end, cue, timing_line))

        counts = []
        for line_no, line in block[timing_offset + 1:]:
            visible = " ".join(html.unescape(MARKUP.sub("", line)).split())
            counts.append(len(visible))
            if len(visible) > max_line:
                flag("warning", "long-line", f"{len(visible)} characters on one line (limit {max_line}).", line_no)
        if not sum(counts):
            flag("warning", "no-text", "Cue has no visible text.", timing_line)
        elif end > start:
            cps = sum(counts) * 1000 / (end - start)
            if cps > max_cps:
                flag("warning", "fast-reading", f"{cps:.1f} chars/sec (limit {max_cps:g}).", timing_line)

    latest_end = -1
    latest_cue = None
    for start, end, cue, line in sorted(intervals, key=lambda span: (span[0], span[2])):
        if start < latest_end:
            issues.append(Issue(cue, line, "error", "overlap", f"Overlaps cue #{latest_cue} (file order)."))
        if end > latest_end:
            latest_end, latest_cue = end, cue
    return sorted(issues, key=lambda issue: (issue.line, issue.code))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("subtitle", type=Path)
    parser.add_argument("--max-cps", type=float, default=20.0, help="characters per second (default: 20)")
    parser.add_argument("--max-line", type=int, default=42, help="characters per line (default: 42)")
    parser.add_argument("--json", action="store_true", help="emit structured issues")
    parser.add_argument("--strict", action="store_true", help="fail on warnings as well")
    args = parser.parse_args(argv)
    if not 0 < args.max_cps < float("inf") or args.max_line < 1:
        parser.error("limits must be positive finite values")
    try:
        issues = inspect(args.subtitle.read_text(encoding="utf-8-sig"), args.max_cps, args.max_line)
    except (OSError, UnicodeError) as exc:
        print(f"cuecheck: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([asdict(issue) for issue in issues], ensure_ascii=False))
    elif not issues:
        print("No issues found.")
    else:
        for issue in issues:
            print(f"{issue.line}: {issue.level}: {issue.code}: {issue.message}")
    return int(any(issue.level == "error" or args.strict for issue in issues))


if __name__ == "__main__":
    sys.exit(main())
