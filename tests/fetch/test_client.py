"""Tests for the ESPN HTTP client."""

import itertools
from types import MappingProxyType
from typing import Any

import pytest
from curl_cffi import requests as cf_requests

from association.fetch.client import ESPNClient


def test_client_uses_curl_cffi_not_plain_requests() -> None:
    """ESPN's CDN does TLS-fingerprint bot mitigation - plain
    `requests`/`httpx` get a 403 even with a real browser User-Agent header;
    only curl (and curl_cffi's browser TLS impersonation) get through. Guards
    against someone "simplifying" this back to plain `requests` and silently
    breaking every fetch."""
    client = ESPNClient()
    assert isinstance(client.session, cf_requests.Session)


def test_get_json_returns_none_on_404(monkeypatch: pytest.MonkeyPatch) -> None:
    client = ESPNClient()

    class FakeResp:
        status_code = 404
        content = b""

    monkeypatch.setattr(client.session, "get", lambda *a, **k: FakeResp())
    assert client.get_json("http://example.com") is None


def test_get_json_returns_none_on_400(monkeypatch: pytest.MonkeyPatch) -> None:
    client = ESPNClient()

    class FakeResp:
        status_code = 400
        content = b""

    monkeypatch.setattr(client.session, "get", lambda *a, **k: FakeResp())
    assert client.get_json("http://example.com") is None


def test_get_json_parses_body_on_200(monkeypatch: pytest.MonkeyPatch) -> None:
    client = ESPNClient()

    class FakeResp:
        status_code = 200
        content = b'{"a": 1}'

        def json(self) -> dict:
            return {"a": 1}

        def raise_for_status(self) -> None:
            pass

    monkeypatch.setattr(client.session, "get", lambda *a, **k: FakeResp())
    assert client.get_json("http://example.com") == {"a": 1}


def test_get_json_retries_on_5xx_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    client = ESPNClient(max_retries=3)
    monkeypatch.setattr(client, "_sleep_backoff", lambda attempt: None)  # skip real sleep
    calls = {"n": 0}

    class ErrResp:
        status_code = 503
        content = b""

    class OkResp:
        status_code = 200
        content = b'{"ok": true}'

        def json(self) -> dict:
            return {"ok": True}

        def raise_for_status(self) -> None:
            pass

    def fake_get(*a: object, **k: object) -> ErrResp | OkResp:
        calls["n"] += 1
        return ErrResp() if calls["n"] < 3 else OkResp()

    monkeypatch.setattr(client.session, "get", fake_get)
    result = client.get_json("http://example.com")
    assert result == {"ok": True}
    assert calls["n"] == 3


def test_get_json_gives_up_after_max_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    client = ESPNClient(max_retries=2)
    monkeypatch.setattr(client, "_sleep_backoff", lambda attempt: None)

    class ErrResp:
        status_code = 503
        content = b""

    monkeypatch.setattr(client.session, "get", lambda *a, **k: ErrResp())
    with pytest.raises(RuntimeError):
        client.get_json("http://example.com")


# ---------------- concurrency ----------------


