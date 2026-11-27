import socket
from contextlib import contextmanager
from http.client import HTTPException, RemoteDisconnected
from threading import Lock
from unittest import TestCase
from urllib.parse import urlsplit

from protocol import JsonHandler, LoopbackServer, canonical, invalid, json_request
from tests.support import Room, Running, batch, collection, operation


class RelayHandler(JsonHandler):
    def route(self, method, route, body):
        path = urlsplit(self.path).path
        relay = self.server.relay
        if relay.is_blocked(method, path):
            return 503, {"error": "relay_blocked"}
        if method == "POST" and not isinstance(body, dict):
            raise invalid("relay expects a JSON object")
        try:
            return json_request(relay.upstream, path, body)
        except (OSError, HTTPException, ValueError):
            return 503, {"error": "relay_unavailable"}

    def send_json(self, status, value):
        if status == 200 and self.server.relay.consume_drop(self.command, urlsplit(self.path).path):
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        super().send_json(status, value)


class Relay:
    def __init__(self, upstream):
        self.upstream = upstream
        self._lock = Lock()
        self._blocked = None
        self._drop = None

    def __enter__(self):
        server = LoopbackServer(0, RelayHandler, ".")
        server.relay = self
        self._running = Running(server)
        self.url = self._running.url
        return self

    def __exit__(self, exc_type, exc, tb):
        self._running.close()

    def drop_next(self, method, path):
        with self._lock:
            self._drop = (method, path)

    def consume_drop(self, method, path):
        with self._lock:
            if self._drop != (method, path):
                return False
            self._drop = None
            return True

    @contextmanager
    def block(self, method=None, path=None):
        with self._lock:
            previous = self._blocked
            self._blocked = (method, path)
        try:
            yield
        finally:
            with self._lock:
                self._blocked = previous

    def is_blocked(self, method, path):
        with self._lock:
            return self._blocked in ((None, None), (method, path))


def smoke():
    check = TestCase()
    with Room() as room:
        status, release = room.office_request("/releases", batch())
        check.assertEqual(status, 200)
        status, a = room.press_request("/impressions", operation("a", "A", release=release))
        check.assertEqual(status, 200)
        status, b = room.press_request("/impressions", operation("b", "B"))
        check.assertEqual(status, 200)
        with Relay(room.press.url) as press_link:
            room.stop_office()
            room.start_office(press_url=press_link.url)
            with press_link.block("GET", "/impressions/a"):
                check.assertEqual(room.office_request("/collections", collection()),
                                  (202, {"status": "pending", "pending": collection(tasks=("A",))["tasks"]}))
            check.assertEqual(room.office_request("/collections/take-1")[0], 404)
            with Relay(room.office.url) as office_link:
                office_link.drop_next("POST", "/collections")
                with check.assertRaises(RemoteDisconnected):
                    json_request(office_link.url, "/collections", collection())
            room.stop_press()
            status, archive = room.office_request("/collections/take-1")
            check.assertEqual(status, 200)
            check.assertEqual([item["product_id"] for item in archive["items"]],
                              [a["product_id"], b["product_id"]])
            check.assertEqual(room.office_request("/collections", collection()), (200, archive))
    print(canonical(archive))


if __name__ == "__main__":
    smoke()
