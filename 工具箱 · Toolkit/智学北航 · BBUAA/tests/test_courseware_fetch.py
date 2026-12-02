# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

TK = Path(__file__).resolve().parent.parent
if str(TK) not in sys.path:
    sys.path.insert(0, str(TK))

import io
import json
import tempfile
import unittest
from pathlib import Path

import requests
from PIL import Image

from assemble.courses import LIVE_COURSE_DETAIL_URL, PPT_TIMELINE_URL
from courseware import fetch, store
from courseware.client import ApiCodeError, TimelineResult, fetch_timeline, list_sessions


def jpeg_bytes(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 36), color).save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, payload=None, status: int = 200) -> None:
        self.payload = payload
        self.status = status

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status} Client Error")

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict]] = []
        self.cookies = requests.cookies.RequestsCookieJar()
        self.headers = {"User-Agent": "test"}

    def get(self, url, params=None, headers=None, proxies=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        route = self.routes[url]
        if callable(route):
            return route(params or {})
        return route


class FakeClient:
    def __init__(self, routes: dict) -> None:
        self.session = FakeSession(routes)
        self.proxies = None

    def _json_headers(self) -> dict:
        return {}


def detail(code: int = 0, guids=("g1",)) -> FakeResponse:
    items = [{"sub_id": "123", "sub_resource_guid": g} for g in guids]
    return FakeResponse({"code": code, "list": items})


def timeline(code: int = 0, urls=()) -> FakeResponse:
    return FakeResponse(
        {
            "code": code,
            "list": [
                {"created_sec": i, "content": json.dumps({"pptimgurl": u})}
                for i, u in enumerate(urls, 1)
            ],
        }
    )


class FetchTimelineTests(unittest.TestCase):
    URL1 = "https://img.buaa.edu.cn/1.jpg"

    def test_ok(self) -> None:
        client = FakeClient(
            {
                LIVE_COURSE_DETAIL_URL: detail(guids=("g1", "g2")),
                PPT_TIMELINE_URL: lambda params: timeline(urls=[self.URL1])
                if params["resource_guid"] == "g2"
                else timeline(),
            }
        )
        status, items, error = fetch_timeline(client, "138926", "123")
        self.assertEqual(status, "ok")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["img_url"], self.URL1)
        self.assertEqual(error, "")

    def test_empty_when_every_guid_returns_empty_list(self) -> None:
        client = FakeClient(
            {LIVE_COURSE_DETAIL_URL: detail(), PPT_TIMELINE_URL: timeline()}
        )
        self.assertEqual(fetch_timeline(client, "1", "123"), ("empty", [], ""))

    def test_timeout_is_failed(self) -> None:
        def boom(params):
            raise requests.Timeout("timed out")

        client = FakeClient({LIVE_COURSE_DETAIL_URL: detail(), PPT_TIMELINE_URL: boom})
        status, items, error = fetch_timeline(client, "1", "123")
        self.assertEqual(status, "failed")
        self.assertEqual(items, [])
        self.assertIn("Timeout", error)

    def test_non_zero_code_is_failed(self) -> None:
        client = FakeClient(
            {LIVE_COURSE_DETAIL_URL: detail(), PPT_TIMELINE_URL: timeline(code=1001)}
        )
        status, _, error = fetch_timeline(client, "1", "123")
        self.assertEqual(status, "failed")
        self.assertIn("1001", error)

    def test_detail_non_zero_code_is_failed(self) -> None:
        client = FakeClient({LIVE_COURSE_DETAIL_URL: detail(code=500)})
        status, _, error = fetch_timeline(client, "1", "123")
        self.assertEqual(status, "failed")
        self.assertIn("500", error)

    def test_http_error_is_failed(self) -> None:
        client = FakeClient(
            {
                LIVE_COURSE_DETAIL_URL: detail(),
                PPT_TIMELINE_URL: FakeResponse(None, status=403),
            }
        )
        self.assertEqual(fetch_timeline(client, "1", "123").status, "failed")

    def test_mixed_error_and_empty_is_failed(self) -> None:
        def route(params):
            if params["resource_guid"] == "g1":
                raise requests.ConnectionError("unreachable")
            return timeline()

        client = FakeClient({LIVE_COURSE_DETAIL_URL: detail(), PPT_TIMELINE_URL: route})
        self.assertEqual(fetch_timeline(client, "1", "123").status, "failed")

    def test_error_message_drops_query_string(self) -> None:
        def boom(params):
            raise requests.HTTPError("500 for url: https://x/search-ppt?token=secret")

        client = FakeClient({LIVE_COURSE_DETAIL_URL: detail(), PPT_TIMELINE_URL: boom})
        _, _, error = fetch_timeline(client, "1", "123")
        self.assertNotIn("secret", error)


