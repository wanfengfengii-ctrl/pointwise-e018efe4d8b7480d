import argparse
import json
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit

from dispatch.preview import build_batch_preview
from dispatch.release_payload import encode_release
from dispatch.releases import ensure_release_schema, get_release, issue_release
from handover.archive import ensure_archive_schema
from handover.bags import confirm as confirm_bag_return
from handover.bags import decide as decide_bag
from handover.bags import ensure_bag_archive_schema, lookup_decision
from handover.collections import confirm_collection
from handover.lookup import lookup_collection
from paper.availability import describe_availability
from paper.fronts import ensure_sheet_schema, register_sheet
from paper.history import read_sheet_origin
from press.bags import parse_decision_request
from press.receipts import locate_receipt_operation
from proof.editions import ensure_revision_schema, get_current_revision, get_revision, import_revision
from proof.previews import build_proof_preview
from protocol import JsonHandler, LoopbackServer, Problem, connect, fields, identifier, invalid, json_request, transaction


_SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "materials.json"


def initialize_office(database_path):
    with connect(database_path) as database:
        ensure_revision_schema(database)
        ensure_sheet_schema(database)
        ensure_release_schema(database)
        ensure_archive_schema(database)
        ensure_bag_archive_schema(database)
        database.execute("CREATE TABLE IF NOT EXISTS office_seeds (name TEXT PRIMARY KEY)")
        with transaction(database, write=True):
            if database.execute("SELECT 1 FROM office_seeds WHERE name = ?", ("day-v1",)).fetchone():
                return
            sample = json.loads(_SAMPLE.read_text(encoding="utf-8"))
            for proof in sample["proofs"]:
                import_revision(database, proof)
            for paper in sample["papers"]:
                register_sheet(database, paper)
            database.execute("INSERT INTO office_seeds VALUES (?)", ("day-v1",))


def _paper_view(database, paper_id):
    origin = read_sheet_origin(database, paper_id)
    return {**origin.to_wire(), **describe_availability(origin.sheet).to_wire()}


def _exchange(url, path, body=None, timeout=1):
    try:
        return json_request(url, path, body, timeout=timeout)
    except (OSError, HTTPException, ValueError):
        return None


