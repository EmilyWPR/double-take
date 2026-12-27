import http.client
import json
import sys
import time
import types
from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest

from doubletake import companion
from doubletake.companion import CompanionServer, play_message

TIMEOUT = 5


@pytest.fixture
def server():
    s = CompanionServer()
    s.start()
    yield s
    s.stop()


def get(server, path, token=True, host=None):
    """Send a GET exactly as written (no path clean-up). Returns status, type and body."""
    url = urlsplit(server.url)
    conn = http.client.HTTPConnection(url.hostname, url.port, timeout=TIMEOUT)
    try:
        conn.putrequest("GET", path + (f"?{url.query}" if token else ""), skip_host=True)
        conn.putheader("Host", host or url.netloc)
        conn.endheaders()
        response = conn.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()
    finally:
        conn.close()


@contextmanager
def event_stream(server):
    url = urlsplit(server.url)
    conn = http.client.HTTPConnection(url.hostname, url.port, timeout=TIMEOUT)
    conn.request("GET", f"/events?{url.query}")
    response = conn.getresponse()
    try:
        assert response.status == 200
        assert response.getheader("Content-Type") == "text/event-stream"
        yield response
    finally:
        response.close()
        conn.close()


def read_message(response):
    while True:
        line = response.readline()
        assert line, "the stream ended"
        if line.startswith(b"data: "):
            return json.loads(line.removeprefix(b"data: "))


def wait_until(condition):
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def test_play_message():
    assert play_message("a_b-c_d1234", 12.5, 14.25, "Movies::Demo") == {
        "type": "play", "videoId": "a_b-c_d1234", "start": 12.5, "end": 14.25,
        "pad": 0.25, "title": "Movies::Demo"}


def test_play_message_title_is_optional():
    assert play_message("a_b-c_d1234", 0, 1) == {
        "type": "play", "videoId": "a_b-c_d1234", "start": 0, "end": 1,
        "pad": 0.25, "title": ""}


def test_request_without_token_is_refused(server):
    for path in ("/", "/events", "/static/youtube.js", "/nothing"):
        assert get(server, path, token=False)[0] == 403
    assert get(server, "/?t=wrong", token=False)[0] == 403


def test_request_with_other_host_is_refused(server):
    port = urlsplit(server.url).port
    for host in ("evil.example", f"evil.example:{port}", f"localhost:{port}", "127.0.0.1"):
        assert get(server, "/", host=host)[0] == 403


def test_page_is_served(server):
    status, content_type, body = get(server, "/")
    assert status == 200
    assert content_type.startswith("text/html")
    assert b"<title>Double Take</title>" in body


def test_only_listed_static_files_are_served(server):
    status, content_type, body = get(server, "/static/youtube.js")
    assert status == 200
    assert content_type.startswith("application/javascript")
    assert b"DTYouTube" in body
    for path in ("/static/../__init__.py", "/static/..%2f__init__.py", "/static/other.js",
                 "/static/player.js", "/static/"):
        assert get(server, path)[0] in (403, 404)


def test_message_reaches_open_stream(server):
    with event_stream(server) as stream:
        assert server.connected_count == 1
        assert server.send({"text": "línea\n2"}) is True
        assert read_message(stream) == {"text": "línea\n2"}


def test_message_reaches_every_page(server):
    with event_stream(server) as one, event_stream(server) as two:
        assert server.send({"n": 1}) is True
        assert read_message(one) == read_message(two) == {"n": 1}


def test_latest_pending_message_is_delivered_once(server):
    assert server.send({"n": 1}) is False
    assert server.send({"n": 2}) is False
    with event_stream(server) as stream:
        assert read_message(stream) == {"n": 2}
        with event_stream(server) as later:
            server.send({"n": 3})
            assert read_message(later) == {"n": 3}


def test_old_pending_message_is_dropped(server, monkeypatch):
    monkeypatch.setattr(companion, "PENDING_TTL", -1)
    server.send({"n": 1})
    with event_stream(server) as stream:
        server.send({"n": 2})
        assert read_message(stream) == {"n": 2}


def test_closed_page_is_noticed_when_sending(server):
    with event_stream(server) as stream:
        server.send({"n": 1})
        read_message(stream)
    # The very first send after closing must not count as delivered
    assert server.send({"n": 2}) is False
    assert server.connected_count == 0


def test_closed_page_is_removed_without_sending(server):
    with event_stream(server):
        assert server.connected_count == 1
    # Look at the list itself: connected_count would drop closed pages on its own
    wait_until(lambda: not server._clients)


def test_stop_ends_streams_and_can_be_called_twice(server):
    with event_stream(server) as stream:
        server.stop()
        assert stream.read() == b""
    server.stop()
    assert server.connected_count == 0


def test_start_twice_keeps_the_same_server(server):
    url = server.url
    server.start()
    assert server.url == url


@pytest.fixture
def opened(monkeypatch):
    """The links the shared server opened, without opening a real browser."""
    links = []
    fake = types.ModuleType("aqt.utils")
    fake.openLink = links.append
    monkeypatch.setitem(sys.modules, "aqt.utils", fake)
    yield links
    companion.shutdown()
    companion.shutdown()   # safe to call twice


def test_send_to_browser_opens_one_tab(opened):
    companion.send_to_browser({"n": 1})
    companion.send_to_browser({"n": 2})   # the first tab is still loading
    shared = companion.get_server()
    assert opened == [shared.url]
    with event_stream(shared) as stream:
        assert read_message(stream) == {"n": 2}
        companion.send_to_browser({"n": 3})
        assert read_message(stream) == {"n": 3}
    assert len(opened) == 1
    companion.send_to_browser({"n": 4})   # that tab connected and was closed again
    assert len(opened) == 2


def test_open_browser_player_opens_only_when_needed(opened):
    companion.open_browser_player()
    companion.open_browser_player()       # the first tab is still loading
    companion.send_to_browser({"n": 1})   # shares the same rule
    assert len(opened) == 1
    with event_stream(companion.get_server()) as stream:
        assert read_message(stream) == {"n": 1}
        companion.open_browser_player()   # already connected
        assert len(opened) == 1


def test_notify_browser_never_starts_or_opens_anything(opened):
    companion.notify_browser({"type": "stop"})
    assert companion._shared is None
    assert not companion.is_browser_connected()
    assert opened == []


def test_notify_browser_reaches_only_a_connected_page(opened):
    shared = companion.get_server()
    companion.notify_browser({"n": 1})    # nobody is listening, so it's lost
    with event_stream(shared) as stream:
        assert companion.is_browser_connected()
        companion.notify_browser({"n": 2})
        assert read_message(stream) == {"n": 2}
    assert opened == []


def test_notify_browser_cancels_a_waiting_line(opened):
    companion.send_to_browser({"n": 1})
    companion.notify_browser({"type": "stop"})
    with event_stream(companion.get_server()) as stream:
        companion.send_to_browser({"n": 2})
        assert read_message(stream) == {"n": 2}
