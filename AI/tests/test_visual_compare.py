import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "visual_compare.py"


class VisualCompareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.before = self.root / "before.png"
        self.after = self.root / "after.png"

    def run_compare(self, *args):
        run = subprocess.run([sys.executable, "-B", str(SCRIPT), str(self.before), str(self.after), *map(str, args)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        return run.returncode, json.loads(run.stdout.decode("utf-8"))

    def test_identical_and_thresholded_pixels(self):
        first = Image.new("RGBA", (16, 16), (10, 20, 30, 255))
        first.save(self.before)
        first.save(self.after)
        code, result = self.run_compare()
        self.assertEqual((code, result["changed_pixels"]), (0, 0))
        first.putpixel((3, 4), (12, 20, 30, 255))
        first.save(self.after)
        code, result = self.run_compare("--threshold", "1")
        self.assertEqual((code, result["changed_pixels"], result["bbox"]), (1, 1, [3, 4, 4, 5]))
        code, result = self.run_compare("--threshold", "2")
        self.assertEqual((code, result["changed_pixels"]), (0, 0))
        self.assertEqual(result["human_acceptance"], "not_assessed")

    def test_transparent_rgb_and_alpha(self):
        Image.new("RGBA", (8, 8), (200, 30, 50, 0)).save(self.before)
        second = Image.new("RGBA", (8, 8), (1, 2, 3, 0))
        second.save(self.after)
        self.assertEqual(self.run_compare()[0], 0)
        second.putpixel((1, 1), (1, 2, 3, 20))
        second.save(self.after)
        code, result = self.run_compare()
        self.assertEqual((code, result["changed_pixels"], result["max_alpha_difference"]), (1, 1, 20))

    def test_mismatch_and_exclusive_outputs(self):
        Image.new("RGB", (9, 9)).save(self.before)
        Image.new("RGB", (9, 10)).save(self.after)
        code, result = self.run_compare()
        self.assertEqual(code, 2)
        self.assertIn("same viewport", result["error"])
        Image.new("RGB", (9, 9), "white").save(self.after)
        report, diff = self.root / "report.json", self.root / "diff.png"
        code, result = self.run_compare("--output", report, "--diff-output", diff)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(report.read_text(encoding="utf-8")), result)
        self.assertTrue(diff.is_file())
        old = report.read_bytes()
        old_diff = diff.read_bytes()
        old_before, old_after = self.before.read_bytes(), self.after.read_bytes()
        code, _ = self.run_compare("--output", report)
        self.assertEqual(code, 2)
        self.assertEqual(report.read_bytes(), old)
        code, _ = self.run_compare("--diff-output", diff)
        self.assertEqual(code, 2)
        self.assertEqual(diff.read_bytes(), old_diff)
        self.assertEqual((self.before.read_bytes(), self.after.read_bytes()), (old_before, old_after))

    def test_animated_input_is_rejected(self):
        first = Image.new("RGB", (4, 4), "red")
        second = Image.new("RGB", (4, 4), "blue")
        first.save(self.before, format="GIF", save_all=True, append_images=[second], duration=10, loop=0)
        first.save(self.after)
        code, result = self.run_compare()
        self.assertEqual(code, 2)
        self.assertIn("multi-frame", result["error"])

    def test_separate_regions_and_exif_orientation(self):
        first = Image.new("RGBA", (40, 16), (20, 30, 40, 255))
        first.save(self.before)
        first.putpixel((2, 3), (21, 30, 40, 255))
        first.putpixel((34, 12), (21, 30, 40, 255))
        first.save(self.after)
        code, result = self.run_compare("--tile-size", "8")
        self.assertEqual(code, 1)
        self.assertEqual(result["bbox"], [2, 3, 35, 13])
        self.assertEqual({tuple(x["bbox"]) for x in result["regions"]}, {(2, 3, 3, 4), (34, 12, 35, 13)})
        self.assertEqual(sum(x["changed_pixels"] for x in result["regions"]), 2)
        rotated = Image.new("RGB", (2, 3), (50, 80, 120))
        exif = Image.Exif()
        exif[274] = 6
        rotated.save(self.before, exif=exif)
        Image.new("RGB", (3, 2), (50, 80, 120)).save(self.after)
        code, result = self.run_compare()
        self.assertEqual((code, result["width"], result["height"]), (0, 3, 2))


if __name__ == "__main__":
    unittest.main()
