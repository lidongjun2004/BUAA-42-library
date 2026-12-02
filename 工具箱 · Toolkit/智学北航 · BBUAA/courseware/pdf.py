# -*- coding: utf-8 -*-
"""把图片逐页写进 PDF：JPEG 原字节直接作为 DCTDecode 流嵌入，不解码、不重压。

- 逐页流式：内存里最多一页；页面尺寸从 JPEG 头读，不解码像素。
- 非 JPEG（例如 PNG）才用 Pillow 转一次 JPEG，并在返回值的 converted 里报告页号。
- 不引入新依赖：只用标准库 + Pillow（仅用于非 JPEG 转码）。
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Iterable

# SOF0..SOF15 里真正带尺寸的段（排除 DHT=C4、JPG=C8、DAC=CC）
_SOF_MARKERS = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)
_COLORSPACE = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}


@dataclass
class PdfResult:
    pages: int
    bytes: int
    path: str = ""
    converted: list[int] = field(default_factory=list)  # 被转码成 JPEG 的页号（从 1 起）


def is_jpeg(data: bytes) -> bool:
    return data[:2] == b"\xff\xd8"


def read_jpeg_info(data: bytes) -> tuple[int, int, int]:
    """从 JPEG 头读 (宽, 高, 分量数)，不解码像素。"""
    if not is_jpeg(data):
        raise ValueError("不是 JPEG")
    size = len(data)
    i = 2
    while i + 1 < size:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:  # 填充字节
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # 无参数段
            i += 2
            continue
        if marker in (0xD9, 0xDA):  # EOI / SOS：后面是熵编码数据
            break
        if i + 4 > size:
            break
        length = int.from_bytes(data[i + 2 : i + 4], "big")
        if length < 2:
            raise ValueError("JPEG 段长度非法")
        if marker in _SOF_MARKERS:
            if i + 10 > size:
                break
            height = int.from_bytes(data[i + 5 : i + 7], "big")
            width = int.from_bytes(data[i + 7 : i + 9], "big")
            components = data[i + 9]
            if width <= 0 or height <= 0:
                raise ValueError("JPEG 尺寸非法")
            return width, height, components
        i += 2 + length
    raise ValueError("JPEG 头里没有 SOF 段")


def read_jpeg_size(data: bytes) -> tuple[int, int]:
    width, height, _ = read_jpeg_info(data)
    return width, height


def to_jpeg(data: bytes, quality: int = 92) -> bytes:
    """非 JPEG 转一次 JPEG（唯一的转码点）。"""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        rgb = image.convert("RGB")
        buffer = io.BytesIO()
        rgb.save(buffer, format="JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


class _Writer:
    """按字节记账的文件写入器（用来记 xref 偏移）。"""

    def __init__(self, fh: BinaryIO) -> None:
        self.fh = fh
        self.pos = 0

    def raw(self, data: bytes) -> None:
        self.fh.write(data)
        self.pos += len(data)

    def line(self, text: str) -> None:
        self.raw((text + "\n").encode("ascii"))


def _load(source: Any) -> bytes:
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source)
    return Path(source).read_bytes()


def write_pdf(
    sources: Iterable[Any],
    out_path: str | Path,
    *,
    dpi: float = 150.0,
    jpeg_quality: int = 92,
) -> PdfResult:
    """把 sources（bytes 或文件路径）逐页写成 PDF，返回 PdfResult。

    页面尺寸 = 像素 / dpi * 72（pt）。JPEG 页的图像流与输入逐字节一致。
    任何一页失败都会删掉临时文件，不留半成品。
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f".{out_path.name}.tmp-{os.getpid()}")
    offsets: dict[int, int] = {}
    page_objs: list[int] = []
    converted: list[int] = []
    next_obj = 3  # 1 = Catalog, 2 = Pages，最后补写
    pages = 0
    try:
        with open(tmp, "wb") as fh:
            writer = _Writer(fh)
            writer.raw(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
            for number, source in enumerate(sources, 1):
                data = _load(source)
                if not is_jpeg(data):
                    try:
                        data = to_jpeg(data, jpeg_quality)
                    except Exception as exc:  # 既不是 JPEG 也转不了
                        raise ValueError(
                            f"第 {number} 页既不是 JPEG 也无法转码：{type(exc).__name__}"
                        ) from exc
                    converted.append(number)
                width, height, components = read_jpeg_info(data)
                colorspace = _COLORSPACE.get(components)
                if colorspace is None:
                    raise ValueError(f"第 {number} 页 JPEG 分量数 {components} 不支持")
                page_w = width / dpi * 72.0
                page_h = height / dpi * 72.0

                image_obj, content_obj, page_obj = next_obj, next_obj + 1, next_obj + 2
                next_obj += 3

                offsets[image_obj] = writer.pos
                writer.line(f"{image_obj} 0 obj")
                writer.line(
                    f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
                    f"/ColorSpace {colorspace} /BitsPerComponent 8 /Filter /DCTDecode "
                    f"/Length {len(data)} >>"
                )
                writer.raw(b"stream\n")
                writer.raw(data)
                writer.raw(b"\nendstream\nendobj\n")

                content = f"q {page_w:.2f} 0 0 {page_h:.2f} 0 0 cm /Im0 Do Q\n"
                offsets[content_obj] = writer.pos
                writer.line(f"{content_obj} 0 obj")
                writer.line(f"<< /Length {len(content)} >>")
                writer.raw(b"stream\n")
                writer.raw(content.encode("ascii"))
                writer.raw(b"endstream\nendobj\n")

                offsets[page_obj] = writer.pos
                writer.line(f"{page_obj} 0 obj")
                writer.line(
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w:.2f} {page_h:.2f}] "
                    f"/Resources << /XObject << /Im0 {image_obj} 0 R >> >> "
                    f"/Contents {content_obj} 0 R >>"
                )
                writer.line("endobj")
                page_objs.append(page_obj)
                pages += 1

            if pages == 0:
                raise ValueError("没有页面")
            kids = " ".join(f"{obj} 0 R" for obj in page_objs)
            offsets[2] = writer.pos
            writer.line("2 0 obj")
            writer.line(f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>")
            writer.line("endobj")
            offsets[1] = writer.pos
            writer.line("1 0 obj")
            writer.line("<< /Type /Catalog /Pages 2 0 R >>")
            writer.line("endobj")

            xref_pos = writer.pos
            writer.raw(f"xref\n0 {next_obj}\n".encode("ascii"))
            writer.raw(b"0000000000 65535 f \n")
            for obj in range(1, next_obj):
                writer.raw(b"%010d 00000 n \n" % offsets[obj])
            writer.raw(
                f"trailer\n<< /Size {next_obj} /Root 1 0 R >>\n"
                f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
            )
        os.replace(tmp, out_path)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise
    return PdfResult(
        pages=pages, bytes=out_path.stat().st_size, path=str(out_path), converted=converted
    )
