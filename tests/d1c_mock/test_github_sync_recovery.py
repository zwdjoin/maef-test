"""Offline protocol-model tests for D1-C retry and partial-success behavior.

These tests exercise this file's small test client against an in-memory mock transport.
They do not execute the MAEF runtime or contact GitHub.
"""

from __future__ import annotations

import base64
import hashlib
import unittest
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

BASE = "/repos/zwdjoin/maef-test"
DOC_PATH = "knowledge/topics/TEST-DOC-001.md"


def blob_sha(content: str) -> str:
    raw = content.encode()
    payload = f"blob {len(raw)}\0".encode() + raw
    return hashlib.sha1(payload).hexdigest()


@dataclass
class StoredDoc:
    content: str
    sha: str


class SimulatedTimeout(Exception):
    pass


class SimulatedConnectionError(Exception):
    pass


@dataclass
class MockResponse:
    status_code: int
    data: Any

    def json(self) -> Any:
        return self.data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}: {self.data}")


@dataclass
class MockRequest:
    method: str
    path: str
    data: Any = None
    params: dict[str, str] | None = None


class MockGitHub:
    """In-memory local HTTP transport model. It never opens a network socket."""
    def __init__(self) -> None:
        self.doc: StoredDoc | None = None
        self.prs: list[dict[str, Any]] = []
        self.calls: defaultdict[tuple[str, str], int] = defaultdict(int)
        self.faults: defaultdict[tuple[str, str], deque[str]] = defaultdict(deque)
        self.next_pr = 1

    def inject(self, method: str, suffix: str, *faults: str) -> None:
        self.faults[(method, suffix)].extend(faults)

    def transport(self, request: MockRequest) -> MockResponse:
        suffix = request.path.removeprefix(BASE)
        key = (request.method, suffix)
        self.calls[key] += 1
        fault = self.faults[key].popleft() if self.faults[key] else ""
        if fault in {"timeout_before", "connection_before"}:
            if fault == "timeout_before":
                raise SimulatedTimeout("simulated timeout before server commit")
            raise SimulatedConnectionError("simulated connection interruption")
        if fault.startswith("http_"):
            return MockResponse(int(fault[5:]), {"message": "injected server failure"})

        response = self._dispatch(request, suffix)
        if fault == "timeout_after":
            raise SimulatedTimeout("simulated response loss after server commit")
        if fault == "connection_after":
            raise SimulatedConnectionError("simulated connection loss after server commit")
        return response

    def _dispatch(self, request: MockRequest, suffix: str) -> MockResponse:
        if suffix == f"/contents/{DOC_PATH}" and request.method == "GET":
            if self.doc is None:
                return MockResponse(404, {"message": "Not Found"})
            encoded = base64.b64encode(self.doc.content.encode()).decode()
            return MockResponse(200, {"sha": self.doc.sha, "content": encoded})

        if suffix == f"/contents/{DOC_PATH}" and request.method == "PUT":
            data = request.data
            current_sha = self.doc.sha if self.doc else None
            supplied_sha = data.get("sha")
            if current_sha != supplied_sha:
                return MockResponse(409, {"message": "sha does not match"})
            content = base64.b64decode(data["content"]).decode()
            self.doc = StoredDoc(content=content, sha=blob_sha(content))
            return MockResponse(200, {"content": {"sha": self.doc.sha}})

        if suffix == "/pulls" and request.method == "GET":
            head = (request.params or {}).get("head")
            state = (request.params or {}).get("state", "open")
            found = [p for p in self.prs if p["head"] == head and p["state"] == state]
            return MockResponse(200, found)

        if suffix == "/pulls" and request.method == "POST":
            data = request.data
            pr = {"number": self.next_pr, "title": data["title"], "body": data["body"],
                  "head": f"zwdjoin:{data['head']}", "state": "open", "draft": True}
            self.next_pr += 1
            self.prs.append(pr)
            return MockResponse(201, pr)

        if suffix.startswith("/pulls/") and request.method == "PATCH":
            number = int(suffix.rsplit("/", 1)[1])
            data = request.data
            for pr in self.prs:
                if pr["number"] == number and pr["state"] == "open":
                    pr.update(data)
                    return MockResponse(200, pr)
            return MockResponse(404, {"message": "PR not found"})

        return MockResponse(404, {"message": "unhandled mock route"})


