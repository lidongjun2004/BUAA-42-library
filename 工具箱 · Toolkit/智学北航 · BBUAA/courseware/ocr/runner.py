"""macOS Vision OCR 包装：按需用 swiftc 编译 ocrtool.swift，分批调用，限制并发与内存。

编译产物放仓库外的缓存目录（默认 ~/.cache/bbuaa-ocr/），不进仓库。
用法（不依赖 courseware/__init__.py）::

    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("cw_ocr", pathlib.Path("courseware/ocr/runner.py"))
    ocr = importlib.util.module_from_spec(spec); spec.loader.exec_module(ocr)
    texts = ocr.ocr_batch([(sha256, jpeg_bytes), ...])
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SOURCE = Path(__file__).with_name("ocrtool.swift")
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "bbuaa-ocr"

# 一次子进程最多处理多少页：Vision 单进程内存随页数增长，分批避免峰值过高。
MAX_BATCH_PAGES = 40
# 同时最多几个 OCR 子进程：每个约数百 MB，默认 2 个。
MAX_WORKERS = 2
SUBPROCESS_TIMEOUT = 1800

__all__ = ["SOURCE", "DEFAULT_CACHE_DIR", "MAX_BATCH_PAGES", "MAX_WORKERS", "ensure_binary", "ocr_batch", "OcrCache"]


def ensure_binary(cache_dir: str | Path | None = None, source: str | Path | None = None) -> Path:
    """编译 ocrtool.swift（按源码 sha256 命名，已存在则复用）。"""
    cache = Path(cache_dir or DEFAULT_CACHE_DIR)
    cache.mkdir(parents=True, exist_ok=True)
    source_path = Path(source or SOURCE)
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()[:16]
    binary = cache / f"ocrtool-{digest}"
    if binary.exists():
        return binary
    temporary = cache / f"{binary.name}.{os.getpid()}.tmp"
    try:
        subprocess.run(
            ["swiftc", "-O", str(source_path), "-o", str(temporary)],
            check=True, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT,
        )
        os.replace(temporary, binary)
    finally:
        if temporary.exists():
            temporary.unlink()
    return binary


def _run_batch(binary: Path, items: list[tuple[str, bytes]], work_root: Path) -> dict[str, str]:
    """把一批图片写临时文件，喂给 ocrtool，返回 {key: text}。"""
    work = Path(tempfile.mkdtemp(dir=work_root))
    try:
        lines = []
        for index, (key, data) in enumerate(items):
            path = work / f"p{index:05d}.jpg"
            path.write_bytes(data)
            lines.append(f"{key}\t{path}")
        result = subprocess.run(
            [str(binary)], input="\n".join(lines),
            capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT,
        )
        texts: dict[str, str] = {}
        for line in result.stdout.splitlines():
            if "\t" not in line:
                continue
            key, text = line.split("\t", 1)
            texts[key] = text.replace("\u0001", " ")
        return texts
    finally:
        shutil.rmtree(work, ignore_errors=True)


def ocr_batch(
    items: list[tuple[str, bytes]],
    *,
    cache_dir: str | Path | None = None,
    batch_pages: int = MAX_BATCH_PAGES,
    max_workers: int = MAX_WORKERS,
) -> dict[str, str]:
    """对 (key, jpeg_bytes) 列表做 OCR，返回 {key: text}。分批 + 限并发。"""
    if not items:
        return {}
    cache = Path(cache_dir or DEFAULT_CACHE_DIR)
    work_root = cache / "tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    binary = ensure_binary(cache)
    batches = [items[start:start + batch_pages] for start in range(0, len(items), batch_pages)]
    texts: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        for part in pool.map(lambda batch: _run_batch(binary, batch, work_root), batches):
            texts.update(part)
    return texts


class OcrCache:
    """按页 sha256 缓存 OCR 文本，落在 <root>/ocr_cache.jsonl（不进仓库）。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._data: dict[str, str] = {}

    def load(self) -> "OcrCache":
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                self._data[record["sha256"]] = record.get("text", "")
        return self

    def __contains__(self, sha256: str) -> bool:
        return sha256 in self._data

    def get(self, sha256: str, default: str = "") -> str:
        return self._data.get(sha256, default)

    def put(self, sha256: str, text: str) -> None:
        self._data[sha256] = text

    def append(self, sha256: str, text: str) -> None:
        """追加一条并落盘。"""
        self.put(sha256, text)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"sha256": sha256, "text": text}, ensure_ascii=False) + "\n")

    def __len__(self) -> int:
        return len(self._data)
