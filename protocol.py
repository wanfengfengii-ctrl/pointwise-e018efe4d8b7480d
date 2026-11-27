import json
import re
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class Problem(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code

    def to_wire(self):
        return {"error": self.code, "message": str(self)}


def invalid(message):
    return Problem(400, "invalid_input", message)


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")


def identifier(value, label):
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise invalid(f"{label} must be a valid identifier")
    return value


def fields(value, required, optional=()):
    if not isinstance(value, dict):
        raise invalid("expected a JSON object")
    missing = set(required) - value.keys()
    extra = value.keys() - (set(required) | set(optional))
    if missing:
        raise invalid(f"missing fields {', '.join(sorted(missing))}")
    if extra:
        raise invalid(f"unexpected fields {', '.join(sorted(extra))}")
    return value


def array(value, label):
    if not isinstance(value, list):
        raise invalid(f"{label} must be an array")
    return value


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key}")
        result[key] = value
    return result


@contextmanager
def connect(path, *, readonly=False):
    target = Path(path).resolve().as_uri() + "?mode=ro" if readonly else path
    database = sqlite3.connect(target, uri=readonly, timeout=5, isolation_level=None)
    database.row_factory = sqlite3.Row
    try:
        database.execute("PRAGMA foreign_keys = ON")
        yield database
    finally:
        database.close()


@contextmanager
def transaction(database, *, write=False):
    database.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        database.commit()
    except BaseException:
        database.rollback()
        raise


class LoopbackServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, port, handler, database_path):
        self.database_path = Path(database_path)
        super().__init__(("127.0.0.1", port), handler)


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def _handle(self, method):
        try:
            path = urlsplit(self.path).path
            route = path.removeprefix("/").split("/")
            body = self._read_json() if method == "POST" else None
            status, result = self.route(method, route, body)
        except Problem as problem:
            status, result = problem.status, problem.to_wire()
        self.send_json(status, result)

    def _read_json(self):
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 < size <= 4 * 1024 * 1024:
                raise ValueError("invalid body size")
            return json.loads(self.rfile.read(size), object_pairs_hook=_unique_object)
        except (ValueError, RecursionError) as error:
            raise invalid("expected a valid JSON request body") from error

    def send_json(self, status, value):
        encoded = canonical(value).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            # The request may already have committed when the peer disconnects.
            self.close_connection = True


def json_request(base_url, path, body=None, *, timeout=3):
    payload = None if body is None else canonical(body).encode("utf-8")
    request = Request(base_url + path, data=payload, headers={"Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}))
    try:
        response = opener.open(request, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        return response.code, json.load(response)