def test_each_thread_gets_its_own_session() -> None:
    """A curl_cffi session wraps one libcurl handle and cannot be shared, so
    workers must not fetch through the same one."""
    import threading

    client = ESPNClient()
    main = client.session
    # The sessions themselves are kept, not their ids: a thread-local session is
    # freed when its thread ends, and the next one can land on the same address.
    seen: list[object] = []
    lock = threading.Lock()

    def record() -> None:
        session = client.session
        with lock:
            seen.append(session)

    threads = [threading.Thread(target=record) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len({id(session) for session in seen}) == 3
    assert all(session is not main for session in seen)
    assert client.session is main  # and the caller keeps the one it had


def test_the_rate_limit_is_shared_between_threads() -> None:
    """The rate limit is a promise about how hard this hits ESPN. Per-thread
    allowances would multiply it by the worker count - eight workers at
    --rate-limit 10 would mean 80 requests/second."""
    import threading
    import time

    client = ESPNClient(rate_limit=50)  # 20ms apart
    stamps: list[float] = []
    lock = threading.Lock()

    def issue() -> None:
        client._throttle()
        with lock:
            stamps.append(time.monotonic())

    threads = [threading.Thread(target=issue) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    stamps.sort()
    gaps = [b - a for a, b in itertools.pairwise(stamps)]
    # Generous slack: a loaded machine makes gaps LARGER, never smaller, so a
    # floor is the safe thing to assert.
    assert min(gaps) >= 0.015, gaps
    assert len(stamps) == 6


def test_no_throttling_at_all_when_the_rate_limit_is_zero() -> None:
    client = ESPNClient(rate_limit=0)
    client._throttle()  # must not raise, must not block
    assert client._min_interval == 0.0


# ---------------- paged collections ----------------


class _PagedSession:
    """A session that answers like ESPN's core API: `count` items in pages of
    `page_size`, wrapped in the envelope that endpoint really returns."""

    def __init__(self, count: int, page_size: int = 25) -> None:
        self.count, self.page_size = count, page_size
        self.requests: list[tuple[int, int]] = []

    def get(self, url: str, params: dict | None = None, timeout: float | None = None) -> Any:
        params = params or {}
        size = int(params.get("limit") or self.page_size)
        page = int(params.get("page") or 1)
        self.requests.append((page, size))
        start = (page - 1) * size
        items = [{"i": n} for n in range(start, min(start + size, self.count))]
        body = {
            "count": self.count,
            "pageIndex": page,
            "pageSize": size,
            "pageCount": max(1, -(-self.count // size)),
            "items": items,
        }

        class Resp:
            status_code = 200
            content = b"{}"

            def json(self) -> dict:
                return body

            def raise_for_status(self) -> None:
                pass

        return Resp()


def test_get_collection_returns_every_item_not_the_first_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """ESPN's power index answers `count: 90` in pages of 25, and reading
    page 1 alone stores 25 rows a season - no error, a valid shape, the
    missing 65 easily read as ESPN "keeping only postseason teams"."""
    client = ESPNClient()
    session = _PagedSession(count=90)
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    items = client.get_collection("http://example.com/powerindex")
    assert len(items) == 90
    assert items[0] == {"i": 0} and items[-1] == {"i": 89}


def test_get_collection_pages_when_the_server_caps_the_page_size(monkeypatch: pytest.MonkeyPatch) -> None:
    """Asking for a big page is the fast path, not the guarantee: a server that
    caps `limit` must still be read to the end, or this method would truncate
    exactly like the call it replaces."""
    client = ESPNClient()
    session = _PagedSession(count=90, page_size=25)

    def capped(url: str, params: dict | None = None, timeout: float | None = None) -> Any:
        params = dict(params or {})
        params["limit"] = 25  # the server ignores what we asked for
        return _PagedSession.get(session, url, params, timeout)

    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    monkeypatch.setattr(session, "get", capped)
    items = client.get_collection("http://example.com/powerindex")
    assert len(items) == 90
    assert [page for page, _ in session.requests] == [1, 2, 3, 4]


def test_get_collection_warns_when_it_holds_fewer_than_the_declared_count(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """A short read is a finding, not a crash: the rows fetched are real, and
    aborting a whole pull over one endpoint would be worse than saying so."""
    client = ESPNClient()

    class Lying(_PagedSession):
        def get(self, url: str, params: dict | None = None, timeout: float | None = None) -> Any:
            resp = super().get(url, params, timeout)
            body = resp.json()
            body["count"] = 90  # claims 90, serves one page and says so
            body["pageCount"] = 1
            return resp

    session = Lying(count=25)
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    with caplog.at_level("WARNING"):
        items = client.get_collection("http://example.com/powerindex")
    assert len(items) == 25
    assert "declared 90 items, fetched 25" in caplog.text


def test_get_json_warns_when_it_returns_one_page_of_a_collection(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """The guard that makes this class of bug loud for any endpoint added later.
    A short page and a short dataset are indistinguishable without it."""
    client = ESPNClient()
    session = _PagedSession(count=90)
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    with caplog.at_level("WARNING"):
        data = client.get_json("http://example.com/powerindex")
    assert isinstance(data, dict)
    assert len(data["items"]) == 25
    assert "page 1 of 4" in caplog.text and "get_collection" in caplog.text


def test_get_json_stays_quiet_for_a_single_page_response(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Every other endpoint this project reads is a single resource or a nested
    document, and must not start logging warnings."""
    client = ESPNClient()
    session = _PagedSession(count=10)
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    with caplog.at_level("WARNING"):
        client.get_json("http://example.com/onepage")
    assert caplog.text == ""


def test_get_collection_warns_and_returns_empty_when_the_first_page_is_rejected(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """#90: `_request_json` returns None for a 400 (same as a 404), so a
    first page rejected leaves `get_collection` no declared count, and the
    declared-vs-fetched check below cannot fire. An endpoint that starts
    rejecting `limit=1000` would store a short collection with nothing in
    the log, so it warns instead. This also pins the docstring's
    claim that `get_collection` returns `[]` exactly where `get_json` would
    return None."""
    client = ESPNClient()

    class Rejecting:
        def get(self, url: str, params: dict | None = None, timeout: float | None = None) -> Any:
            class FakeResp:
                status_code = 400
                content = b""

            return FakeResp()

    session = Rejecting()
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))

    assert client.get_json("http://example.com/powerindex") is None

    with caplog.at_level("WARNING"):
        items = client.get_collection("http://example.com/powerindex")
    assert items == []
    assert "powerindex" in caplog.text and "first page" in caplog.text


def test_get_collection_warns_when_the_first_page_is_not_the_paged_shape(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """A 200 whose body has no `items` list is just as unreadable as a 400 -
    `get_collection` must not go quiet on it either."""
    client = ESPNClient()

    class Malformed:
        def get(self, url: str, params: dict | None = None, timeout: float | None = None) -> Any:
            class FakeResp:
                status_code = 200
                content = b'{"unexpected": true}'

                def json(self) -> dict:
                    return {"unexpected": True}

                def raise_for_status(self) -> None:
                    pass

            return FakeResp()

    session = Malformed()
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))

    with caplog.at_level("WARNING"):
        items = client.get_collection("http://example.com/powerindex")
    assert items == []
    assert "powerindex" in caplog.text and "first page" in caplog.text


def test_get_collection_stays_quiet_for_a_genuinely_empty_collection(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """A real empty collection (count 0, one page, no items) must not warn like
    a failure - the whole point of the new warning is to make the failure case
    loud without making this one noisy."""
    client = ESPNClient()
    session = _PagedSession(count=0)
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    with caplog.at_level("WARNING"):
        items = client.get_collection("http://example.com/empty")
    assert items == []
    assert caplog.text == ""


class _RefusingSession:
    """A session whose main host answers 403 and whose every other host answers 200, recording each URL asked."""

    def __init__(self, refusing: set[str]) -> None:
        self.refusing = refusing
        self.asked: list[str] = []

    def get(self, url: str, params: dict | None = None, timeout: float | None = None) -> Any:
        self.asked.append(url)
        refused = any(f"//{host}/" in url for host in self.refusing)

        class Resp:
            status_code = 403 if refused else 200
            content = b"Access Denied" if refused else b'{"ok": true}'

            def json(self) -> dict:
                return {"ok": True}

            def raise_for_status(self) -> None:
                if refused:
                    raise cf_requests.exceptions.HTTPError("HTTP Error 403", 0, self)

        return Resp()


def _refusing_client(monkeypatch: pytest.MonkeyPatch, refusing: set[str]) -> tuple[ESPNClient, _RefusingSession]:
    client = ESPNClient(rate_limit=0)
    session = _RefusingSession(refusing)
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    return client, session


def test_a_refused_host_is_asked_once_then_left_for_its_fallback(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """ESPN's CDN refuses ``site.api.espn.com`` from a hosting provider's
    address (403, late 2026) and serves the same paths on
    ``site.web.api.espn.com``. The first refusal sends that request to the
    fallback; every later request skips the refused host, so a pull pays one
    wasted request and says so once."""
    client, session = _refusing_client(monkeypatch, {"site.api.espn.com"})
    with caplog.at_level("WARNING", logger="association.fetch.client"):
        assert client.get_json("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary", {"event": "1"}) == {"ok": True}
        assert client.get_json("https://site.api.espn.com/apis/v2/sports/basketball/nba/standings") == {"ok": True}
    assert session.asked == [
        "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary",
        "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/summary",
        "https://site.web.api.espn.com/apis/v2/sports/basketball/nba/standings",
    ]
    assert [r.getMessage() for r in caplog.records].count("site.api.espn.com refused this client (403) - sending its requests to site.web.api.espn.com for the rest of this run") == 1


def test_a_host_that_answers_is_never_rerouted(monkeypatch: pytest.MonkeyPatch) -> None:
    client, session = _refusing_client(monkeypatch, set())
    client.get_json("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams")
    assert session.asked == ["https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams"]


def test_a_403_from_a_host_with_no_fallback_is_still_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    """The NetPoints bucket answers 403 for a season with no file, and the
    pipeline reads that status: it must reach the caller, with no second
    request."""
    client, session = _refusing_client(monkeypatch, {"nfl-player-metrics.s3.amazonaws.com"})
    with pytest.raises(cf_requests.exceptions.HTTPError):
        client.get_json("https://nfl-player-metrics.s3.amazonaws.com/net-pts/fingerprint-files/nbafingerprint_2030.json")
    assert len(session.asked) == 1


def test_a_403_from_the_fallback_host_too_is_raised_not_read_as_no_data(monkeypatch: pytest.MonkeyPatch) -> None:
    client, session = _refusing_client(monkeypatch, {"site.api.espn.com", "site.web.api.espn.com"})
    with pytest.raises(cf_requests.exceptions.HTTPError):
        client.get_json("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams")
    assert len(session.asked) == 2


class _VersionedSession:
    """A session serving one file under an ETag: 304 and no body to a request naming it, 404 for another path."""

    def __init__(self, etag: str) -> None:
        self.etag = etag
        self.sent: list[dict | None] = []

    def get(self, url: str, params: dict | None = None, timeout: float | None = None, headers: dict | None = None) -> Any:
        self.sent.append(headers)
        etag = self.etag
        missing = url.endswith("/missing.json")
        unchanged = (headers or {}).get("If-None-Match") == etag

        class Resp:
            status_code = 404 if missing else 304 if unchanged else 200
            content = b"" if unchanged else b'{"ok": true}'
            headers = MappingProxyType({"etag": etag})

            def json(self) -> dict:
                return {"ok": True}

            def raise_for_status(self) -> None:
                return None

        return Resp()


def test_a_file_is_fetched_only_if_the_source_no_longer_holds_the_version_held(monkeypatch: pytest.MonkeyPatch) -> None:
    """ESPN rewrites its NetPoints files in place, so "fetched once" is not
    "current" - and its buckets answer a conditional request. With no version
    held the file comes whole, with its ETag; handed that ETag back, the
    source says 304 and nothing is downloaded; a new ETag at the source is a
    new file; a file the source lacks is no data and no version."""
    client = ESPNClient(rate_limit=0)
    session = _VersionedSession('"v1"')
    monkeypatch.setattr(ESPNClient, "session", property(lambda self: session))
    url = "https://nfl-player-metrics.s3.amazonaws.com/net-pts/nba_net_pts_data.json"

    first = client.get_json_if_changed(url, None)
    assert first == ({"ok": True}, '"v1"')
    assert session.sent == [None]  # an unconditional request carries no extra header
    assert client.get_json_if_changed(url, '"v1"') is None
    assert session.sent[-1] == {"If-None-Match": '"v1"'}
    session.etag = '"v2"'
    assert client.get_json_if_changed(url, '"v1"') == ({"ok": True}, '"v2"')
    assert client.get_json_if_changed("https://nfl-player-metrics.s3.amazonaws.com/net-pts/missing.json", '"v1"') == (None, None)


class _FakeS3:
    """The bucket's ``get_object``: one object under an ETag, a 304 raised as botocore raises it."""

    def __init__(self) -> None:
        self.asked: list[dict] = []

    def get_object(self, **kwargs: Any) -> dict:
        from io import BytesIO

        from botocore.exceptions import ClientError

        self.asked.append(kwargs)
        if kwargs["Key"].endswith("2026-04-11.json"):
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        if kwargs.get("IfNoneMatch") == '"v1"':
            raise ClientError({"Error": {"Code": "304", "Message": "Not Modified"}}, "GetObject")
        return {"Body": BytesIO(b'{"team_box": []}'), "ETag": '"v1"'}


def test_a_dates_object_is_asked_for_by_the_version_held() -> None:
    """The per-game bucket refuses a listing and answers a conditional
    request: an object still at the ETag held is "unchanged" (None), one with
    no ETag held comes whole with its own, and a date with no object is no
    data and no version."""
    from association.fetch.netpoints_client import NetPointsDailyClient

    client = NetPointsDailyClient()
    client._s3 = s3 = _FakeS3()
    assert client.get_daily("2026-04-12", 2025) == ({"team_box": []}, '"v1"')
    assert "IfNoneMatch" not in s3.asked[-1]
    assert client.get_daily("2026-04-12", 2025, '"v1"') is None
    assert s3.asked[-1] == {"Bucket": "espnsportsanalytics.com", "Key": "NBA/netpts/2025/2026-04-12.json", "IfNoneMatch": '"v1"'}
    assert client.get_daily_players("2026-04-12", 2025, '"v0"') == ({"team_box": []}, '"v1"')
    assert s3.asked[-1]["Key"] == "NBA/netpts/2025/2026-04-12_player.json"
    assert client.get_daily("2026-04-11", 2025, '"v1"') == (None, None)
