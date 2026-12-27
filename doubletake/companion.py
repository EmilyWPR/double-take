"""A small local web server, so a browser tab can play YouTube lines for Anki.

Pages connect to /events and receive messages as Server-Sent Events. Only this
computer can reach the server, and every request needs the secret token.
Nothing here may use mw or open anything at import time (tests run without Anki).
"""
import json
import queue
import secrets
import select
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .media import PAD

HOST = "127.0.0.1"
KEEP_ALIVE = 15      # seconds between keep-alives on an event stream
PENDING_TTL = 30     # seconds a message waits for a page to connect
OPEN_GRACE = 10      # seconds a newly opened tab gets to connect

WEB_DIR = Path(__file__).parent / "web"
STATIC_FILES = {     # the only files the server will ever send
    "companion.html": "text/html; charset=utf-8",
    "youtube.js": "application/javascript; charset=utf-8",
}


def play_message(video_id: str, start: float, end: float, title: str = "") -> dict:
    """The message that makes the browser page play one line. Times are in seconds."""
    return {"type": "play", "videoId": video_id, "start": start, "end": end,
            "pad": PAD, "title": title}


class _Client:
    """One open event stream."""

    def __init__(self, connection: socket.socket) -> None:
        self.connection = connection
        self.messages: queue.SimpleQueue[str | None] = queue.SimpleQueue()  # None: stop

    def is_closed(self) -> bool:
        """True if the page went away. Writing can't tell us: the first write after a
        tab closes usually still succeeds."""
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False   # on Windows, True lets other programs share the port

    def __init__(self, companion: "CompanionServer", token: str) -> None:
        self.companion = companion
        self.token = token
        super().__init__((HOST, 0), _Handler)

    def server_bind(self) -> None:
        # Skip HTTPServer's own version, which does a DNS lookup that can be slow
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address) -> None:
        # A page that closes mid-request is normal. Printing it would make Anki
        # show an error window.
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    server: _HTTPServer
    timeout = 30   # seconds; don't let a silent connection hold its thread forever

    def parse_request(self) -> bool:
        """Check every request here, before any route or method is looked at."""
        if not super().parse_request():
            return False
        if not self.is_allowed():
            self.send_error(403)
            return False
        return True

    def is_allowed(self) -> bool:
        # Checking Host stops other websites from reaching us through DNS rebinding
        if self.headers.get("Host") != f"{HOST}:{self.server.server_port}":
            return False
        try:
            token = parse_qs(urlsplit(self.path).query).get("t", [""])[0]
        except ValueError:
            return False
        return secrets.compare_digest(token.encode(), self.server.token.encode())

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/":
            self.send_static("companion.html")
        elif path == "/events":
            self.stream_events()
        elif path.startswith("/static/"):
            self.send_static(path.removeprefix("/static/"))
        else:
            self.send_error(404)

    def send_static(self, name: str) -> None:
        content_type = STATIC_FILES.get(name)
        if content_type is None:
            self.send_error(404)
            return
        try:
            body = (WEB_DIR / name).read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def stream_events(self) -> None:
        companion = self.server.companion
        client = _Client(self.connection)
        if not companion._add_client(client, self.server):
            self.send_error(503)   # the server is stopping
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            last_write = time.monotonic()
            while True:
                try:
                    message = client.messages.get(timeout=1)
                except queue.Empty:
                    if client.is_closed():
                        return
                    if time.monotonic() - last_write < KEEP_ALIVE:
                        continue
                    self.wfile.write(b": keep-alive\n\n")
                else:
                    if message is None:
                        return
                    self.wfile.write(f"data: {message}\n\n".encode())
                last_write = time.monotonic()
        except OSError:
            pass   # the page closed while we were writing
        finally:
            companion._remove_client(client)

    def log_message(self, format: str, *args) -> None:
        pass   # the default prints every request to stderr


class CompanionServer:
    def __init__(self) -> None:
        self._lock = threading.Lock()   # guards everything below
        self._server: _HTTPServer | None = None
        self._clients: list[_Client] = []
        self._pending: tuple[str, float] | None = None   # (message, when it was sent)
        self.last_connected: float | None = None         # time.monotonic() of the newest page

    def start(self) -> None:
        with self._lock:
            if self._server:
                return
            self._server = _HTTPServer(self, secrets.token_urlsafe(16))
            threading.Thread(target=self._server.serve_forever, args=(0.1,), daemon=True,
                             name="doubletake-companion").start()

    def stop(self) -> None:
        with self._lock:
            server, self._server = self._server, None
            clients, self._clients = self._clients, []
            self._pending = None
        for client in clients:
            client.messages.put(None)
        if server:
            server.shutdown()
            server.server_close()

    @property
    def url(self) -> str:
        with self._lock:
            if not self._server:
                raise RuntimeError("The companion server isn't running")
            return f"http://{HOST}:{self._server.server_port}/?t={self._server.token}"

    @property
    def connected_count(self) -> int:
        with self._lock:
            self._drop_closed()
            return len(self._clients)

    def send(self, message: dict, keep: bool = True) -> bool:
        """Send to every connected page. With none, keep the message for the next page
        (unless keep is False) and return False. Any older waiting message is dropped."""
        data = json.dumps(message)
        with self._lock:
            self._drop_closed()
            for client in self._clients:
                client.messages.put(data)
            waiting = keep and not self._clients
            self._pending = (data, time.monotonic()) if waiting else None
            return bool(self._clients)

    def _drop_closed(self) -> None:
        """Forget pages that went away. Call with the lock held."""
        self._clients = [c for c in self._clients if not c.is_closed()]

    # ---------- Called by request threads ----------

    def _add_client(self, client: _Client, server: _HTTPServer) -> bool:
        with self._lock:
            if server is not self._server:
                return False
            self._clients.append(client)
            self.last_connected = time.monotonic()
            if self._pending:
                data, sent_at = self._pending
                self._pending = None
                if time.monotonic() - sent_at <= PENDING_TTL:
                    client.messages.put(data)
            return True

    def _remove_client(self, client: _Client) -> None:
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)


# ---------- The one server the add-on shares ----------

_shared: CompanionServer | None = None
_opened_at: float | None = None   # when we last opened a browser tab


def get_server() -> CompanionServer:
    global _shared
    if _shared is None:
        _shared = CompanionServer()
    _shared.start()
    return _shared


def send_to_browser(message: dict) -> None:
    """Send a message to the browser tab, opening one if needed. Call on the main thread."""
    server = get_server()
    if not server.send(message):
        _open_tab(server)   # it gets the message when it connects


def open_browser_player() -> None:
    """Open the browser tab, unless one is already connected. Call on the main thread."""
    server = get_server()
    if not server.connected_count:
        _open_tab(server)


def notify_browser(message: dict) -> None:
    """Send a message only if a tab is connected: never opens one or starts the server.

    A line still waiting for a tab to load is dropped, so a "stop" also cancels it.
    """
    if _shared:
        _shared.send(message, keep=False)


def is_browser_connected() -> bool:
    return _shared is not None and _shared.connected_count > 0


def _open_tab(server: CompanionServer) -> None:
    global _opened_at
    now = time.monotonic()
    if _opened_at is not None and now - _opened_at < OPEN_GRACE:
        still_loading = server.last_connected is None or server.last_connected < _opened_at
        if still_loading:
            return
    from aqt.utils import openLink   # imported here so tests don't need Anki
    _opened_at = now
    openLink(server.url)


def shutdown() -> None:
    global _shared, _opened_at
    if _shared:
        _shared.stop()
    _shared = _opened_at = None
