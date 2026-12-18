import csv
import io
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from qkok_traffic_generator import coupons


class CouponTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(directory))

    def test_images_and_manifest(self):
        output = io.StringIO()
        for style in coupons.STYLES:
            with (
                redirect_stdout(output),
                patch(
                    "sys.argv", ["qkok-coupons", "--take", style, "--style", style, "--count", "3"]
                ),
            ):
                self.assertEqual(coupons.main(), 0)
            folder = Path("demo-output") / style
            self.assertTrue((folder / "COMPLETE").exists())
            with (folder / "codes.csv").open(encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len({r["code"] for r in rows}), 3)
            for row in rows:
                self.assertRegex(row["code"], "^DEMO[A-F0-9]{16}$")
                self.assertNotIn(row["code"], output.getvalue())
                with Image.open(folder / row["file"]) as image:
                    self.assertEqual(image.format, "PNG")
                    self.assertEqual(image.size, (800, 440))
                    image.verify()

    def test_no_overwrite_or_escape(self):
        for name, count in [("a", 0), ("b", 1001), ("../outside", 1)]:
            with self.assertRaises(ValueError):
                coupons.generate(name, "gift", count)
        folder = coupons.generate("test", "gift", 1)
        before = (folder / "codes.csv").read_bytes()
        with self.assertRaises(FileExistsError):
            coupons.generate("test", "coffee", 2)
        self.assertEqual(before, (folder / "codes.csv").read_bytes())

    def test_collision_is_incomplete(self):
        with (
            patch.object(coupons, "new_code", return_value="DEMO0123456789ABCDEF"),
            self.assertRaises(ValueError),
        ):
            coupons.generate("duplicate", "coffee", 2)
        self.assertFalse(Path("demo-output/duplicate/COMPLETE").exists())
