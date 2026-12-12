import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import wave

from PIL import Image


TOOL = Path(__file__).resolve().parents[1] / "tools" / "asset_inspector.py"


class AssetInspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "素材 空格"
        self.root.mkdir()
        Image.new("RGBA", (3, 2), (10, 20, 30, 128)).save(self.root / "甲.png")
        shutil.copyfile(self.root / "甲.png", self.root / "甲副本.png")
        with wave.open(str(self.root / "音频.wav"), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(1)
            audio.setframerate(8000)
            audio.writeframes(bytes(8000))
        (self.root / "视频.mp4").write_bytes(b"synthetic video placeholder")

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-B", str(TOOL), str(self.root), *map(str, args)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
        return result.returncode, json.loads(result.stdout.decode("utf-8"))

    def test_media_metadata_hashes_and_no_implicit_ffprobe(self):
        original = (self.root / "甲.png").read_bytes()
        code, result = self.cli()
        self.assertEqual(code, 0, result)
        by_path = {item["path"]: item for item in result["files"]}
        self.assertEqual((by_path["甲.png"]["image"]["width"], by_path["甲.png"]["image"]["height"]), (3, 2))
        self.assertTrue(by_path["甲.png"]["image"]["has_alpha_channel"])
        self.assertEqual(by_path["甲.png"]["image"]["transparency"]["kind"], "partially_transparent")
        self.assertEqual(by_path["音频.wav"]["duration"], {"status": "measured", "seconds": 1.0})
        self.assertEqual(by_path["视频.mp4"]["duration"]["status"], "not_measured")
        self.assertEqual(result["duplicate_content"][0]["paths"], ["甲.png", "甲副本.png"])
        self.assertEqual((self.root / "甲.png").read_bytes(), original)

    def test_alpha_opaque_transparent_palette_and_animation(self):
        Image.new("RGBA", (2, 1), (1, 2, 3, 255)).save(self.root / "opaque.png")
        Image.new("RGBA", (2, 1), (1, 2, 3, 0)).save(self.root / "clear.png")
        palette = Image.new("P", (2, 1))
        palette.putpalette([0, 0, 0, 255, 255, 255] + [0] * 762)
        palette.putdata([0, 1])
        palette.save(self.root / "palette.png", transparency=0)
        first = Image.new("RGB", (2, 2), "red")
        first.save(self.root / "animated.gif", save_all=True, append_images=[Image.new("RGB", (2, 2), "blue")], duration=10)
        code, result = self.cli()
        self.assertEqual(code, 0, result)
        images = {item["path"]: item["image"] for item in result["files"] if item["kind"] == "image"}
        self.assertTrue(images["opaque.png"]["has_alpha_channel"])
        self.assertEqual(images["opaque.png"]["transparency"]["kind"], "opaque")
        self.assertEqual(images["clear.png"]["transparency"]["kind"], "fully_transparent")
        self.assertEqual(images["palette.png"]["transparency"]["kind"], "partially_transparent")
        self.assertEqual(images["animated.gif"]["transparency"], {"status": "not_measured", "reason": "animated"})

    def test_manifest_findings_and_escaping_paths(self):
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps({"assets": [
            {"path": "甲.png", "asset_id": "character", "version": "v1", "status": "official", "references": ["missing.png"]},
            {"path": "甲副本.png", "asset_id": "character", "version": "v1", "status": "official"},
            {"path": "音频.wav", "asset_id": "character", "version": "v2", "status": "official"},
            {"path": "not-found.png"}]}, ensure_ascii=False), encoding="utf-8")
        code, result = self.cli("--manifest", manifest)
        self.assertEqual(code, 1, result)
        kinds = {item["kind"] for item in result["manifest"]["issues"]}
        self.assertTrue({"missing_asset", "missing_reference", "duplicate_official_version", "multiple_official_versions"}.issubset(kinds))
        self.assertEqual(result["manifest"]["references_scope"], "explicit_manifest_only")
        manifest.write_text(json.dumps({"assets": [{"path": "../outside.png"}]}), encoding="utf-8")
        self.assertEqual(self.cli("--manifest", manifest)[0], 2)

    def test_exclusive_report_bad_image_and_invalid_probe(self):
        report = self.base / "report.json"
        code, result = self.cli("--output", report)
        self.assertEqual(code, 0, result)
        original = report.read_bytes()
        self.assertEqual(self.cli("--output", report)[0], 2)
        self.assertEqual(report.read_bytes(), original)
        self.assertEqual(self.cli("--ffprobe", "relative-program.exe")[0], 2)
        fake = self.root / "untrusted.exe"
        fake.write_bytes(b"not an executable")
        code, result = self.cli("--ffprobe", fake)
        self.assertEqual(code, 2)
        self.assertIn("asset root", result["error"])
        (self.root / "broken.png").write_bytes(b"not an image")
        code, result = self.cli()
        self.assertEqual((code, result["status"]), (2, "incomplete"))
        self.assertTrue(any(item["path"] == "broken.png" for item in result["errors"]))

    def test_original_field_is_optional_and_validated(self):
        manifest = self.base / "original.json"
        manifest.write_text(json.dumps({"assets": [{"path": "甲.png"}, {"path": "甲副本.png", "original": True}]}), encoding="utf-8")
        self.assertEqual(self.cli("--manifest", manifest)[0], 0)
        manifest.write_text(json.dumps({"assets": [{"path": "甲.png", "original": "false"}]}), encoding="utf-8")
        self.assertEqual(self.cli("--manifest", manifest)[0], 2)

    def test_ffprobe_receives_verified_handle_and_pipe_only(self):
        spec = importlib.util.spec_from_file_location("asset_inspector_test_module", TOOL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = mock.Mock(returncode=0, stdout=b'{"format":{"duration":"1.25"}}')
        with (self.root / "视频.mp4").open("rb") as handle:
            with mock.patch.object(module.subprocess, "run", return_value=result) as run:
                duration = module.probe_duration(handle, Path("trusted-ffprobe"))
            self.assertEqual(duration, {"status": "measured", "seconds": 1.25})
            args, kwargs = run.call_args
            self.assertEqual(args[0][-2:], ["-i", "pipe:0"])
            self.assertEqual(args[0][args[0].index("-protocol_whitelist") + 1], "pipe")
            self.assertIs(kwargs["stdin"], handle)
            self.assertFalse(kwargs["shell"])
            self.assertEqual(kwargs["timeout"], 15)

    def test_large_image_transparency_is_not_decoded(self):
        spec = importlib.util.spec_from_file_location("asset_inspector_limit_test", TOOL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch.object(module, "MAX_TRANSPARENCY_PIXELS", 5):
            result = module.inspect_file(self.root.resolve(), "甲.png", self.root / "甲.png", None)
        self.assertEqual(result["image"]["transparency"], {"status": "not_measured", "reason": "pixel_limit"})
        with mock.patch.object(module, "MAX_HEADER_PIXELS", 5):
            result = module.inspect_file(self.root.resolve(), "甲.png", self.root / "甲.png", None)
        self.assertEqual(result["image"], {"status": "not_measured", "reason": "header_pixel_limit"})

    def test_outside_junction_is_skipped(self):
        outside = self.base / "outside"
        outside.mkdir()
        Image.new("RGB", (1, 1), "red").save(outside / "private.png")
        link = self.root / "linked"
        try:
            try:
                os.symlink(outside, link, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                import _winapi
                _winapi.CreateJunction(str(outside), str(link))
        except OSError:
            self.skipTest("Directory links are unavailable")
        try:
            code, result = self.cli()
            self.assertEqual(code, 0, result)
            self.assertEqual(result["skipped_links"], ["linked"])
            self.assertFalse(any("private" in item["path"] for item in result["files"]))
        finally:
            if os.name == "nt":
                os.rmdir(link)
            else:
                link.unlink()


if __name__ == "__main__":
    unittest.main()
