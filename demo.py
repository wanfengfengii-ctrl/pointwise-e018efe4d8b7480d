import json

from tests.support import Room, batch, operation


def require_status(response, expected):
    status, result = response
    if status != expected:
        raise RuntimeError(f"expected HTTP {expected}, received {status} with {result}")
    return result


def bag_batch():
    request = dict(batch())
    request["delivery"] = "bag"
    return request


def seal(room, bag_id, product_ids):
    return require_status(room.press_request("/bags", {
        "bag_id": bag_id, "release_id": "day-1", "product_ids": product_ids}), 200)


def decide(room, body, expected=200):
    return require_status(room.office_request("/bag-decisions", body), expected)


def main():
    with Room() as room:
        preview = require_status(room.office_request("/releases", batch("preview")), 200)
        release = require_status(room.office_request("/releases", bag_batch()), 200)
        if release.get("delivery") != "bag":
            raise RuntimeError("bag batch did not fix its delivery mode")

        # Bag sealing works while the print office is stopped.
        room.stop_office()
        a = require_status(room.press_request("/impressions", operation("A1", "A", release=release)), 200)
        b = require_status(room.press_request("/impressions", operation("B1", "B")), 200)
        s1 = seal(room, "S1", [a["product_id"], b["product_id"]])
        if seal(room, "S1", [b["product_id"], a["product_id"]]) != s1:
            raise RuntimeError("resealing the same bag changed its receipts")
        if room.press_request("/bags", {"bag_id": "S2-early", "release_id": "day-1",
                                        "product_ids": [b["product_id"]]})[0] != 409:
            raise RuntimeError("a product entered two open bags at once")

        # Mixed decision on the original bag: A is accepted, B is returned.
        room.start_office()
        decision_body = {"decision_id": "D1", "class_id": "morning", "bag_id": "S1",
                         "accepted": [a["product_id"]], "returned": [b["product_id"]]}
        decided = decide(room, decision_body)
        if [(item["product_id"], item["outcome"]) for item in decided["items"]] != [
                (a["product_id"], "accepted"), (b["product_id"], "returned")]:
            raise RuntimeError("mixed decision did not keep both outcomes")
        if require_status(room.office_request("/bag-decisions/D1"), 200) != decided:
            raise RuntimeError("the archived decision is not readable by number")

        # B cannot enter a new bag until the site confirms the returned outcome.
        if room.press_request("/bags", {"bag_id": "S2-late", "release_id": "day-1",
                                        "product_ids": [b["product_id"]]})[0] != 409:
            raise RuntimeError("a returned product moved before the site confirmed it")
        confirmed = require_status(
            room.office_request("/bag-decisions/D1/confirm-return", {}), 200)
        if confirmed["returned"] != [b["product_id"]]:
            raise RuntimeError("return confirmation did not name the returned product")

        s2 = seal(room, "S2", [b["product_id"]])
        d2 = decide(room, {"decision_id": "D2", "class_id": "morning", "bag_id": "S2",
                           "accepted": [b["product_id"]], "returned": []})

        # A late replay of the first decision must not release B from S2.
        decide(room, decision_body)
        require_status(room.office_request("/bag-decisions/D1/confirm-return", {}), 200)
        held = require_status(room.press_request("/bags/S2"), 200)
        if [item["product_id"] for item in held["items"]] != [b["product_id"]]:
            raise RuntimeError("a late replay released a product already in a new bag")
        if room.press_request("/bags", {"bag_id": "S3", "release_id": "day-1",
                                        "product_ids": [a["product_id"]]})[0] != 409:
            raise RuntimeError("an accepted product was resealed")
        if room.office_request("/collections", {"collection_id": "take-1", "class_id": "morning",
                                                "tasks": [{"release_id": "day-1", "task_id": "A"}]})[0] != 409:
            raise RuntimeError("a bag batch bypassed into direct collection")

        # Restart both sides: the archived decisions still resolve by number and
        # keep original paper plus fixed front/back revisions, and the second bag
        # is still intact.
        room.stop_press()
        room.stop_office()
        room.start_office()
        one = require_status(room.office_request("/bag-decisions/D1"), 200)
        two = require_status(room.office_request("/bag-decisions/D2"), 200)
        room.start_press()
        held = require_status(room.press_request("/bags/S2"), 200)
        if [item["product_id"] for item in held["items"]] != [b["product_id"]]:
            raise RuntimeError("the second bag changed across a restart")

        summary = {
            "candidates": preview["candidates"],
            "delivery": release["delivery"],
            "bag_S1": s1,
            "decision_D1": decided,
            "confirm_D1": confirmed,
            "bag_S2": s2,
            "decision_D2": d2,
            "replay_D1": one,
            "replay_D2": two,
        }
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