class FetchLectureTests(unittest.TestCase):
    CID = "138926"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.urls = [f"https://img.buaa.edu.cn/{i}.jpg" for i in (1, 2, 3)]
        self.data = {url: jpeg_bytes((i * 30, 0, 0)) for i, url in enumerate(self.urls, 1)}
        self.task = fetch.LectureTask(self.CID, "123", lecture=11, title="t", course="c", teacher="x")

    def timeline_fn(self, counter: list | None = None):
        def fn(course_id, sub_id):
            if counter is not None:
                counter.append((course_id, sub_id))
            return TimelineResult(
                "ok", [{"time_sec": i, "img_url": u} for i, u in enumerate(self.urls, 1)], ""
            )

        return fn

    def download_fn(self, counter: list, fail=()):
        def fn(url, headers, timeout, sink):
            counter.append(url)
            if url in fail:
                raise requests.ConnectionError("unreachable")
            sink(self.data[url])

        return fn

    def run_once(self, *, counter=None, fail=(), timeline_counter=None, **kwargs):
        counter = counter if counter is not None else []
        return fetch.fetch_lecture(
            self.task,
            self.root,
            timeline_fn=self.timeline_fn(timeline_counter),
            download_fn=self.download_fn(counter, fail),
            retries=2,
            backoff=0.0,
            sleep=lambda seconds: None,
            **kwargs,
        )

    def manifest(self) -> dict:
        return store.read_manifest(self.root, self.CID, "123")

    def test_fresh_fetch_writes_ok_manifest(self) -> None:
        counter: list = []
        report = self.run_once(counter=counter)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["written"], 3)
        self.assertEqual(sorted(counter), sorted(self.urls))
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "ok")
        self.assertEqual(manifest["timeline_len"], 3)
        self.assertEqual([p["n"] for p in manifest["pages"]], [1, 2, 3])
        self.assertEqual([p["file"] for p in manifest["pages"]], ["0001.jpg", "0002.jpg", "0003.jpg"])
        self.assertEqual([p["width"] for p in manifest["pages"]], [64, 64, 64])
        self.assertEqual([p["time_sec"] for p in manifest["pages"]], [1, 2, 3])
        for page in manifest["pages"]:
            path = store.lecture_dir(self.root, self.CID, "123") / page["file"]
            self.assertEqual(store.sha256_file(path), page["sha256"])
            self.assertEqual(path.stat().st_size, page["bytes"])

    def test_second_run_downloads_nothing(self) -> None:
        self.run_once()
        counter: list = []
        timeline_counter: list = []
        report = self.run_once(counter=counter, timeline_counter=timeline_counter)
        self.assertTrue(report["skipped_lecture"])
        self.assertEqual(counter, [])
        self.assertEqual(timeline_counter, [])

    def test_failed_page_marks_lecture_failed_then_resumes(self) -> None:
        counter: list = []
        report = self.run_once(counter=counter, fail=(self.urls[1],))
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_pages"], [2])
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "failed")
        self.assertEqual([p["status"] for p in manifest["pages"]], ["ok", "failed", "ok"])

        counter2: list = []
        report2 = self.run_once(counter=counter2)
        self.assertEqual(report2["status"], "ok")
        self.assertEqual(counter2, [self.urls[1]])  # 已下好的页不重下
        self.assertEqual(report2["reused"], 2)
        self.assertEqual(self.manifest()["status"], "ok")

    def test_empty_timeline_writes_empty_manifest(self) -> None:
        report = fetch.fetch_lecture(
            self.task,
            self.root,
            timeline_fn=lambda c, s: TimelineResult("empty", [], ""),
            download_fn=self.download_fn([]),
        )
        self.assertEqual(report["status"], "empty")
        self.assertEqual(self.manifest()["pages"], [])
        again = fetch.fetch_lecture(
            self.task,
            self.root,
            timeline_fn=lambda c, s: (_ for _ in ()).throw(AssertionError("不该再请求")),
            download_fn=self.download_fn([]),
        )
        self.assertTrue(again["skipped_lecture"])

    def test_timeline_failure_writes_failed_manifest(self) -> None:
        report = fetch.fetch_lecture(
            self.task,
            self.root,
            timeline_fn=lambda c, s: TimelineResult("failed", [], "Timeout: timed out"),
            download_fn=self.download_fn([]),
        )
        self.assertEqual(report["status"], "failed")
        self.assertEqual(self.manifest()["error"], "Timeout: timed out")

    def test_timeline_exception_does_not_escape(self) -> None:
        report = fetch.fetch_lecture(
            self.task,
            self.root,
            timeline_fn=lambda c, s: (_ for _ in ()).throw(requests.Timeout("x")),
            download_fn=self.download_fn([]),
        )
        self.assertEqual(report["status"], "failed")
        self.assertEqual(self.manifest()["status"], "failed")

    def test_unreachable_network_keeps_batch_alive(self) -> None:
        def always_fail(url, headers, timeout, sink):
            raise requests.ConnectionError("unreachable")

        tasks = [
            self.task,
            fetch.LectureTask(self.CID, "456", lecture=12),
        ]
        reports = fetch.fetch_all(
            tasks,
            self.root,
            make_fns=lambda: (self.timeline_fn(), always_fail, {}),
            lecture_workers=2,
            image_workers=2,
            retries=1,
            backoff=0.0,
            log=lambda line: None,
        )
        self.assertEqual([r["status"] for r in reports], ["failed", "failed"])
        self.assertEqual(store.read_manifest(self.root, self.CID, "123")["status"], "failed")

    def test_changed_page_content_is_not_overwritten(self) -> None:
        self.run_once()
        original = {
            n: store.page_path(self.root, self.CID, "123", n).read_bytes() for n in (1, 2, 3)
        }
        self.data = {url: jpeg_bytes((0, 255, 0)) for url in self.urls}  # 服务器换了图
        report = self.run_once(force=True)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_pages"], [1, 2, 3])
        self.assertIn("StoreError", self.manifest()["error"])
        for n in (1, 2, 3):
            self.assertEqual(
                store.page_path(self.root, self.CID, "123", n).read_bytes(), original[n]
            )

    def test_bad_image_host_is_rejected(self) -> None:
        report = fetch.fetch_lecture(
            self.task,
            self.root,
            timeline_fn=lambda c, s: TimelineResult(
                "ok", [{"time_sec": 1, "img_url": "https://evil.example.com/1.jpg"}], ""
            ),
            download_fn=self.download_fn([]),
            retries=1,
            backoff=0.0,
            sleep=lambda seconds: None,
        )
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_pages"], [1])


