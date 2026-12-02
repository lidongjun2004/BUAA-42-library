"""读一讲原件 -> 相邻相似去重 + 检测信号 -> 写 decisions JSON + 复核拼图。

命令行（脚本方式运行，不依赖 courseware/__init__.py）::

    python courseware/decide.py --root <root> [--course C] [--sub S] [--workers 4]
                                [--grid-dir DIR] [--ocr] [--no-grids]

原件库：<root>/raw/<course_id>/<sub_id>/manifest.json + 0001.jpg ...
产出：  <root>/decisions/<course_id>/<sub_id>.json
        拼图：--grid-dir（默认 <root>/grids）/<course_id>/<sub_id>_<drop|review>_<n>.jpg
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import subprocess
import sys as _sys
from collections import Counter
from pathlib import Path
from typing import Any

TK_ROOT = Path(__file__).resolve().parent.parent
if str(TK_ROOT) not in sys.path:
    sys.path.insert(0, str(TK_ROOT))


def _load_sibling(path: Path, name: str):
    """按文件路径加载同目录模块，避免执行 courseware/__init__.py。"""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


detect = _load_sibling(Path(__file__).with_name("detect.py"), "bbuaa_courseware_detect")
ocr_runner = _load_sibling(Path(__file__).with_name("ocr") / "runner.py", "bbuaa_courseware_ocr")

from assemble.ppt_filter import filter_adjacent_images  # noqa: E402  TK 的副本

__all__ = ["load_lecture", "decide_lecture", "save_grid", "main"]


def load_lecture(raw_dir: str | Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """只读加载一讲原件：manifest.json + 按页号排序的页清单。"""
    raw_dir = Path(raw_dir)
    manifest = json.loads((raw_dir / "manifest.json").read_text(encoding="utf-8"))
    pages = sorted(manifest.get("pages", []), key=lambda page: int(page["n"]))
    return manifest, pages


def decide_lecture(
    raw_dir: str | Path,
    rules: dict[str, Any],
    ocr: Any,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[int, bytes]]:
    """返回 (manifest, decisions, {页号: 图片字节})。"""
    raw_dir = Path(raw_dir)
    manifest, pages = load_lecture(raw_dir)
    policy = rules["policy"]

    decisions: dict[str, dict[str, Any]] = {}
    blobs: dict[int, bytes] = {}
    frames: list[tuple[int, bytes]] = []
    for position, page in enumerate(pages):
        number = int(page["n"])
        try:
            data = (raw_dir / page["file"]).read_bytes()
        except OSError:
            decisions[str(number)] = {"action": "keep", "reasons": [policy["unreadable_reason"]]}
            continue
        blobs[number] = data
        frames.append((position, data))

    kept, removed_positions = filter_adjacent_images(frames)
    kept_positions = [position for position, _data in kept]
    similar_to: dict[int, Any] = {}
    for position in removed_positions:
        earlier = [item for item in kept_positions if item < position]
        similar_to[position] = int(pages[earlier[-1]]["n"]) if earlier else None

    for position, page in enumerate(pages):
        number = int(page["n"])
        if str(number) in decisions:
            continue
        text = ocr.get(page.get("sha256", ""), "")
        try:
            result = detect.detect_page(blobs[number], text, rules)
        except ValueError:
            decisions[str(number)] = {"action": "keep", "reasons": [policy["unreadable_reason"]]}
            continue
        reasons = list(result["reasons"])
        action = result["action"]
        if position in similar_to:
            reasons = [f"{policy['similar_reason']}:{similar_to[position]}"] + reasons
            action = "drop"
        decisions[str(number)] = {
            "action": action,
            "reasons": reasons[: policy["max_reasons"]],
        }
    return manifest, decisions, blobs


def save_grid(
    items: list[tuple[str, bytes]],
    out_path: str | Path,
    *,
    cols: int = 8,
    tile: tuple[int, int] = (240, 135),
    per_sheet: int = 56,
) -> list[Path]:
    """把 (标签, 图片字节) 拼成复核图；超过 per_sheet 张就分页。"""
    import io

    from PIL import Image, ImageDraw

    out_path = Path(out_path)
    written: list[Path] = []
    tile_w, tile_h = tile
    for start in range(0, len(items), per_sheet):
        chunk = items[start:start + per_sheet]
        rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * tile_w, rows * (tile_h + 18)), "white")
        draw = ImageDraw.Draw(sheet)
        for offset, (label, data) in enumerate(chunk):
            with Image.open(io.BytesIO(data)) as image:
                thumb = image.convert("RGB").resize((tile_w, tile_h))
            x = (offset % cols) * tile_w
            y = (offset // cols) * (tile_h + 18)
            sheet.paste(thumb, (x, y + 18))
            draw.text((x + 3, y + 3), label[:34], fill="red")
        target = out_path.with_name(f"{out_path.stem}_{start // per_sheet}{out_path.suffix}")
        target.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(target, quality=88)
        written.append(target)
    return written


_STATE: dict[str, Any] = {}


def _init_worker(root: str, grid_dir: str | None, rules_path: str | None, ocr_path: str) -> None:
    _STATE["root"] = Path(root)
    _STATE["grid_dir"] = Path(grid_dir) if grid_dir else None
    _STATE["rules"] = detect.load_rules(rules_path)
    _STATE["rules_sha256"] = detect.rules_sha256(rules_path)
    _STATE["ocr"] = ocr_runner.OcrCache(ocr_path).load()


def _process(raw_dir: str) -> dict[str, Any]:
    rules = _STATE["rules"]
    manifest, decisions, blobs = decide_lecture(raw_dir, rules, _STATE["ocr"])
    course_id = str(manifest.get("course_id", Path(raw_dir).parent.name))
    sub_id = str(manifest.get("sub_id", Path(raw_dir).name))

    out = _STATE["root"] / "decisions" / course_id / f"{sub_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {"schema": 1, "rules_sha256": _STATE["rules_sha256"], "pages": decisions},
            ensure_ascii=False, indent=1,
        ),
        encoding="utf-8",
    )

    actions = Counter(entry["action"] for entry in decisions.values())
    reasons = Counter(
        reason.split(":")[0]
        for entry in decisions.values()
        for reason in entry["reasons"]
    )
    sheets: list[str] = []
    grid_dir = _STATE["grid_dir"]
    if grid_dir is not None:
        for action in ("drop", "review"):
            items = [
                (f"p{number} {','.join(decisions[str(number)]['reasons'])[:24]}", blobs[int(number)])
                for number in sorted(int(key) for key in decisions)
                if decisions[str(number)]["action"] == action and int(number) in blobs
            ]
            if items:
                sheets += [
                    str(path)
                    for path in save_grid(
                        items, grid_dir / course_id / f"{sub_id}_{action}.jpg",
                    )
                ]
    return {
        "course_id": course_id,
        "sub_id": sub_id,
        "pages": len(decisions),
        "actions": dict(actions),
        "reasons": dict(reasons),
        "sheets": len(sheets),
    }


def _fill_missing_ocr(root: Path, lectures: list[Path], ocr_path: Path) -> int:
    """对缓存里没有 OCR 文本的页补跑 OCR（父进程串行按讲、分批、限并发）。"""
    cache = ocr_runner.OcrCache(ocr_path).load()
    added = 0
    for raw_dir in lectures:
        _manifest, pages = load_lecture(raw_dir)
        pending: list[tuple[str, bytes]] = []
        for page in pages:
            sha = page.get("sha256", "")
            if not sha or sha in cache:
                continue
            try:
                pending.append((sha, (raw_dir / page["file"]).read_bytes()))
            except OSError:
                continue
        if not pending:
            continue
        for sha, text in ocr_runner.ocr_batch(pending).items():
            cache.append(sha, text)
            added += 1
    return added


def _run_shard(
    lectures: list[Path], root: Path, grid_dir: Path | None, rules: str | None, ocr_path: Path,
) -> dict[str, Any]:
    """在当前进程里顺序处理一批讲，返回汇总。"""
    _init_worker(str(root), str(grid_dir) if grid_dir else None, rules, str(ocr_path))
    totals: Counter = Counter()
    reason_totals: Counter = Counter()
    for raw_dir in lectures:
        summary = _process(str(raw_dir))
        for action, count in summary["actions"].items():
            totals[action] += count
        for reason, count in summary["reasons"].items():
            reason_totals[reason] += count
    return {
        "lectures": len(lectures),
        "pages": sum(totals.values()),
        "actions": dict(totals),
        "reasons": dict(reason_totals),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="逐页判定：相似去重 + 隐私/杂页检测")
    parser.add_argument("--root", type=Path, required=True, help="原件库根目录")
    parser.add_argument("--course", help="只处理这个 course_id")
    parser.add_argument("--sub", help="只处理这个 sub_id")
    parser.add_argument("--workers", type=int, default=4, help="并行进程数，默认 4")
    parser.add_argument("--grid-dir", type=Path, help="复核拼图目录，默认 <root>/grids")
    parser.add_argument("--ocr-cache", type=Path, help="OCR 缓存，默认 <root>/ocr_cache.jsonl")
    parser.add_argument("--rules", help="rules.json 路径，默认 courseware/rules.json")
    parser.add_argument("--ocr", action="store_true", help="为缓存缺失的页补跑 OCR")
    parser.add_argument("--no-grids", action="store_true", help="不生成拼图")
    parser.add_argument("--shard", help="内部使用：i/n，只处理第 i 片")
    args = parser.parse_args(argv)

    root = args.root
    raw_root = root / "raw"
    lectures = sorted(path.parent for path in raw_root.glob("*/*/manifest.json"))
    if args.course:
        lectures = [path for path in lectures if path.parent.name == args.course]
    if args.sub:
        lectures = [path for path in lectures if path.name == args.sub]
    if not lectures:
        parser.error(f"没有找到可处理的讲：{raw_root}")

    ocr_path = args.ocr_cache or root / "ocr_cache.jsonl"
    grid_dir = None if args.no_grids else (args.grid_dir or root / "grids")

    if args.shard:
        index, count = (int(part) for part in args.shard.split("/"))
        summary = _run_shard(lectures[index::count], root, grid_dir, args.rules, ocr_path)
        print("SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
        return 0

    if args.ocr:
        added = _fill_missing_ocr(root, lectures, ocr_path)
        print(f"OCR 补跑 {added} 页", flush=True)

    # 并行用「分片子进程」而不是进程池：子进程各自重新 import，避开 fork 继承已初始化
    # OpenCV 造成的死锁，也避开按文件路径加载的模块无法被 pickle 的问题。
    workers = max(1, args.workers)
    base = [_sys.executable, str(Path(__file__).resolve()), "--root", str(root)]
    for flag, value in (
        ("--course", args.course), ("--sub", args.sub), ("--rules", args.rules),
        ("--grid-dir", str(grid_dir) if grid_dir else None),
        ("--ocr-cache", str(args.ocr_cache) if args.ocr_cache else None),
    ):
        if value:
            base += [flag, value]
    if args.no_grids:
        base.append("--no-grids")

    processes = [
        subprocess.Popen(
            base + ["--shard", f"{index}/{workers}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for index in range(workers)
    ]
    totals: Counter = Counter()
    reason_totals: Counter = Counter()
    failed = False
    for index, process in enumerate(processes):
        out, err = process.communicate()
        summary = None
        for line in out.splitlines():
            if line.startswith("SUMMARY "):
                summary = json.loads(line[len("SUMMARY "):])
        if process.returncode != 0 or summary is None:
            failed = True
            print(f"分片 {index}/{workers} 失败（退出码 {process.returncode}）", flush=True)
            print(err[-2000:], flush=True)
            continue
        for action, count in summary["actions"].items():
            totals[action] += count
        for reason, count in summary["reasons"].items():
            reason_totals[reason] += count

    print(json.dumps(
        {
            "lectures": len(lectures),
            "pages": sum(totals.values()),
            "actions": dict(totals),
            "reasons": dict(reason_totals),
        },
        ensure_ascii=False,
    ))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
