# -*- coding: utf-8 -*-
"""以「讲」为任务粒度的抓取：讲级并发 + 单讲内图片线程 + 逐图退避重试 + 断点续抓。

续抓规则：
- 已有 manifest 且 status == ok、每页文件都在且大小对得上 → 整讲跳过，不发任何请求。
- 已有 manifest 且 status == empty → 整讲跳过（结论已确定；--force 才重抓）。
- status == failed（或 ok 但缺页）→ 重新取时间轴，已下好的页不重下；已存在的页由 store 做
  sha256 比对，相同跳过、不同报错不覆盖。
- 任何异常（网络不可达、超时、code != 0、部分页失败）都只把这一讲标成 failed，继续跑下一讲。

内存：图片全程流式写盘，任何时刻内存里最多一页。
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

import requests

from courseware import store
from courseware.client import (
    TimelineResult,
    brief_error,
    build_client,
    fetch_timeline,
    image_headers,
    list_sessions,
)
from courseware.pdf import read_jpeg_info

DEFAULT_LECTURE_WORKERS = 4
DEFAULT_IMAGE_WORKERS = 8
DEFAULT_RETRIES = 3
DEFAULT_TIMEOUT = 20.0

# download_fn(url, headers, timeout, sink) -> None；sink 接收字节块，异常表示失败
DownloadFn = Callable[[str, dict[str, str], float, Callable[[bytes], None]], None]
TimelineFn = Callable[[str, str], TimelineResult]


@dataclass(frozen=True)
class LectureTask:
    course_id: str
    sub_id: str
    lecture: int = 0
    title: str = ""
    course: str = ""
    teacher: str = ""


def check_image_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".buaa.edu.cn"):
        raise ValueError("图片地址不在 *.buaa.edu.cn")


def http_download(
    url: str, headers: dict[str, str], timeout: float, sink: Callable[[bytes], None]
) -> None:
    with requests.get(url, headers=headers, timeout=timeout, stream=True) as resp:
        resp.raise_for_status()
        for chunk in resp.iter_content(1 << 16):
            if chunk:
                sink(chunk)


def _image_size(path: Path, data_size: int) -> tuple[int, int]:
    """读一页的宽高：JPEG 只看头；其他格式让 Pillow 只读头，不解码像素。"""
    head = path.read_bytes() if data_size <= 64 << 20 else b""
    try:
        width, height, _ = read_jpeg_info(head)
        return width, height
    except ValueError:
        pass
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.size[0]), int(image.size[1])
    except Exception:
        return 0, 0


def _fetch_page(
    root: str | Path,
    task: LectureTask,
    n: int,
    item: dict[str, Any],
    *,
    download_fn: DownloadFn,
    headers: dict[str, str],
    old_entry: dict[str, Any] | None,
    retries: int,
    timeout: float,
    backoff: float,
    sleep: Callable[[float], None],
) -> tuple[dict[str, Any], str]:
    """下第 n 页，返回 (manifest 页记录, 动作)。动作 ∈ written / reused / failed。"""
    cid, sid = task.course_id, task.sub_id
    path = store.page_path(root, cid, sid, n)
    if (
        old_entry
        and old_entry.get("status") == "ok"
        and path.is_file()
        and path.stat().st_size == int(old_entry.get("bytes") or -1)
    ):
        entry = dict(old_entry)
        entry["n"] = n
        return entry, "reused"

    url = str(item.get("img_url") or "")
    time_sec = int(item.get("time_sec") or 0)
    error = ""
    total = max(1, retries)
    for attempt in range(total):
        try:
            check_image_url(url)
            with store.PageWriter(root, cid, sid, n) as writer:
                download_fn(url, headers, timeout, writer.write)
                if writer.size <= 0:
                    raise ValueError("空响应")
            width, height = _image_size(path, writer.size)
            entry = store.page_entry(
                n,
                file=store.page_name(n),
                sha256=writer.sha256,
                bytes=writer.size,
                width=width,
                height=height,
                time_sec=time_sec,
                status="ok",
            )
            return entry, writer.action
        except store.StoreError as exc:  # 已存在且内容不同：确定性错误，不重试
            error = brief_error(exc)
            break
        except Exception as exc:
            error = brief_error(exc)
            if attempt + 1 < total:
                sleep(backoff * (2**attempt))
    return (
        store.page_entry(n, time_sec=time_sec, status="failed", error=error),
        "failed",
    )


def fetch_lecture(
    task: LectureTask,
    root: str | Path,
    *,
    timeline_fn: TimelineFn,
    download_fn: DownloadFn,
    headers: dict[str, str] | None = None,
    image_workers: int = DEFAULT_IMAGE_WORKERS,
    retries: int = DEFAULT_RETRIES,
    timeout: float = DEFAULT_TIMEOUT,
    backoff: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    force: bool = False,
) -> dict[str, Any]:
    """抓一讲并写 manifest；任何失败都只体现在返回值和 manifest 里，不向上抛。"""
    headers = headers or {}
    cid, sid = task.course_id, task.sub_id
    old = store.read_manifest(root, cid, sid)
    old_pages = {
        int(p["n"]): p
        for p in (old or {}).get("pages") or []
        if isinstance(p, dict) and str(p.get("n", "")).isdigit()
    }
    report: dict[str, Any] = {
        "course_id": cid,
        "sub_id": sid,
        "lecture": task.lecture,
        "status": "failed",
        "pages": 0,
        "written": 0,
        "reused": 0,
        "failed_pages": [],
        "skipped_lecture": False,
        "error": "",
    }

    if not force and old:
        if old.get("status") == "ok" and store.pages_intact(root, cid, sid, old):
            report.update(
                status="ok",
                pages=len(old_pages),
                reused=len(old_pages),
                skipped_lecture=True,
            )
            return report
        if old.get("status") == "empty":
            report.update(status="empty", skipped_lecture=True)
            return report

    manifest = store.new_manifest(
        cid,
        sid,
        lecture=task.lecture,
        title=task.title,
        course=task.course,
        teacher=task.teacher,
    )
    try:
        timeline = timeline_fn(cid, sid)
    except Exception as exc:
        timeline = TimelineResult("failed", [], brief_error(exc))

    if timeline.status != "ok":
        manifest["status"] = timeline.status
        manifest["error"] = timeline.error
        if timeline.status == "failed":
            # 保留已有页记录，文件不动
            manifest["pages"] = [old_pages[n] for n in sorted(old_pages)]
            manifest["timeline_len"] = int((old or {}).get("timeline_len") or 0)
        store.write_manifest(root, cid, sid, manifest)
        report.update(status=timeline.status, error=timeline.error, pages=len(manifest["pages"]))
        return report

    items = timeline.items
    manifest["timeline_len"] = len(items)
    reuse = (not force) and bool(old) and int(old.get("timeline_len") or 0) == len(items)
    entries: dict[int, dict[str, Any]] = {}
    actions: dict[int, str] = {}
    try:
        with ThreadPoolExecutor(max_workers=max(1, image_workers)) as pool:
            futures = {
                pool.submit(
                    _fetch_page,
                    root,
                    task,
                    n,
                    item,
                    download_fn=download_fn,
                    headers=headers,
                    old_entry=old_pages.get(n) if reuse else None,
                    retries=retries,
                    timeout=timeout,
                    backoff=backoff,
                    sleep=sleep,
                ): n
                for n, item in enumerate(items, 1)
            }
            for future in as_completed(futures):
                n = futures[future]
                entry, action = future.result()
                entries[n] = entry
                actions[n] = action
    except Exception as exc:
        manifest["status"] = "failed"
        manifest["error"] = brief_error(exc)
        manifest["pages"] = [entries[n] for n in sorted(entries)]
        store.write_manifest(root, cid, sid, manifest)
        report.update(status="failed", error=manifest["error"], pages=len(entries))
        return report

    manifest["pages"] = [entries[n] for n in sorted(entries)]
    failed = [n for n in sorted(entries) if entries[n]["status"] != "ok"]
    if failed:
        manifest["status"] = "failed"
        manifest["error"] = f"第 {failed[0]} 页: {entries[failed[0]]['error']}"
    else:
        manifest["status"] = "ok"
    store.write_manifest(root, cid, sid, manifest)

    report.update(
        status=manifest["status"],
        error=manifest["error"],
        pages=len(entries),
        written=sum(1 for a in actions.values() if a == "written"),
        reused=sum(1 for a in actions.values() if a == "reused"),
        failed_pages=failed,
    )
    return report


def fetch_all(
    tasks: Iterable[LectureTask],
    root: str | Path,
    *,
    make_fns: Callable[[], tuple[TimelineFn, DownloadFn, dict[str, str]]],
    lecture_workers: int = DEFAULT_LECTURE_WORKERS,
    image_workers: int = DEFAULT_IMAGE_WORKERS,
    retries: int = DEFAULT_RETRIES,
    timeout: float = DEFAULT_TIMEOUT,
    backoff: float = 1.0,
    force: bool = False,
    log: Callable[[str], None] = print,
) -> list[dict[str, Any]]:
    """讲级全局调度：所有讲进同一个线程池，单讲内部再开图片线程。

    make_fns() 每个讲线程调用一次，返回该线程自己的 (timeline_fn, download_fn, headers)，
    避免多个线程共用一个 requests.Session。
    """
    local = threading.local()

    def run(task: LectureTask) -> dict[str, Any]:
        bundle = getattr(local, "bundle", None)
        if bundle is None:
            bundle = local.bundle = make_fns()
        timeline_fn, download_fn, headers = bundle
        return fetch_lecture(
            task,
            root,
            timeline_fn=timeline_fn,
            download_fn=download_fn,
            headers=headers,
            image_workers=image_workers,
            retries=retries,
            timeout=timeout,
            backoff=backoff,
            force=force,
        )

    reports: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, lecture_workers)) as pool:
        futures = {pool.submit(run, task): task for task in tasks}
        for future in as_completed(futures):
            task = futures[future]
            try:
                report = future.result()
            except Exception as exc:  # 兜底：绝不让整批崩
                report = {
                    "course_id": task.course_id,
                    "sub_id": task.sub_id,
                    "lecture": task.lecture,
                    "status": "failed",
                    "pages": 0,
                    "written": 0,
                    "reused": 0,
                    "failed_pages": [],
                    "skipped_lecture": False,
                    "error": brief_error(exc),
                }
            reports.append(report)
            log(
                "course=%s sub=%s 第%s讲 status=%s pages=%s written=%s reused=%s%s"
                % (
                    report["course_id"],
                    report["sub_id"],
                    report["lecture"],
                    report["status"],
                    report["pages"],
                    report["written"],
                    report["reused"],
                    " 跳过" if report["skipped_lecture"] else "",
                )
            )
    reports.sort(key=lambda r: (str(r["course_id"]), int(r["lecture"] or 0)))
    return reports


def parse_lectures(text: str) -> set[int]:
    """解析 "1,3-5" 形式的讲号。"""
    picked: set[int] = set()
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, _, end = part.partition("-")
            picked.update(range(int(start), int(end) + 1))
        else:
            picked.add(int(part))
    return picked


def build_tasks(client: Any, course_ids: Iterable[str], lectures: set[int] | None = None) -> list[LectureTask]:
    tasks: list[LectureTask] = []
    for course_id in course_ids:
        sessions = list_sessions(client, str(course_id))
        for index, session in enumerate(sessions, 1):
            if lectures and index not in lectures:
                continue
            tasks.append(
                LectureTask(
                    course_id=str(course_id),
                    sub_id=str(session.get("sub_id")),
                    lecture=index,
                    title=str(session.get("sub_title") or ""),
                    course=str(session.get("title") or ""),
                    teacher=str(session.get("lecturer_name") or ""),
                )
            )
    return tasks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="抓取智学北航课堂回放课件原件")
    parser.add_argument("--cookies", required=True, help="cookie 文件路径（只作为路径使用）")
    parser.add_argument("--root", required=True, help="原件库根目录")
    parser.add_argument(
        "--course-id", action="append", required=True, help="课程 id，可重复"
    )
    parser.add_argument("--lectures", default="", help='讲号，如 "1,3-5"；默认全部')
    parser.add_argument("--lecture-workers", type=int, default=DEFAULT_LECTURE_WORKERS)
    parser.add_argument("--image-workers", type=int, default=DEFAULT_IMAGE_WORKERS)
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--force", action="store_true", help="忽略已有 manifest，全部重抓")
    args = parser.parse_args(argv)

    try:
        listing_client = build_client(args.cookies)
        tasks = build_tasks(listing_client, args.course_id, parse_lectures(args.lectures))
    except Exception as exc:
        print("列出讲次失败：%s" % brief_error(exc), file=sys.stderr)
        return 1
    if not tasks:
        print("没有选中任何讲", file=sys.stderr)
        return 1

    def make_fns() -> tuple[TimelineFn, DownloadFn, dict[str, str]]:
        client = build_client(args.cookies)
        return (
            lambda cid, sid: fetch_timeline(client, cid, sid, attempts=2),
            http_download,
            image_headers(client),
        )

    reports = fetch_all(
        tasks,
        args.root,
        make_fns=make_fns,
        lecture_workers=args.lecture_workers,
        image_workers=args.image_workers,
        retries=args.retries,
        timeout=args.timeout,
        force=args.force,
    )
    counts: dict[str, int] = {}
    for report in reports:
        counts[report["status"]] = counts.get(report["status"], 0) + 1
    print(
        "讲数 %d：%s"
        % (len(reports), "，".join(f"{k}={v}" for k, v in sorted(counts.items())))
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