class ListSessionsTests(unittest.TestCase):
    def test_auth_failure_is_reported(self) -> None:
        client = FakeClient(
            {LIVE_COURSE_DETAIL_URL: FakeResponse({"code": 500, "msg": "用户认证失败"})}
        )
        client.list_course_sessions = lambda course_id: []
        with self.assertRaises(ApiCodeError) as ctx:
            list_sessions(client, "138926")
        self.assertIn("500", str(ctx.exception))

    def test_ok_but_no_sessions_returns_empty(self) -> None:
        client = FakeClient({LIVE_COURSE_DETAIL_URL: FakeResponse({"code": 0, "list": []})})
        client.list_course_sessions = lambda course_id: []
        self.assertEqual(list_sessions(client, "138926"), [])


class HttpDownloadTests(unittest.TestCase):
    """用本地 HTTP 服务覆盖真实的流式下载路径（requests stream=True）。"""

    def setUp(self) -> None:
        import http.server
        import threading

        payload = jpeg_bytes((7, 8, 9))
        missing = jpeg_bytes((1, 1, 1))

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path == "/a.jpg":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    for i in range(0, len(payload), 1000):
                        self.wfile.write(payload[i : i + 1000])
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", str(len(missing)))
                    self.end_headers()
                    self.wfile.write(missing)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.payload = payload
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_streams_chunks_to_sink(self) -> None:
        chunks: list[bytes] = []
        fetch.http_download(self.base + "/a.jpg", {}, 10.0, chunks.append)
        self.assertEqual(b"".join(chunks), self.payload)
        self.assertTrue(chunks)

    def test_http_error_raises(self) -> None:
        with self.assertRaises(requests.HTTPError):
            fetch.http_download(self.base + "/missing.jpg", {}, 10.0, lambda chunk: None)


class HelperTests(unittest.TestCase):
    def test_parse_lectures(self) -> None:
        self.assertEqual(fetch.parse_lectures("1,3-5"), {1, 3, 4, 5})
        self.assertEqual(fetch.parse_lectures(""), set())


if __name__ == "__main__":
    unittest.main()
