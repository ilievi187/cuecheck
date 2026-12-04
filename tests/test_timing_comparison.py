import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / "cuecheck.py")]


def track(*times):
    return "\n\n".join(
        f"{i}\n00:00:{start} --> 00:00:{end}\nсубтитър"
        for i, (start, end) in enumerate(times, 1)
    )


class TimingComparisonTests(unittest.TestCase):
    def run_pair(self, left, right, *flags):
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / name for name in ("left with space.srt", "right.srt")]
            for path, data in zip(paths, (left, right)):
                path.write_bytes(data.encode("utf-8-sig"))
            snapshots = [path.read_bytes() for path in paths]
            run = subprocess.run(CLI + [str(paths[0]), "--compare", str(paths[1]), *flags],
                                 capture_output=True, text=True)
            self.assertEqual([path.read_bytes() for path in paths], snapshots)
            return run

    def test_equal_bilingual_with_bom_and_crlf(self):
        left = track(("00,200", "01,700"), ("02,000", "04,000"))
        right = left.replace("субтитър", "test").replace("\n", "\r\n")
        result = self.run_pair(left, right, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["matched_pairs"], 2)

    def test_shift_at_threshold_is_accepted(self):
        left = track(("01,000", "03,000"))
        right = track(("01,250", "03,250"))
        result = self.run_pair(left, right, "--json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["issues"], [])

    def test_end_drift_with_matched_start(self):
        left = track(("01,000", "03,000"))
        right = track(("01,100", "03,400"))
        result = self.run_pair(left, right, "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["issues"],
                         [{"type": "timing", "left": 1, "right": 1,
                           "start_delta_ms": 100, "end_delta_ms": 400}])

    def test_unmatched_on_both_sides_without_a_cascade(self):
        left = track(("01,000", "02,000"), ("04,300", "04,900"),
                     ("05,000", "06,000"), ("08,000", "09,000"))
        right = track(("01,000", "02,000"), ("04,000", "04,400"),
                      ("05,000", "06,000"), ("08,000", "09,000"), ("12,000", "13,000"))
        result = self.run_pair(left, right, "--json", "--match-window-ms", "280")
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(report["matched_pairs"], 3)
        self.assertEqual([(issue["type"], issue.get("left") or issue.get("right")) for issue in report["issues"]],
                         [("right_only", 2), ("left_only", 2), ("right_only", 5)])

    def test_extra_shot_inside_match_window_uses_closer_cue(self):
        left = track(("01,000", "02,000"), ("04,000", "04,500"), ("05,000", "06,000"))
        right = track(("01,000", "02,000"), ("05,000", "06,000"))
        result = self.run_pair(left, right, "--json")
        report = json.loads(result.stdout)
        self.assertEqual(report["matched_pairs"], 2)
        self.assertEqual(report["issues"], [{"type":"left_only","left":2,"start_ms":4000}])

    def test_comparison_only_offset(self):
        left = track(("01,000", "02,000"), ("04,000", "06,000"))
        right = track(("01,500", "02,500"), ("04,500", "06,500"))
        result = self.run_pair(left, right, "--right-offset-ms", "-500", "--json")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["issues"], [])

    def test_out_of_order_is_input_error(self):
        left = track(("04,000", "05,000"), ("01,000", "02,000"))
        right = track(("01,000", "02,000"))
        result = self.run_pair(left, right, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("out-of-order", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_overlapping_tracks_comparable(self):
        left = track(("00,000", "03,000"), ("02,000", "05,000"))
        result = self.run_pair(left, left)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2 matched pair(s)", result.stdout)


if __name__ == "__main__":
    unittest.main()
