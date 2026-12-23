"""courseware/decide.py 的测试：临时原件库 -> decisions JSON + 拼图。"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import sys
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

TK_ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, TK_ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # 注册后才能被 multiprocessing 按模块名 pickle
    spec.loader.exec_module(module)
    return module


decide = _load("cw_decide", "courseware/decide.py")
detect = _load("cw_detect", "courseware/detect.py")

TMP_BASE = Path(os.environ.get("BBUAA_TEST_TMP", "/tmp/gs/_bbuaa_dev/w2"))


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (640, 360)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def busy_slide() -> bytes:
    image = Image.new("RGB", (640, 360), (250, 250, 250))
    for x in range(0, 640, 7):
        for y in range(0, 360, 7):
            image.putpixel((x, y), (30, 30, 30))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


class _DictOcr:
    def __init__(self, mapping: dict[str, str]) -> None:
        self._mapping = mapping

    def get(self, sha256: str, default: str = "") -> str:
        return self._mapping.get(sha256, default)


class DecideTests(unittest.TestCase):
    def setUp(self) -> None:
        TMP_BASE.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(dir=TMP_BASE))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.rules = detect.load_rules()
        self.raw = self.root / "raw" / "course-1" / "sub-1"

    def build(self, pages: list[tuple[bytes | None, str]]) -> dict[str, str]:
        """pages: [(图片字节或 None, OCR 文本)]，返回 {sha256: 文本}。"""
        self.raw.mkdir(parents=True, exist_ok=True)
        entries, ocr = [], {}
        for index, (data, text) in enumerate(pages, 1):
            name = f"{index:04d}.jpg"
            if data is None:
                entries.append({"n": index, "file": name, "sha256": "", "status": "missing"})
                continue
            (self.raw / name).write_bytes(data)
            sha = hashlib.sha256(data).hexdigest()
            ocr[sha] = text
            entries.append({
                "n": index, "file": name, "sha256": sha,
                "width": 640, "height": 360, "time_sec": index, "status": "ok",
            })
        (self.raw / "manifest.json").write_text(
            json.dumps({
                "course_id": "course-1", "sub_id": "sub-1", "lecture": "第01讲",
                "course": "测试课", "teacher": "测试教师", "status": "ok", "pages": entries,
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        return ocr

    def test_black_similar_and_keep(self) -> None:
        black = jpeg((0, 0, 0))
        ocr = self.build([(black, ""), (black, ""), (busy_slide(), "")])
        _manifest, decisions, blobs = decide.decide_lecture(self.raw, self.rules, _DictOcr(ocr))

        self.assertEqual(decisions["1"]["action"], "drop")
        self.assertTrue(any(reason.startswith("black") for reason in decisions["1"]["reasons"]))
        self.assertEqual(decisions["2"]["action"], "drop")
        self.assertIn("similar_to:1", decisions["2"]["reasons"])
        self.assertEqual(decisions["3"]["action"], "keep")
        self.assertEqual(decisions["3"]["reasons"], [])
        self.assertEqual(sorted(blobs), [1, 2, 3])

    def test_unreadable_page_is_kept(self) -> None:
        ocr = self.build([(busy_slide(), ""), (None, "")])
        _manifest, decisions, _blobs = decide.decide_lecture(self.raw, self.rules, _DictOcr(ocr))
        self.assertEqual(decisions["2"]["action"], "keep")
        self.assertEqual(decisions["2"]["reasons"], ["unreadable"])

    def test_ocr_text_drives_the_action(self) -> None:
        slide = busy_slide()
        ocr = self.build([
            (slide, "70000001 70000002 70000003"),
            (jpeg((250, 250, 250)), "精度统计 70000001"),
            (jpeg((240, 240, 240)), "无关内容"),
        ])
        _manifest, decisions, _blobs = decide.decide_lecture(self.raw, self.rules, _DictOcr(ocr))
        self.assertEqual(decisions["1"]["action"], "drop")
        self.assertEqual(decisions["2"]["action"], "review")
        self.assertEqual(decisions["3"]["action"], "keep")

    def test_actions_are_limited_to_keep_drop_review(self) -> None:
        ocr = self.build([(busy_slide(), ""), (jpeg((0, 0, 0)), ""), (jpeg((255, 255, 255)), "")])
        _manifest, decisions, _blobs = decide.decide_lecture(self.raw, self.rules, _DictOcr(ocr))
        for entry in decisions.values():
            self.assertIn(entry["action"], ("keep", "drop", "review"))
            self.assertIsInstance(entry["reasons"], list)

    def test_cli_writes_decisions_and_grids(self) -> None:
        black = jpeg((0, 0, 0))
        ocr = self.build([
            (black, ""),
            (black, ""),
            (busy_slide(), "70000001"),
            (jpeg((250, 250, 250)), ""),
        ])
        with (self.root / "ocr_cache.jsonl").open("w", encoding="utf-8") as handle:
            for sha, text in ocr.items():
                handle.write(json.dumps({"sha256": sha, "text": text}, ensure_ascii=False) + "\n")

        grids = self.root / "review"
        decide.main([
            "--root", str(self.root), "--workers", "1", "--grid-dir", str(grids),
        ])

        out = self.root / "decisions" / "course-1" / "sub-1.json"
        self.assertTrue(out.exists())
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema"], 1)
        self.assertEqual(payload["rules_sha256"], detect.rules_sha256())
        self.assertEqual(payload["pages"]["3"]["action"], "review")
        self.assertEqual(payload["pages"]["4"]["action"], "keep")

        written = sorted(path.name for path in (grids / "course-1").glob("*.jpg"))
        self.assertTrue(any(name.startswith("sub-1_drop") for name in written), written)
        self.assertTrue(any(name.startswith("sub-1_review") for name in written), written)

        raw_text = out.read_text(encoding="utf-8")
        self.assertNotIn("70000001", raw_text)

    def test_cli_can_skip_grids(self) -> None:
        self.build([(busy_slide(), ""), (jpeg((0, 0, 0)), "")])
        decide.main(["--root", str(self.root), "--workers", "1", "--no-grids"])
        self.assertTrue((self.root / "decisions" / "course-1" / "sub-1.json").exists())
        self.assertFalse((self.root / "grids").exists())


if __name__ == "__main__":
    unittest.main()
