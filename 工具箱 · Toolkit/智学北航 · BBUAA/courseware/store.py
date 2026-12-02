# -*- coding: utf-8 -*-
"""原件库读写：<root>/raw/<course_id>/<sub_id>/ 下的原始图片与 manifest.json。

规则：
- 页文件是服务器返回的原始字节，不解码、不重压、不去重；4 位页号从 1 开始。
- 写入一律「临时文件 + rename」；已存在且 sha256 相同 → 跳过；已存在但内容不同 → 报错，不覆盖。
- manifest.json 同样原子写入。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCHEMA = 1
MANIFEST_NAME = "manifest.json"
CST = timezone(timedelta(hours=8))


class StoreError(RuntimeError):
    """原件库冲突：已存在的页内容与新内容不同。"""


def lecture_dir(root: str | Path, course_id: str, sub_id: str) -> Path:
    return Path(root) / "raw" / str(course_id) / str(sub_id)


def page_name(n: int) -> str:
    return "%04d.jpg" % int(n)


def page_path(root: str | Path, course_id: str, sub_id: str, n: int) -> Path:
    return lecture_dir(root, course_id, sub_id) / page_name(n)


def manifest_path(root: str | Path, course_id: str, sub_id: str) -> Path:
    return lecture_dir(root, course_id, sub_id) / MANIFEST_NAME


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def new_manifest(
    course_id: str,
    sub_id: str,
    *,
    lecture: int = 0,
    title: str = "",
    course: str = "",
    teacher: str = "",
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "course_id": str(course_id),
        "sub_id": str(sub_id),
        "lecture": int(lecture),
        "title": title or "",
        "course": course or "",
        "teacher": teacher or "",
        "status": "failed",
        "error": "",
        "timeline_len": 0,
        "pages": [],
        "fetched_at": now_iso(),
    }


def page_entry(
    n: int,
    *,
    file: str = "",
    sha256: str = "",
    bytes: int = 0,
    width: int = 0,
    height: int = 0,
    time_sec: int = 0,
    status: str = "ok",
    error: str = "",
) -> dict[str, Any]:
    return {
        "n": int(n),
        "file": file,
        "sha256": sha256,
        "bytes": int(bytes),
        "width": int(width),
        "height": int(height),
        "time_sec": int(time_sec),
        "status": status,
        "error": error,
    }


def read_manifest(root: str | Path, course_id: str, sub_id: str) -> dict[str, Any] | None:
    """读 manifest；文件不存在或 JSON 损坏都返回 None（由调用方决定怎么处理）。"""
    path = manifest_path(root, course_id, sub_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_manifest(
    root: str | Path, course_id: str, sub_id: str, manifest: dict[str, Any]
) -> Path:
    """原子写 manifest（临时文件 + rename）。"""
    directory = lecture_dir(root, course_id, sub_id)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / MANIFEST_NAME
    tmp = directory / f".{MANIFEST_NAME}.tmp-{os.getpid()}-{threading.get_ident()}"
    payload = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, target)
    return target


def pages_intact(root: str | Path, course_id: str, sub_id: str, manifest: dict[str, Any]) -> bool:
    """manifest 里的每一页都是 ok，且文件都在、大小对得上。"""
    pages = manifest.get("pages") or []
    if not pages:
        return False
    for page in pages:
        if not isinstance(page, dict) or page.get("status") != "ok":
            return False
        name = page.get("file") or page_name(page.get("n", 0))
        path = lecture_dir(root, course_id, sub_id) / name
        if not path.is_file():
            return False
        if int(page.get("bytes") or -1) != path.stat().st_size:
            return False
    return True


class PageWriter:
    """把一页原件流式写入临时文件，退出 with 时再决定落盘还是丢弃。

    用法::

        with PageWriter(root, course_id, sub_id, n) as writer:
            for chunk in chunks:
                writer.write(chunk)
        # writer.action: "written" | "skipped"；writer.sha256 / writer.size

    - 目标文件不存在 → rename 落盘，action = "written"
    - 目标文件存在且 sha256 相同 → 丢弃临时文件，action = "skipped"
    - 目标文件存在但内容不同 → 丢弃临时文件并抛 StoreError（不覆盖）
    - with 块内抛异常 → 丢弃临时文件，原异常继续向上
    """

    def __init__(self, root: str | Path, course_id: str, sub_id: str, n: int) -> None:
        self.n = int(n)
        self.directory = lecture_dir(root, course_id, sub_id)
        self.final = self.directory / page_name(n)
        self._tmp = self.directory / f".{page_name(n)}.part-{os.getpid()}-{threading.get_ident()}"
        self._fh: Any = None
        self._digest = hashlib.sha256()
        self.size = 0
        self.sha256 = ""
        self.action = ""

    def __enter__(self) -> "PageWriter":
        self.directory.mkdir(parents=True, exist_ok=True)
        self._fh = open(self._tmp, "wb")
        return self

    def write(self, chunk: bytes) -> None:
        self._fh.write(chunk)
        self._digest.update(chunk)
        self.size += len(chunk)

    def _discard(self) -> None:
        try:
            self._tmp.unlink()
        except FileNotFoundError:
            pass

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        try:
            self._fh.close()
            if exc_type is not None:
                self._discard()
                return False
            self.sha256 = self._digest.hexdigest()
            if self.final.exists():
                existing = sha256_file(self.final)
                self._discard()
                if existing != self.sha256:
                    raise StoreError(
                        f"第 {self.n} 页已存在且内容不同（sha256 {existing[:12]}… ≠ "
                        f"{self.sha256[:12]}…），拒绝覆盖：{self.final}"
                    )
                self.action = "skipped"
            else:
                os.replace(self._tmp, self.final)
                self.action = "written"
        finally:
            if self._tmp.exists():
                self._discard()
        return False
