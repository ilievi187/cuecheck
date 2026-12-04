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


def analyze(text, max_cps=20.0, max_line=42, *, timing_only=False):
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
        return [Issue(0, 1, "error", "empty-file", "No subtitle cues found.")], []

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

        if timing_only:
            continue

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

    if timing_only:
        return sorted(issues, key=lambda issue: (issue.line, issue.code)), intervals

    latest_end = -1
    latest_cue = None
    for start, end, cue, line in sorted(intervals, key=lambda span: (span[0], span[2])):
        if start < latest_end:
            issues.append(Issue(cue, line, "error", "overlap", f"Overlaps cue #{latest_cue} (file order)."))
        if end > latest_end:
            latest_end, latest_cue = end, cue
    return sorted(issues, key=lambda issue: (issue.line, issue.code)), intervals


def inspect(text, max_cps=20.0, max_line=42):
    return analyze(text, max_cps, max_line)[0]


def compare_timings(left, right, threshold, window, offset):
    """Pair nearby cue starts in order, preferring a closer next cue."""
    i = j = matches = 0
    issues = []

    def unmatched(side, cue):
        issues.append({"type": f"{side}_only", side: cue[2], "start_ms": cue[0]})

    while i < len(left) and j < len(right):
        a, b = left[i], right[j]
        delta = b[0] + offset - a[0]
        distance = abs(delta)
        next_left_is_closer = i + 1 < len(left) and abs(b[0] + offset - left[i + 1][0]) < distance
        next_right_is_closer = j + 1 < len(right) and abs(right[j + 1][0] + offset - a[0]) < distance
        if delta > 0 and (distance > window or next_left_is_closer):
            unmatched("left", a)
            i += 1
        elif delta < 0 and (distance > window or next_right_is_closer):
            unmatched("right", b)
            j += 1
        else:
            end_delta = b[1] + offset - a[1]
            if max(distance, abs(end_delta)) > threshold:
                issues.append({"type": "timing", "left": a[2], "right": b[2],
                               "start_delta_ms": delta, "end_delta_ms": end_delta})
            matches += 1
            i += 1
            j += 1

    for cue in left[i:]:
        unmatched("left", cue)
    for cue in right[j:]:
        unmatched("right", cue)
    return {
        "left_cues": len(left), "right_cues": len(right), "matched_pairs": matches,
        "threshold_ms": threshold, "match_window_ms": window, "right_offset_ms": offset,
        "issues": issues,
    }


def compare_files(args):
    tracks = []
    invalid = False
    for path in (args.subtitle, args.compare):
        issues, cues = analyze(path.read_text(encoding="utf-8-sig"), timing_only=True)
        for issue in issues:
            print(f"{path}:{issue.line}: {issue.code}: {issue.message}", file=sys.stderr)
        invalid |= bool(issues)
        tracks.append(cues)
    if invalid:
        return 2
    report = compare_timings(*tracks, args.threshold_ms, args.match_window_ms, args.right_offset_ms)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f"{report['matched_pairs']} matched pair(s); {len(report['issues'])} finding(s).")
        for issue in report["issues"]:
            if issue["type"] == "timing":
                print(f"L#{issue['left']} / R#{issue['right']}: "
                      f"start {issue['start_delta_ms']:+d} ms, end {issue['end_delta_ms']:+d} ms")
            else:
                side = issue["type"].split("_")[0]
                print(f"{side.title()} cue #{issue[side]}: unmatched (starts at {issue['start_ms']} ms)")
    return int(bool(report["issues"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("subtitle", type=Path)
    parser.add_argument("--max-cps", type=float, default=20.0, help="characters per second (default: 20)")
    parser.add_argument("--max-line", type=int, default=42, help="characters per line (default: 42)")
    parser.add_argument("--json", action="store_true", help="emit structured issues")
    parser.add_argument("--compare", type=Path, help="compare timings to this SRT for the same edit")
    parser.add_argument("--threshold-ms", type=int, default=250, help="comparison tolerance (default: 250)")
    parser.add_argument("--match-window-ms", type=int, default=1500, help="comparison match window (default: 1500)")
    parser.add_argument("--right-offset-ms", type=int, default=0, help="signed comparison-only offset for the second SRT")
    parser.add_argument("--strict", action="store_true", help="fail on warnings as well")
    args = parser.parse_args(argv)
    if not 0 < args.max_cps < float("inf") or args.max_line < 1:
        parser.error("limits must be positive finite values")
    if args.compare and not 0 <= args.threshold_ms <= args.match_window_ms:
        parser.error("require 0 <= --threshold-ms <= --match-window-ms")
    try:
        if args.compare:
            return compare_files(args)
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
