import argparse

from dispatch.release_payload import decode_release
from press.impressions import commit_impression, ensure_impression_schema
from press.intake import ensure_intake_schema, receive_release
from press.operations import normalize_operation
from press.receipts import Receipt, get_receipt
from protocol import JsonHandler, LoopbackServer, Problem, connect, identifier, transaction


def initialize_press(database_path):
    with connect(database_path) as database:
        ensure_intake_schema(database)
        ensure_impression_schema(database)


class PressHandler(JsonHandler):
    def route(self, method, route, body):
        if method == "POST" and route == ["impressions"]:
            snapshot = None
            if isinstance(body, dict) and "release" in body:
                snapshot = decode_release(body["release"])
            operation = normalize_operation(body, snapshot.release_id if snapshot else None)
            with connect(self.server.database_path) as database:
                if snapshot is not None:
                    with transaction(database, write=True):
                        receive_release(database, snapshot)
                result = commit_impression(database, operation)
            return 200, Receipt.from_impression(result).to_wire()
        if method == "GET" and len(route) == 2 and route[0] == "impressions":
            operation_id = identifier(route[1], "operation")
            with connect(self.server.database_path) as database:
                receipt = get_receipt(database, operation_id)
            if receipt is None:
                raise Problem(404, "impression_not_found", f"no committed impression for {operation_id}")
            return 200, receipt.to_wire()
        raise Problem(404, "route_not_found", "unknown press route")


def serve_press(database_path, port=8111, handler=PressHandler):
    initialize_press(database_path)
    return LoopbackServer(port, handler, database_path)


def main():
    parser = argparse.ArgumentParser(description="Run the community print press")
    parser.add_argument("--db", default="press.sqlite")
    parser.add_argument("--port", type=int, default=8111)
    args = parser.parse_args()
    with serve_press(args.db, args.port) as server:
        print(f"Press listening on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
