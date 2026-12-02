# -*- coding: utf-8 -*-
"""raw + decisions + overrides → 成品 PDF 与页码映射。

选择规则（穷尽）：
- decisions 里每页必须有条目（keep / drop / review），缺条目直接报错，不猜。
- overrides 里该讲的页号有覆盖值（keep / drop）时，覆盖优先。
- 其余页：keep 收；drop 丢；review 没有覆盖时按 --review-as 处理；不给 --review-as 就报错并列出这些页号，必须人工决定。
- 原件库 manifest 必须存在且 status == ok；decisions 文件缺失直接报错。
- 成品超过 100 MiB 报错并给出页数与大小，不重压、不删文件。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from courseware import store
from courseware.pdf import write_pdf

MAX_BYTES = 100 * 1024 * 1024
ACTIONS = ("keep", "drop", "review")
OVERRIDE_VALUES = ("keep", "drop")


class BuildError(RuntimeError):
    """无法合成成品 PDF。"""


def decisions_path(root: str | Path, course_id: str, sub_id: str) -> Path:
    return Path(root) / "decisions" / str(course_id) / f"{sub_id}.json"


def load_decisions(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise BuildError(f"缺少判定文件：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BuildError(f"判定文件读不了：{path}（{type(exc).__name__}）") from exc
    if not isinstance(data, dict) or not isinstance(data.get("pages"), dict):
        raise BuildError(f"判定文件格式不对（缺 pages）：{path}")
    return data


def load_overrides(path: str | Path | None) -> dict[str, Any]:
    if not path:
        return {}
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BuildError(f"覆盖文件读不了：{path}（{type(exc).__name__}）") from exc
    if not isinstance(data, dict):
        raise BuildError(f"覆盖文件格式不对：{path}")
    return data


def select_pages(
    pages: list[dict[str, Any]],
    decision_pages: dict[str, Any],
    overrides: dict[str, str],
    *,
    review_as: str | None = None,
) -> dict[str, list[int]]:
    """返回 {"keep": [...], "drop": [...], "review_rejected": [...], "review_kept": [...]}。"""
    if review_as not in (None, "keep", "drop"):
        raise BuildError(f"--review-as 只能是 keep 或 drop，收到 {review_as!r}")
    undecided: list[int] = []
    missing: list[int] = []
    for page in pages:
        n = int(page["n"])
        if str(n) not in decision_pages:
            missing.append(n)
    if missing:
        raise BuildError(f"判定文件缺少这些页的条目：{missing}")

    result: dict[str, list[int]] = {"keep": [], "drop": [], "review_rejected": [], "review_kept": []}
    for page in sorted(pages, key=lambda p: int(p["n"])):
        n = int(page["n"])
        decision = decision_pages[str(n)]
        action = decision.get("action") if isinstance(decision, dict) else None
        if action not in ACTIONS:
            raise BuildError(f"第 {n} 页判定动作非法：{action!r}")
        override = overrides.get(str(n))
        if override is not None:
            if override not in OVERRIDE_VALUES:
                raise BuildError(f"第 {n} 页覆盖值非法：{override!r}（只能是 keep / drop）")
            action = override
        if action == "keep":
            result["keep"].append(n)
        elif action == "drop":
            result["drop"].append(n)
        elif review_as is None:
            undecided.append(n)
        elif review_as == "keep":
            result["keep"].append(n)
            result["review_kept"].append(n)
        else:
            result["drop"].append(n)
            result["review_rejected"].append(n)
    if undecided:
        raise BuildError(f"这些页判定为 review 且没有人工覆盖，请写进 overrides 或给 --review-as：{undecided}")
    return result


def build_lecture(
    root: str | Path,
    course_id: str,
    sub_id: str,
    out_pdf: str | Path,
    *,
    decisions_file: str | Path | None = None,
    overrides_file: str | Path | None = None,
    review_as: str | None = None,
    dpi: float = 150.0,
    max_bytes: int = MAX_BYTES,
) -> dict[str, Any]:
    """合成一讲的成品 PDF，并写出页码映射 JSON，返回结果摘要。"""
    cid, sid = str(course_id), str(sub_id)
    manifest = store.read_manifest(root, cid, sid)
    if manifest is None:
        raise BuildError(f"缺少 manifest：{store.manifest_path(root, cid, sid)}")
    if manifest.get("status") != "ok":
        raise BuildError(
            f"原件库状态是 {manifest.get('status')!r}，不能合成：{store.manifest_path(root, cid, sid)}"
        )
    pages = [p for p in manifest.get("pages") or [] if isinstance(p, dict) and "n" in p]
    if not pages:
        raise BuildError("manifest 里没有页")
    bad = [int(p["n"]) for p in pages if p.get("status") != "ok"]
    if bad:
        raise BuildError(f"manifest 里这些页不是 ok：{bad}")

    decisions = load_decisions(decisions_file or decisions_path(root, cid, sid))
    overrides_all = load_overrides(
        overrides_file if overrides_file is not None else Path(root) / "overrides.json"
    )
    overrides = overrides_all.get(f"{cid}/{sid}") or {}
    if not isinstance(overrides, dict):
        raise BuildError(f"覆盖文件里 {cid}/{sid} 不是对象")

    selection = select_pages(pages, decisions["pages"], overrides, review_as=review_as)
    keep = selection["keep"]
    if not keep:
        raise BuildError("没有可保留的页")

    sources = [store.page_path(root, cid, sid, n) for n in keep]
    for n, path in zip(keep, sources):
        if not path.is_file():
            raise BuildError(f"第 {n} 页文件不存在：{path}")

    out_pdf = Path(out_pdf)
    result = write_pdf(sources, out_pdf, dpi=dpi)
    if result.bytes > max_bytes:
        raise BuildError(
            f"成品超过上限：{result.bytes} 字节（{result.bytes / 1048576:.1f} MiB）"
            f" > {max_bytes} 字节，共 {result.pages} 页；未做重压，文件保留在 {out_pdf}"
        )

    page_map = {str(n): index for index, n in enumerate(keep, 1)}
    summary: dict[str, Any] = {
        "schema": 1,
        "course_id": cid,
        "sub_id": sid,
        "output": out_pdf.name,
        "pages_in": len(pages),
        "pages_out": result.pages,
        "bytes": result.bytes,
        "dpi": dpi,
        "map": page_map,
        "dropped": selection["drop"],
        "review_rejected": selection["review_rejected"],
        "review_kept": selection["review_kept"],
        "converted": result.converted,
    }
    pagemap_path = out_pdf.with_name(out_pdf.name + ".pagemap.json")
    tmp = pagemap_path.with_name(f".{pagemap_path.name}.tmp-{os.getpid()}")
    tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, pagemap_path)
    summary["pagemap"] = str(pagemap_path)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="raw + decisions + overrides → 成品 PDF")
    parser.add_argument("--root", required=True)
    parser.add_argument("--course-id", required=True)
    parser.add_argument("--sub-id", required=True)
    parser.add_argument("--out", required=True, help="输出 PDF 路径（调用方给）")
    parser.add_argument("--decisions", default=None)
    parser.add_argument("--overrides", default=None)
    parser.add_argument("--review-as", choices=["keep", "drop"], default=None)
    parser.add_argument("--dpi", type=float, default=150.0)
    args = parser.parse_args(argv)

    try:
        summary = build_lecture(
            args.root,
            args.course_id,
            args.sub_id,
            args.out,
            decisions_file=args.decisions,
            overrides_file=args.overrides,
            review_as=args.review_as,
            dpi=args.dpi,
        )
    except BuildError as exc:
        print(f"合成失败：{exc}", file=sys.stderr)
        return 1
    print(
        "页数 %d → %d，%d 字节，映射 %s"
        % (summary["pages_in"], summary["pages_out"], summary["bytes"], summary["pagemap"])
    )
    if summary["review_rejected"]:
        print("review 未覆盖，默认拒绝：%s" % summary["review_rejected"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
