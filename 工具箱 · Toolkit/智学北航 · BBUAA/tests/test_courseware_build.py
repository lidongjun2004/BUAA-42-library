# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

TK = Path(__file__).resolve().parent.parent
if str(TK) not in sys.path:
    sys.path.insert(0, str(TK))

import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from courseware import build, store


def jpeg_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 36), color).save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def extract_jpegs(data: bytes) -> list[bytes]:
    pages = []
    for match in re.finditer(rb"stream\r?\n", data):
        start = match.end()
        end = data.find(b"endstream", start)
        if end == -1:
            continue
        blob = data[start:end].rstrip(b"\r\n")
        if blob[:2] == b"\xff\xd8":
            pages.append(blob)
    return pages


class BuildTests(unittest.TestCase):
    CID = "138926"
    SID = "123"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.page_bytes = {n: jpeg_bytes((n * 20, 0, 0)) for n in range(1, 6)}
        self.make_lecture()

    def make_lecture(self, status: str = "ok") -> None:
        pages = []
        for n, data in self.page_bytes.items():
            writer = store.PageWriter(self.root, self.CID, self.SID, n)
            with writer:
                writer.write(data)
            pages.append(
                store.page_entry(
                    n,
                    file=store.page_name(n),
                    sha256=writer.sha256,
                    bytes=writer.size,
                    width=64,
                    height=36,
                    time_sec=n,
                )
            )
        manifest = store.new_manifest(self.CID, self.SID, lecture=11)
        manifest.update(status=status, timeline_len=len(pages), pages=pages)
        store.write_manifest(self.root, self.CID, self.SID, manifest)

    def write_decisions(self, actions: dict[str, str], name: str | None = None) -> Path:
        path = build.decisions_path(self.root, self.CID, self.SID) if name is None else self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "rules_sha256": "0" * 64,
                    "pages": {k: {"action": v, "reasons": []} for k, v in actions.items()},
                }
            ),
            encoding="utf-8",
        )
        return path

    def write_overrides(self, payload: dict) -> Path:
        path = self.root / "overrides.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_keeps_only_keep_pages_and_maps_numbers(self) -> None:
        self.write_decisions({"1": "keep", "2": "drop", "3": "keep", "4": "drop", "5": "keep"})
        out = self.root / "final.pdf"
        summary = build.build_lecture(self.root, self.CID, self.SID, out)
        self.assertEqual(summary["pages_out"], 3)
        self.assertEqual(summary["map"], {"1": 1, "3": 2, "5": 3})
        self.assertEqual(summary["dropped"], [2, 4])
        self.assertEqual(extract_jpegs(out.read_bytes()), [self.page_bytes[1], self.page_bytes[3], self.page_bytes[5]])
        pagemap = json.loads(Path(summary["pagemap"]).read_text(encoding="utf-8"))
        self.assertEqual(pagemap["map"], {"1": 1, "3": 2, "5": 3})
        self.assertEqual(pagemap["course_id"], self.CID)
        self.assertEqual(pagemap["sub_id"], self.SID)

    def test_review_without_decision_errors_and_lists_pages(self) -> None:
        self.write_decisions({"1": "keep", "2": "review", "3": "keep", "4": "drop", "5": "keep"})
        with self.assertRaises(build.BuildError) as ctx:
            build.build_lecture(self.root, self.CID, self.SID, self.root / "a.pdf")
        self.assertIn("[2]", str(ctx.exception))
        self.assertFalse((self.root / "a.pdf").exists())

    def test_review_as_drop(self) -> None:
        self.write_decisions({"1": "keep", "2": "review", "3": "keep", "4": "drop", "5": "keep"})
        summary = build.build_lecture(self.root, self.CID, self.SID, self.root / "a.pdf", review_as="drop")
        self.assertEqual(summary["review_rejected"], [2])
        self.assertEqual(summary["map"], {"1": 1, "3": 2, "5": 3})

    def test_review_as_keep(self) -> None:
        self.write_decisions({"1": "keep", "2": "review", "3": "keep", "4": "drop", "5": "keep"})
        summary = build.build_lecture(
            self.root, self.CID, self.SID, self.root / "b.pdf", review_as="keep"
        )
        self.assertEqual(summary["review_rejected"], [])
        self.assertEqual(summary["review_kept"], [2])
        self.assertEqual(summary["map"], {"1": 1, "2": 2, "3": 3, "5": 4})

    def test_overrides_beat_decisions(self) -> None:
        self.write_decisions({"1": "keep", "2": "drop", "3": "review", "4": "keep", "5": "drop"})
        self.write_overrides({f"{self.CID}/{self.SID}": {"2": "keep", "3": "keep", "4": "drop"}})
        summary = build.build_lecture(self.root, self.CID, self.SID, self.root / "c.pdf")
        self.assertEqual(summary["map"], {"1": 1, "2": 2, "3": 3})
        self.assertEqual(summary["review_rejected"], [])

    def test_missing_decisions_file_errors(self) -> None:
        with self.assertRaises(build.BuildError) as ctx:
            build.build_lecture(self.root, self.CID, self.SID, self.root / "d.pdf")
        self.assertIn("缺少判定文件", str(ctx.exception))

    def test_missing_page_entry_errors(self) -> None:
        self.write_decisions({"1": "keep", "2": "drop"})
        with self.assertRaises(build.BuildError) as ctx:
            build.build_lecture(self.root, self.CID, self.SID, self.root / "e.pdf")
        self.assertIn("缺少这些页的条目", str(ctx.exception))
        self.assertIn("3", str(ctx.exception))

    def test_bad_action_errors(self) -> None:
        self.write_decisions({str(n): "keep" for n in range(1, 6)})
        path = build.decisions_path(self.root, self.CID, self.SID)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["pages"]["2"]["action"] = "maybe"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(build.BuildError):
            build.build_lecture(self.root, self.CID, self.SID, self.root / "f.pdf")

    def test_non_ok_manifest_errors(self) -> None:
        self.write_decisions({str(n): "keep" for n in range(1, 6)})
        self.make_lecture(status="failed")
        with self.assertRaises(build.BuildError):
            build.build_lecture(self.root, self.CID, self.SID, self.root / "g.pdf")

    def test_no_keep_pages_errors(self) -> None:
        self.write_decisions({str(n): "drop" for n in range(1, 6)})
        with self.assertRaises(build.BuildError):
            build.build_lecture(self.root, self.CID, self.SID, self.root / "h.pdf")

    def test_size_limit_reports_pages_and_size(self) -> None:
        self.write_decisions({str(n): "keep" for n in range(1, 6)})
        out = self.root / "big.pdf"
        with self.assertRaises(build.BuildError) as ctx:
            build.build_lecture(self.root, self.CID, self.SID, out, max_bytes=1024)
        message = str(ctx.exception)
        self.assertIn("5 页", message)
        self.assertIn("字节", message)
        self.assertEqual(build.MAX_BYTES, 100 * 1024 * 1024)

    def test_default_limit_is_100_mib(self) -> None:
        self.write_decisions({str(n): "keep" for n in range(1, 6)})
        summary = build.build_lecture(self.root, self.CID, self.SID, self.root / "ok.pdf")
        self.assertLess(summary["bytes"], build.MAX_BYTES)


if __name__ == "__main__":
    unittest.main()
