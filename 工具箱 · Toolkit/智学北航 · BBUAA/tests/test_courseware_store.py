# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

TK = Path(__file__).resolve().parent.parent
if str(TK) not in sys.path:
    sys.path.insert(0, str(TK))

import json
import tempfile
import unittest

from courseware import store


class PageWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write(self, data: bytes, n: int = 1) -> store.PageWriter:
        writer = store.PageWriter(self.root, "138926", "123", n)
        with writer:
            writer.write(data)
        return writer

    def test_writes_file_and_records_sha(self) -> None:
        writer = self.write(b"abc")
        self.assertEqual(writer.action, "written")
        self.assertEqual(writer.size, 3)
        path = store.page_path(self.root, "138926", "123", 1)
        self.assertEqual(path.name, "0001.jpg")
        self.assertEqual(path.read_bytes(), b"abc")
        self.assertEqual(writer.sha256, store.sha256_bytes(b"abc"))

    def test_same_content_is_skipped(self) -> None:
        self.write(b"abc")
        again = self.write(b"abc")
        self.assertEqual(again.action, "skipped")
        self.assertEqual(store.page_path(self.root, "138926", "123", 1).read_bytes(), b"abc")

    def test_different_content_raises_and_keeps_original(self) -> None:
        self.write(b"abc")
        with self.assertRaises(store.StoreError):
            self.write(b"xyz")
        path = store.page_path(self.root, "138926", "123", 1)
        self.assertEqual(path.read_bytes(), b"abc")
        leftovers = sorted(p.name for p in path.parent.iterdir())
        self.assertEqual(leftovers, ["0001.jpg"])

    def test_exception_inside_with_discards_temp(self) -> None:
        writer = store.PageWriter(self.root, "138926", "123", 2)
        with self.assertRaises(RuntimeError):
            with writer:
                writer.write(b"partial")
                raise RuntimeError("boom")
        directory = store.lecture_dir(self.root, "138926", "123")
        self.assertEqual(sorted(p.name for p in directory.iterdir()), [])

    def test_streamed_chunks_match_sha(self) -> None:
        writer = store.PageWriter(self.root, "c", "s", 3)
        with writer:
            for chunk in (b"ab", b"cd", b"ef"):
                writer.write(chunk)
        self.assertEqual(writer.sha256, store.sha256_bytes(b"abcdef"))
        self.assertEqual(writer.size, 6)


class ManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_roundtrip(self) -> None:
        manifest = store.new_manifest("138926", "123", lecture=11, title="t", course="c", teacher="x")
        manifest["status"] = "ok"
        manifest["timeline_len"] = 1
        manifest["pages"] = [store.page_entry(1, file="0001.jpg", sha256="s", bytes=3)]
        store.write_manifest(self.root, "138926", "123", manifest)
        loaded = store.read_manifest(self.root, "138926", "123")
        self.assertEqual(loaded, manifest)
        self.assertEqual(loaded["schema"], 1)
        self.assertEqual(
            sorted(loaded["pages"][0]),
            ["bytes", "error", "file", "height", "n", "sha256", "status", "time_sec", "width"],
        )

    def test_missing_and_broken_manifest_return_none(self) -> None:
        self.assertIsNone(store.read_manifest(self.root, "1", "2"))
        path = store.manifest_path(self.root, "1", "2")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        self.assertIsNone(store.read_manifest(self.root, "1", "2"))

    def test_pages_intact(self) -> None:
        writer = store.PageWriter(self.root, "c", "s", 1)
        with writer:
            writer.write(b"abc")
        manifest = store.new_manifest("c", "s")
        manifest["pages"] = [
            store.page_entry(1, file="0001.jpg", sha256=writer.sha256, bytes=3)
        ]
        self.assertTrue(store.pages_intact(self.root, "c", "s", manifest))
        manifest["pages"][0]["bytes"] = 4
        self.assertFalse(store.pages_intact(self.root, "c", "s", manifest))
        manifest["pages"][0]["bytes"] = 3
        manifest["pages"][0]["status"] = "failed"
        self.assertFalse(store.pages_intact(self.root, "c", "s", manifest))
        manifest["pages"][0]["status"] = "ok"
        store.page_path(self.root, "c", "s", 1).unlink()
        self.assertFalse(store.pages_intact(self.root, "c", "s", manifest))
        self.assertFalse(store.pages_intact(self.root, "c", "s", store.new_manifest("c", "s")))


if __name__ == "__main__":
    unittest.main()