class OfficeHandler(JsonHandler):
    def route(self, method, route, body):
        with connect(self.server.database_path) as database:
            if method == "GET":
                return 200, self._lookup(database, route)
            if route == ["releases"]:
                return 200, self._release(database, body)
            if route == ["collections"]:
                result = confirm_collection(database, body, self._press_receipt)
                return result.http_status, result.payload
            if route == ["bag-decisions"]:
                return self._decide(database, body)
            if (len(route) == 3 and route[0] == "bag-decisions"
                    and route[2] == "confirm-return"):
                decision_id = identifier(route[1], "decision_id")
                if not isinstance(body, dict) or body:
                    raise invalid("expected an empty JSON object")
                return confirm_bag_return(database, decision_id, self._press_decision,
                                          self._press_bag, self._press_confirm)
            if route == ["proofs"]:
                with transaction(database, write=True):
                    revision = import_revision(database, body)
                return 200, build_proof_preview(revision).to_wire()
            if route == ["papers"]:
                with transaction(database, write=True):
                    sheet = register_sheet(database, body)
                    view = _paper_view(database, sheet.paper_id)
                return 200, view
        raise Problem(404, "route_not_found", "unknown office route")

    def _lookup(self, database, route):
        match route:
            case ["proofs", "current", edition]:
                revision = get_current_revision(database, identifier(edition, "edition"))
                return build_proof_preview(revision).to_wire()
            case ["proofs", revision_id]:
                revision = get_revision(database, identifier(revision_id, "revision"))
                return build_proof_preview(revision).to_wire()
            case ["papers", paper_id]:
                return _paper_view(database, identifier(paper_id, "paper_id"))
            case ["releases", release_id]:
                snapshot = get_release(database, identifier(release_id, "release_id"))
                return encode_release(snapshot)
            case ["collections", collection_id]:
                return lookup_collection(database, identifier(collection_id, "collection_id"))
            case ["bag-decisions", decision_id]:
                return lookup_decision(database, identifier(decision_id, "decision_id"))
        raise Problem(404, "route_not_found", "unknown office route")

    def _release(self, database, body):
        fields(body, ("action", "class_id", "tasks", "paper_ids"), ("release_id", "delivery"))
        action = body["action"]
        delivery = body.get("delivery", "direct")
        if delivery not in ("direct", "bag"):
            raise invalid("delivery must be direct or bag")
        batch = {name: body[name] for name in ("class_id", "tasks", "paper_ids")}
        if action == "preview" and "release_id" not in body:
            with transaction(database):
                return build_batch_preview(database, batch).to_wire()
        if action == "issue" and "release_id" in body:
            with transaction(database, write=True):
                return encode_release(issue_release(database, body["release_id"], batch, delivery))
        raise invalid("preview takes no release_id and issue requires one")

    def _decide(self, database, body):
        # Validate the full request shape before exchanging anything with the press,
        # so malformed input is a 400 even while the site is stopped.
        fields(body, ("decision_id", "bag_id", "class_id", "accepted", "returned"))
        parse_decision_request(body)
        return decide_bag(database, body, self._press_bag, self._press_decide)

    def _press_bag(self, bag_id):
        answer = _exchange(self.server.press_url, f"/bags/{bag_id}")
        if answer is None:
            return None
        status, bag = answer
        if status == 404:
            raise Problem(404, "bag_not_found", "unknown bag")
        if status != 200 or not isinstance(bag, dict):
            return None
        return bag

    def _press_decision(self, decision_id):
        answer = _exchange(self.server.press_url, f"/bag-decisions/{decision_id}")
        if answer is None:
            return None
        status, payload = answer
        if status == 404:
            raise Problem(404, "decision_not_found", f"unknown bag decision {decision_id}")
        if status != 200 or not isinstance(payload, dict):
            return None
        return payload

    def _press_receipt(self, release_id, task_id):
        operation = locate_receipt_operation(self.server.press_database_path, release_id, task_id)
        if operation is None:
            return None
        answer = _exchange(self.server.press_url, f"/impressions/{operation}")
        if answer is None:
            return None
        status, receipt = answer
        if status != 200 or not isinstance(receipt, dict) or receipt.get("operation") != operation:
            return None
        return receipt

    def _press_decide(self, body):
        answer = _exchange(self.server.press_url, "/bag-decisions", body, timeout=3)
        if answer is None:
            return None
        status, payload = answer
        if status >= 500:
            return None
        if status != 200:
            error = payload.get("error") if isinstance(payload, dict) else None
            message = payload.get("message") if isinstance(payload, dict) else None
            raise Problem(status, error or "press_decision_failed",
                          message or "the press did not record the bag decision")
        if not isinstance(payload, dict):
            raise Problem(502, "press_decision_failed",
                          "the press returned an unusable bag decision")
        return payload

    def _press_confirm(self, decision_id):
        answer = _exchange(self.server.press_url, f"/bag-decisions/{decision_id}/confirm-return", {})
        if answer is None:
            return None
        status, payload = answer
        if status >= 500:
            return None
        if status != 200:
            error = payload.get("error") if isinstance(payload, dict) else None
            message = payload.get("message") if isinstance(payload, dict) else None
            raise Problem(status, error or "press_confirm_failed",
                          message or "the press did not confirm the return")
        if not isinstance(payload, dict):
            raise Problem(502, "press_confirm_failed",
                          "the press returned an unusable confirmation")
        return payload


def serve_office(database_path, press_database_path, press_url, port=8110):
    parsed = urlsplit(press_url)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
            or parsed.port is None or parsed.username is not None or parsed.password is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("press URL must be http://127.0.0.1:PORT")
    initialize_office(database_path)
    server = LoopbackServer(port, OfficeHandler, database_path)
    server.press_database_path = Path(press_database_path)
    server.press_url = press_url.rstrip("/")
    return server


def main():
    parser = argparse.ArgumentParser(description="Run the community print office")
    parser.add_argument("--db", default="office.sqlite")
    parser.add_argument("--press-db", default="press.sqlite")
    parser.add_argument("--press-url", default="http://127.0.0.1:8111")
    parser.add_argument("--port", type=int, default=8110)
    args = parser.parse_args()
    with serve_office(args.db, args.press_db, args.press_url, args.port) as server:
        print(f"Office listening on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
