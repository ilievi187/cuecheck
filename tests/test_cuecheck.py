import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from cuecheck import inspect


def cue(i, start, end, text):
    return f"{i}\n00:00:{start} --> 00:00:{end}\n{text}"


class CueCheckTests(unittest.TestCase):
    def codes(self, text):
        return [issue.code for issue in inspect(text)]

    def test_clean_bulgarian_bom_crlf_and_adjacent_cues(self):
        src = "\ufeff" + "\r\n\r\n".join(
            c.replace("\n", "\r\n") for c in (
                cue(1, "00,000", "02,000", "Здравейте!"),
                cue(2, "02,000", "04,000", "Добро утро.")))
        self.assertEqual(self.codes(src), [])

    def test_nested_overlaps_keep_long_cue_active(self):
        src = "\n\n".join((cue(1, "00,000", "12,000", "One"),
                           cue(2, "01,000", "02,000", "Two"),
                           cue(3, "03,000", "04,000", "Three")))
        overlaps = inspect(src)
        self.assertEqual([o.cue for o in overlaps], [2, 3])
        self.assertTrue(all("#1" in o.message for o in overlaps))

    def test_out_of_order_still_checks_overlap(self):
        self.assertCountEqual(
            self.codes(cue(1, "04,000", "06,000", "A") + "\n\n" + cue(2, "03,000", "05,000", "B")),
            ["out-of-order", "overlap"],
        )

    def test_invalid_duration_and_missing_text(self):
        self.assertCountEqual(self.codes(cue(1, "02,000", "01,000", "")), ["bad-duration", "no-text"])

    def test_recovers_after_invalid_timing(self):
        src = "1\n00:99:00,000 --> 00:00:02,000\nInvalid\n\n" + cue(2, "02,000", "02,000", "A")
        self.assertEqual(self.codes(src), ["bad-timing", "bad-duration"])

    def test_markup_not_counted_and_entities_decoded(self):
        self.assertEqual(inspect(cue(1, "00,000", "01,000", "<i>A&amp;B</i>"), 3, 3), [])

    def test_empty_file(self):
        self.assertEqual(self.codes(" \n\t"), ["empty-file"])

    def test_cli_json_strict_and_input_failure(self):
        with tempfile.TemporaryDirectory() as root:
            sample = Path(root) / "sample.srt"
            sample.write_text(cue(1, "00,000", "00,100", "Тест"), encoding="utf-8-sig")
            cli = [sys.executable, str(Path(__file__).resolve().parents[1] / "cuecheck.py"), str(sample)]
            result = subprocess.run(cli + ["--json"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)[0]["code"], "fast-reading")
            self.assertEqual(subprocess.run(cli + ["--strict"], capture_output=True).returncode, 1)
            self.assertEqual(subprocess.run(cli + ["--max-cps", "nan"], capture_output=True).returncode, 2)
            sample.unlink()
            self.assertEqual(subprocess.run(cli, capture_output=True).returncode, 2)
