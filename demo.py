import json

from tests.support import Room, batch, collection, operation


def require_status(response, expected):
    status, result = response
    if status != expected:
        raise RuntimeError(f"expected HTTP {expected}, received {status} with {result}")
    return result


def main():
    with Room() as room:
        preview = require_status(room.office_request("/releases", batch("preview")), 200)
        release = require_status(room.office_request("/releases", batch()), 200)
        room.stop_office()
        denied = require_status(room.press_request("/impressions", operation("a", "A", "p", release=release)), 409)
        a = require_status(room.press_request("/impressions", operation("a", "A")), 200)
        b = require_status(room.press_request("/impressions", operation("b", "B")), 200)
        room.start_office()
        archive = require_status(room.office_request("/collections", collection()), 200)
        original = require_status(room.office_request("/collections/take-1"), 200)
        expected = [("A", "q", a["product_id"]), ("B", "p", b["product_id"])]
        actual = [(item["task_id"], item["paper_id"], item["product_id"]) for item in archive["items"]]
        if preview["candidates"] != {"A": ["p", "q"], "B": ["p"]} or denied["error"] != "choice_strands_batch":
            raise RuntimeError("unexpected preview or specified-paper decision")
        if actual != expected or original != archive:
            raise RuntimeError("collection differs from the actual impressions")
        print(json.dumps({"candidates": preview["candidates"], "denied": denied["error"],
                          "impressions": [a, b], "collection": archive}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