class MockSession:
    def __init__(self, transport: MockGitHub) -> None:
        self.transport = transport

    def request(self, method: str, path: str, data: Any = None,
                params: dict[str, str] | None = None) -> MockResponse:
        return self.transport.transport(MockRequest(method, path, data, params))

    def get(self, path: str, params: dict[str, str] | None = None) -> MockResponse:
        return self.request("GET", path, params=params)

    def put(self, path: str, data: Any) -> MockResponse:
        return self.request("PUT", path, data=data)

    def post(self, path: str, data: Any) -> MockResponse:
        return self.request("POST", path, data=data)

    def patch(self, path: str, data: Any) -> MockResponse:
        return self.request("PATCH", path, data=data)


class SyncClient:
    """Minimal read-before-write policy under test; not MAEF production code."""

    def __init__(self, server: MockGitHub) -> None:
        self.server = server
        self.http = MockSession(server)

    def read_doc(self) -> StoredDoc | None:
        response = self.http.get(f"{BASE}/contents/{DOC_PATH}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        content = base64.b64decode(data["content"]).decode()
        return StoredDoc(content, data["sha"])

    def ensure_doc(self, content: str) -> str:
        for attempt in range(2):
            current = self.read_doc()
            if current and current.content == content:
                return "UNCHANGED"
            payload: dict[str, Any] = {"message": "sync synthetic topic",
                                       "content": base64.b64encode(content.encode()).decode()}
            if current:
                payload["sha"] = current.sha
            try:
                response = self.http.put(f"{BASE}/contents/{DOC_PATH}", data=payload)
            except (SimulatedTimeout, SimulatedConnectionError):
                after = self.read_doc()
                return "VERIFIED_AFTER_RESPONSE_LOSS" if after and after.content == content else "UNKNOWN"
            if response.status_code == 200 or response.status_code == 201:
                return "WRITTEN"
            if response.status_code == 409:
                after = self.read_doc()
                return "CONFLICT_PRESERVED" if after and after.content != content else "UNKNOWN"
            if response.status_code in (500, 503):
                after = self.read_doc()
                if after and after.content == content:
                    return "VERIFIED_AFTER_SERVER_ERROR"
                if attempt == 0:
                    continue
                return "FAILED_BOUNDED_RETRY"
            response.raise_for_status()
        return "FAILED_BOUNDED_RETRY"

    def ensure_pr(self, branch: str, title: str) -> dict[str, Any]:
        head = f"zwdjoin:{branch}"
        found = self.http.get(f"{BASE}/pulls", params={"head": head, "state": "open"})
        found.raise_for_status()
        if found.json():
            return found.json()[0]
        try:
            created = self.http.post(f"{BASE}/pulls", data={
                "title": title, "head": branch, "base": "main", "draft": True, "body": "synthetic test",
            })
            created.raise_for_status()
            return created.json()
        except (SimulatedTimeout, SimulatedConnectionError):
            reread = self.http.get(f"{BASE}/pulls", params={"head": head, "state": "open"})
            reread.raise_for_status()
            if len(reread.json()) == 1:
                return reread.json()[0]
            raise RuntimeError("PR creation outcome remains unknown")

    def update_pr(self, number: int, body: str) -> bool:
        response = self.http.patch(f"{BASE}/pulls/{number}", data={"body": body})
        return response.status_code == 200


class D1CMockRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mock = MockGitHub()
        self.client = SyncClient(self.mock)

    def test_timeout_before_write_is_unknown_and_not_blindly_retried(self) -> None:
        self.mock.inject("PUT", f"/contents/{DOC_PATH}", "timeout_before")
        result = self.client.ensure_doc("topic v1")
        self.assertEqual(result, "UNKNOWN")
        self.assertEqual(self.mock.calls[("PUT", f"/contents/{DOC_PATH}")], 1)
        self.assertIsNone(self.mock.doc)

    def test_http_500_uses_bounded_retry_after_readback(self) -> None:
        self.mock.inject("PUT", f"/contents/{DOC_PATH}", "http_500")
        self.assertEqual(self.client.ensure_doc("topic v1"), "WRITTEN")
        self.assertEqual(self.mock.calls[("PUT", f"/contents/{DOC_PATH}")], 2)

    def test_persistent_http_503_stops_after_two_attempts(self) -> None:
        self.mock.inject("PUT", f"/contents/{DOC_PATH}", "http_503", "http_503")
        self.assertEqual(self.client.ensure_doc("topic v1"), "FAILED_BOUNDED_RETRY")
        self.assertEqual(self.mock.calls[("PUT", f"/contents/{DOC_PATH}")], 2)
        self.assertIsNone(self.mock.doc)

    def test_connection_interruption_reads_remote_before_retry_decision(self) -> None:
        self.mock.inject("PUT", f"/contents/{DOC_PATH}", "connection_before")
        self.assertEqual(self.client.ensure_doc("topic v1"), "UNKNOWN")
        self.assertEqual(self.mock.calls[("PUT", f"/contents/{DOC_PATH}")], 1)
        self.assertIsNone(self.mock.doc)

    def test_response_lost_after_write_is_reconciled_without_second_write(self) -> None:
        self.mock.inject("PUT", f"/contents/{DOC_PATH}", "timeout_after")
        self.assertEqual(self.client.ensure_doc("topic v1"), "VERIFIED_AFTER_RESPONSE_LOSS")
        self.assertEqual(self.mock.calls[("PUT", f"/contents/{DOC_PATH}")], 1)
        observed = self.client.read_doc()
        self.assertEqual(observed.content, "topic v1")
        self.assertEqual(observed.sha, blob_sha("topic v1"))

    def test_file_success_pr_failure_then_resume_preserves_file(self) -> None:
        self.assertEqual(self.client.ensure_doc("topic v1"), "WRITTEN")
        pr = self.client.ensure_pr("test/topic", "synthetic topic")
        self.mock.inject("PATCH", f"/pulls/{pr['number']}", "http_503")
        self.assertFalse(self.client.update_pr(pr["number"], "updated body"))
        writes_before = self.mock.calls[("PUT", f"/contents/{DOC_PATH}")]
        self.assertEqual(self.client.ensure_doc("topic v1"), "UNCHANGED")
        found_pr = self.client.ensure_pr("test/topic", "synthetic topic")
        self.assertEqual(found_pr["number"], pr["number"])
        self.assertTrue(self.client.update_pr(pr["number"], "updated body"))
        self.assertEqual(self.mock.calls[("PUT", f"/contents/{DOC_PATH}")], writes_before)
        self.assertEqual(len(self.mock.prs), 1)
        self.assertEqual(self.mock.doc.content, "topic v1")

    def test_pr_create_response_lost_reuses_existing_activity(self) -> None:
        self.mock.inject("POST", "/pulls", "timeout_after")
        pr = self.client.ensure_pr("test/topic", "synthetic topic")
        self.assertEqual(pr["number"], 1)
        self.assertEqual(len(self.mock.prs), 1)
        same = self.client.ensure_pr("test/topic", "synthetic topic")
        self.assertEqual(same["number"], 1)
        self.assertEqual(self.mock.calls[("POST", "/pulls")], 1)

    def test_duplicate_content_is_noop(self) -> None:
        self.assertEqual(self.client.ensure_doc("topic v1"), "WRITTEN")
        before = self.mock.calls[("PUT", f"/contents/{DOC_PATH}")]
        old_sha = self.mock.doc.sha
        self.assertEqual(self.client.ensure_doc("topic v1"), "UNCHANGED")
        self.assertEqual(self.mock.calls[("PUT", f"/contents/{DOC_PATH}")], before)
        self.assertEqual(self.mock.doc.sha, old_sha)

    def test_remote_update_between_read_and_write_is_preserved(self) -> None:
        self.mock.doc = StoredDoc("remote writer v2", blob_sha("remote writer v2"))
        stale_sha = blob_sha("old local snapshot")
        response = self.client.http.put(f"{BASE}/contents/{DOC_PATH}", data={
            "message": "stale update", "content": base64.b64encode(b"stale overwrite").decode(), "sha": stale_sha,
        })
        self.assertEqual(response.status_code, 409)
        latest = self.client.read_doc()
        self.assertEqual(latest.content, "remote writer v2")
        self.assertEqual(latest.sha, blob_sha("remote writer v2"))
        self.assertNotEqual(latest.content, "stale overwrite")


if __name__ == "__main__":
    unittest.main(verbosity=2)
