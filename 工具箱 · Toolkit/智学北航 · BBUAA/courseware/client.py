# -*- coding: utf-8 -*-
"""classroom 接口封装：显式 cookie 路径建客户端；时间轴抓取区分 ok / empty / failed。

约定：
- 任何函数都不打印、不落盘 cookie / token；错误信息只保留异常类型和去掉查询串的简短说明。
- 时间轴判定规则（穷尽）：
  * 任一 guid 返回了条目            → ok
  * 没有条目，但有任一 guid 请求异常（超时 / 连接失败 / HTTP 错误 / code != 0）→ failed
  * 所有 guid 都正常返回（code == 0）且都没有条目 → empty
  也就是说：只要出现过错误信号就绝不判 empty，empty 一定意味着「接口正常、这讲确实没有课件」。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, NamedTuple

from assemble.courses import (
    CLASSROOM_BASE,
    LIVE_COURSE_DETAIL_URL,
    PPT_TIMELINE_URL,
    ClassroomClient,
    _extract_jwt,
    _to_int,
)

TRANSCRIPT_URL = f"{CLASSROOM_BASE}/courseapi/v3/web-socket/search-trans-result"
_GUID_RE = re.compile(r"[a-f0-9]{32}")


class TimelineResult(NamedTuple):
    """时间轴抓取结果，可当三元组解包：status / items / error。"""

    status: str  # "ok" | "empty" | "failed"
    items: list[dict[str, Any]]
    error: str


class ApiCodeError(RuntimeError):
    """接口返回 code != 0。"""


def brief_error(exc: BaseException) -> str:
    """异常类型 + 简短信息；截掉查询串，避免把 token / cookie 带进日志。"""
    text = " ".join(str(exc).split("?")[0].split())[:160]
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def build_client(cookie_path: str | Path) -> ClassroomClient:
    """用显式 cookie 文件路径建客户端；不走代理。cookie 内容只进 session，不进日志。"""
    client = ClassroomClient.from_cookies(str(cookie_path))
    client.proxies = None
    return client


def json_headers(client: ClassroomClient) -> dict[str, str]:
    headers = dict(client._json_headers())
    jwt = _extract_jwt(client.session)
    if jwt:
        headers["Authorization"] = f"Bearer {jwt}"
    return headers


def image_headers(client: ClassroomClient) -> dict[str, str]:
    """课件图片请求头（含 Cookie，仅用于发请求）。"""
    cookie = "; ".join(f"{c.name}={c.value}" for c in client.session.cookies)
    return {
        "Referer": f"{CLASSROOM_BASE}/",
        "Origin": CLASSROOM_BASE,
        "User-Agent": client.session.headers.get("User-Agent", "Mozilla/5.0"),
        "Cookie": cookie,
    }


def _get_json(
    client: ClassroomClient,
    url: str,
    params: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: float,
    attempts: int = 1,
) -> dict[str, Any]:
    last: Exception | None = None
    total = max(1, attempts)
    for attempt in range(total):
        try:
            resp = client.session.get(
                url, params=params, headers=headers, proxies=client.proxies, timeout=timeout
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # 超时 / 连接 / HTTP / JSON 解析
            last = exc
            if attempt + 1 < total:
                time.sleep(1.0 * (attempt + 1))
    assert last is not None
    raise last


def list_sessions(client: ClassroomClient, course_id: str) -> list[dict[str, Any]]:
    """按上课时间排序列出一门课的全部讲。

    上游 list_course_sessions 在 code != 0 时会静默返回空列表（认证失败也这样），
    这里在结果为空时补一次探测，把 code != 0 变成明确的 ApiCodeError。
    """
    sessions = client.list_course_sessions(str(course_id))
    if not sessions:
        data = _get_json(
            client,
            LIVE_COURSE_DETAIL_URL,
            {
                "all": "1",
                "show_all": "1",
                "show_delete": "2",
                "with_sub_data": "1",
                "with_room_data": "1",
                "course_id": str(course_id),
                "page": 1,
                "per_page": 100,
            },
            headers=json_headers(client),
            timeout=25.0,
        )
        if data.get("code") != 0:
            raise ApiCodeError(
                f"course-live code={data.get('code')} {str(data.get('msg') or '')[:60]}".strip()
            )
    sessions.sort(
        key=lambda s: (_to_int(s.get("course_begin_ts")), str(s.get("sub_id") or ""))
    )
    return sessions


def get_session_guids(
    client: ClassroomClient,
    course_id: str,
    sub_id: str,
    *,
    timeout: float = 25.0,
    attempts: int = 1,
) -> list[str]:
    """取一讲里所有候选的课件资源 guid；请求失败或 code != 0 直接抛异常。"""
    data = _get_json(
        client,
        LIVE_COURSE_DETAIL_URL,
        {
            "all": "1",
            "show_all": "1",
            "show_delete": "2",
            "course_id": str(course_id),
            "sub_id": str(sub_id),
            "with_sub_data": "1",
            "with_room_data": "1",
        },
        headers=json_headers(client),
        timeout=timeout,
        attempts=attempts,
    )
    if data.get("code") != 0:
        raise ApiCodeError(f"course-live code={data.get('code')}")

    guids: list[str] = []

    def add(value: Any) -> None:
        if value and isinstance(value, str) and value not in guids:
            guids.append(value)

    for slot in data.get("list") or []:
        items = (
            slot.get("list")
            if isinstance(slot, dict) and isinstance(slot.get("list"), list)
            else [slot]
        )
        for item in items or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("sub_id") or "") != str(sub_id):
                continue
            add(item.get("sub_resource_guid"))
            for video in item.get("video_list") or []:
                if isinstance(video, dict):
                    add(video.get("resource_guid"))
            sub_content = item.get("sub_content")
            if isinstance(sub_content, str) and sub_content.strip():
                for match in _GUID_RE.findall(sub_content):
                    add(match)
            elif isinstance(sub_content, dict):
                for match in _GUID_RE.findall(json.dumps(sub_content)):
                    add(match)
    add("")
    return guids


def _timeline_pages(
    client: ClassroomClient,
    course_id: str,
    sub_id: str,
    resource_guid: str,
    *,
    headers: dict[str, str],
    timeout: float,
    attempts: int = 1,
) -> list[dict[str, Any]]:
    """翻页取一个 guid 的时间轴；code != 0 抛 ApiCodeError（不当作空列表）。"""
    items: list[dict[str, Any]] = []
    seen_signatures: set[str] = set()
    for page in range(1, 10):
        data = _get_json(
            client,
            PPT_TIMELINE_URL,
            {
                "course_id": str(course_id),
                "sub_id": str(sub_id),
                "page": str(page),
                "per_page": "100",
                "resource_guid": resource_guid,
            },
            headers=headers,
            timeout=timeout,
            attempts=attempts,
        )
        if data.get("code") != 0:
            raise ApiCodeError(f"search-ppt code={data.get('code')}")
        batch = data.get("list") or []
        if not batch:
            break
        signature = json.dumps(batch, sort_keys=True, ensure_ascii=True)
        if signature in seen_signatures:
            break
        seen_signatures.add(signature)
        for item in batch:
            try:
                content = json.loads(item.get("content") or "{}")
            except (TypeError, ValueError):
                continue
            img_url = content.get("pptimgurl") or ""
            if img_url:
                items.append(
                    {"time_sec": _to_int(item.get("created_sec", 0)), "img_url": img_url}
                )
        if len(batch) < 100:
            break
        total = int(data.get("total") or 0)
        if total and len(items) >= total:
            break
    items.sort(key=lambda x: x["time_sec"])
    return items


def fetch_timeline(
    client: ClassroomClient,
    course_id: str,
    sub_id: str,
    *,
    timeout: float = 25.0,
    attempts: int = 1,
) -> TimelineResult:
    """取一讲的课件时间轴。返回 (status, items, error)，status ∈ ok / empty / failed。"""
    try:
        guids = get_session_guids(
            client, course_id, sub_id, timeout=timeout, attempts=attempts
        )
    except Exception as exc:
        return TimelineResult("failed", [], brief_error(exc))

    headers = json_headers(client)
    first_error = ""
    for guid in guids:
        try:
            items = _timeline_pages(
                client,
                course_id,
                sub_id,
                guid,
                headers=headers,
                timeout=timeout,
                attempts=attempts,
            )
        except Exception as exc:
            if not first_error:
                first_error = brief_error(exc)
            continue
        if items:
            return TimelineResult("ok", items, "")
    if first_error:
        return TimelineResult("failed", [], first_error)
    return TimelineResult("empty", [], "")


def fetch_transcript(
    client: ClassroomClient, sub_id: str, *, timeout: float = 25.0
) -> list[dict[str, Any]]:
    """取一讲的字幕，返回 [{"sec": int, "text": str}, ...]；失败或 code != 0 抛异常。"""
    data = _get_json(
        client,
        TRANSCRIPT_URL,
        {"sub_id": str(sub_id), "format": "json"},
        headers=json_headers(client),
        timeout=timeout,
    )
    if data.get("code") != 0:
        raise ApiCodeError(f"search-trans-result code={data.get('code')}")
    rows = data.get("list") or []
    if not rows:
        return []
    out: list[dict[str, Any]] = []
    for seg in rows[0].get("all_content") or []:
        text = (seg.get("Text") or seg.get("text") or seg.get("zhtext") or "").strip()
        if not text:
            continue
        out.append({"sec": _to_int(seg.get("BeginSec") or seg.get("playMs") or 0), "text": text})
    return out
