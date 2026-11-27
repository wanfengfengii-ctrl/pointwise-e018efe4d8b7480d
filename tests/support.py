import json
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from dispatch.service import serve_office
from press.service import PressHandler, serve_press
from protocol import canonical, connect, json_request


_SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def sample(name):
    return json.loads((_SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def batch(action="issue"):
    data = sample("day")
    data["action"] = action
    if action == "preview":
        del data["release_id"]
    return data


def operation(name, task, paper=None, *, release=None, release_id="day-1"):
    body = {"operation": name, "task_id": task, "paper_id": paper}
    if release is None:
        body["release_id"] = release_id
    else:
        body["release"] = release
    return body


def collection(name="take-1", tasks=("A", "B"), release_id="day-1"):
    return {"collection_id": name, "class_id": "morning",
            "tasks": [{"release_id": release_id, "task_id": task} for task in tasks]}


def facts(path, query):
    with connect(path, readonly=True) as database:
        return [tuple(row) for row in database.execute(query)]


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print("POINTWISE_SCENARIO " + canonical({
        "case_id": case_id,
        "input": inputs,
        "expected": expected,
        "actual": actual,
        "downstream_expected": downstream_expected,
        "downstream_actual": downstream_actual,
        "code_paths": code_paths,
        "oracle": oracle,
    }))


class DropAfterCommitHandler(PressHandler):
    def send_json(self, status, value):
        if (self.command == "POST" and status == 200
                and value.get("operation") == self.server.drop_operation):
            self.server.drop_operation = None
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        super().send_json(status, value)


class Running:
    def __init__(self, server):
        self.server = server
        self.port = server.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()


class Room:
    def __enter__(self):
        self.temp = TemporaryDirectory(prefix="yuqiao-")
        root = Path(self.temp.name)
        self.office_db = root / "office.sqlite"
        self.press_db = root / "press.sqlite"
        self.press_port = 0
        self.press = None
        self.office = None
        try:
            self.start_press()
            self.start_office()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.stop_office()
        finally:
            try:
                self.stop_press()
            finally:
                self.temp.cleanup()

    def start_press(self, drop_operation=None):
        handler = DropAfterCommitHandler if drop_operation is not None else PressHandler
        server = serve_press(self.press_db, self.press_port, handler=handler)
        if drop_operation is not None:
            server.drop_operation = drop_operation
        self.press = Running(server)
        self.press_port = self.press.port

    def stop_press(self):
        if self.press is not None:
            self.press.close()
            self.press = None

    def start_office(self, press_url=None):
        endpoint = press_url if press_url is not None else f"http://127.0.0.1:{self.press_port}"
        self.office = Running(serve_office(self.office_db, self.press_db, endpoint, port=0))

    def stop_office(self):
        if self.office is not None:
            self.office.close()
            self.office = None

    def office_request(self, path, body=None):
        return json_request(self.office.url, path, body)

    def press_request(self, path, body=None):
        return json_request(self.press.url, path, body)
