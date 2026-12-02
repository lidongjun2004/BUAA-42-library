# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

TK = Path(__file__).resolve().parent.parent
if str(TK) not in sys.path:
    sys.path.insert(0, str(TK))

import io
import re
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from courseware import pdf


def jpeg_bytes(color: tuple[int, int, int], size: tuple[int, int] = (64, 36)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (48, 24)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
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


class JpegHeaderTests(unittest.TestCase):
    def test_reads_size_without_decoding(self) -> None:
        data = jpeg_bytes((10, 20, 30), (128, 720))
        self.assertEqual(pdf.read_jpeg_size(data), (128, 720))
        width, height, components = pdf.read_jpeg_info(data)
        self.assertEqual((width, height, components), (128, 720, 3))

    def test_rejects_non_jpeg(self) -> None:
        with self.assertRaises(ValueError):
            pdf.read_jpeg_info(png_bytes((0, 0, 0)))
        with self.assertRaises(ValueError):
            pdf.read_jpeg_info(b"\xff\xd8\xff\xd9")


class WritePdfTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_embedded_jpeg_bytes_are_identical(self) -> None:
        pages = [jpeg_bytes((i, i, i)) for i in range(5)]
        out = self.root / "out.pdf"
        result = pdf.write_pdf(pages, out)
        self.assertEqual(result.pages, 5)
        self.assertEqual(result.converted, [])
        data = out.read_bytes()
        self.assertEqual(extract_jpegs(data), pages)
        for page in pages:
            self.assertIn(page, data)
        self.assertEqual(result.bytes, out.stat().st_size)

    def test_streams_from_paths_one_page_at_a_time(self) -> None:
        paths = []
        for i in range(3):
            path = self.root / f"{i}.jpg"
            path.write_bytes(jpeg_bytes((i, 0, 0)))
            paths.append(path)
        result = pdf.write_pdf(iter(paths), self.root / "p.pdf")
        self.assertEqual(result.pages, 3)
        self.assertEqual(extract_jpegs((self.root / "p.pdf").read_bytes()),
                         [p.read_bytes() for p in paths])

    def test_page_size_follows_jpeg_header(self) -> None:
        out = self.root / "size.pdf"
        pdf.write_pdf([jpeg_bytes((0, 0, 0), (300, 150))], out, dpi=150.0)
        text = out.read_bytes().decode("latin-1")
        self.assertIn("/MediaBox [0 0 144.00 72.00]", text)
        self.assertIn("/Width 300 /Height 150", text)
        self.assertIn("/Filter /DCTDecode", text)

    def test_non_jpeg_is_converted_once_and_reported(self) -> None:
        out = self.root / "mix.pdf"
        result = pdf.write_pdf([jpeg_bytes((1, 2, 3)), png_bytes((4, 5, 6))], out)
        self.assertEqual(result.converted, [2])
        embedded = extract_jpegs(out.read_bytes())
        self.assertEqual(len(embedded), 2)
        self.assertEqual(embedded[0], jpeg_bytes((1, 2, 3)))
        self.assertTrue(pdf.is_jpeg(embedded[1]))

    def test_no_pages_raises_and_leaves_no_file(self) -> None:
        out = self.root / "empty.pdf"
        with self.assertRaises(ValueError):
            pdf.write_pdf([], out)
        self.assertFalse(out.exists())
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [])

    def test_failure_midway_leaves_no_partial_file(self) -> None:
        out = self.root / "bad.pdf"
        with self.assertRaises(ValueError):
            pdf.write_pdf([jpeg_bytes((0, 0, 0)), b"not an image"], out)
        self.assertFalse(out.exists())
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
