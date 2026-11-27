import unittest
from http.client import RemoteDisconnected
from pathlib import Path

from press.service import serve_press
from protocol import json_request
from tests.support import Room, Running, batch, collection, facts, operation, scenario


class HandoverTests(unittest.TestCase):
    def setUp(self):
        self.room = self.enterContext(Room())

    def issue(self, request=None):
        status, snapshot = self.room.office_request("/releases", request if request is not None else batch())
        self.assertEqual(status, 200, snapshot)
        return snapshot

    def press(self, body):
        status, receipt = self.room.press_request("/impressions", body)
        self.assertEqual(status, 200, receipt)
        return receipt

    def test_v7_archived_source_after_new_revision_and_repeat_seed(self):
        snapshot = self.issue()
        a = self.press(operation("a", "A", release=snapshot))
        b = self.press(operation("b", "B"))
        self.assertEqual((a["paper_id"], b["paper_id"]), ("q", "p"))
        status, old = self.room.office_request("/collections", collection())
        self.assertEqual(status, 200)
        expected = [["A", "q", "front-1", "back-1", "copy-a"],
                    ["B", "p", "front-1", "back-1", "copy-b"]]

        def lineage(result):
            return [[item["task_id"], item["paper_id"], item["paper_origin"]["front_revision"],
                     item["back_revision"], item["product_id"]] for item in result["items"]]

        self.assertEqual(lineage(old), expected)
        new_back = {"edition": "reading-back", "revision": "back-2", "size": [3, 2],
                    "direction": 0, "zones": {"a": [[1, 0]], "b": [[1, 0]]}}
        new_front = {"edition": "reading-front", "revision": "front-2", "size": [3, 2],
                     "direction": 0, "zones": {"title": [[2, 0]]}}
        for proof in (new_front, new_back):
            self.assertEqual(self.room.office_request("/proofs", proof)[0], 200)
        paper = {"paper_id": "user-paper", "front_revision": "front-2", "size": [3, 2],
                 "direction": 0, "available": [[1, 0]]}
        self.assertEqual(self.room.office_request("/papers", paper)[0], 200)
        self.room.stop_office()
        self.room.stop_press()
        self.room.start_office()
        self.assertEqual(self.room.office_request("/proofs/current/reading-back"), (200, new_back))
        self.assertEqual(self.room.office_request("/proofs/current/reading-front"), (200, new_front))
        self.assertEqual(self.room.office_request("/papers/user-paper")[1]["front_revision"], "front-2")
        self.assertEqual(self.room.office_request("/releases/day-1"), (200, snapshot))
        status, archived = self.room.office_request("/collections/take-1")
        self.assertEqual((status, archived), (200, old))
        self.assertEqual(self.room.office_request("/collections", collection(tasks=("B", "A"))), (200, old))
        self.assertEqual(self.room.office_request("/collections", collection(tasks=("A",)))[0], 409)
        self.room.start_press()
        self.assertEqual(self.room.press_request("/impressions/a"), (200, a))
        self.assertEqual(self.room.press_request("/impressions/b"), (200, b))
        self.assertEqual(facts(self.room.press_db, "SELECT COUNT(*) FROM impressions"), [(2,)])
        self.assertEqual(facts(self.room.office_db, "SELECT COUNT(*) FROM collections"), [(1,)])
        count = facts(self.room.office_db, "SELECT COUNT(*) FROM collection_items")[0][0]
        self.assertEqual(count, 2)
        scenario("v7", {"first_release": snapshot["release_id"], "new_proof": new_back}, expected, lineage(archived),
                 2, count, ["proof/editions.py", "dispatch/service.py", "handover/archive.py", "handover/lookup.py"],
                 "归档保留第一班两笔实际用纸及其 front-1、back-1，重复领取不增加计数。")

    def test_v8_lost_response_then_actual_receipt_and_collection(self):
        snapshot = self.issue()
        self.assertEqual(self.room.office_request("/collections", collection())[0], 202)
        self.room.stop_office()
        self.room.stop_press()
        self.room.start_press(drop_operation="a")
        lost = operation("a", "A", release=snapshot)
        with self.assertRaises(RemoteDisconnected):
            self.room.press_request("/impressions", lost)
        self.room.stop_press()
        self.room.start_office()

        self.assertEqual(facts(self.room.press_db, "SELECT task_id, paper_id, product_id FROM impressions"),
                         [("A", "q", "copy-a")])
        status, pending = self.room.office_request("/collections", collection())
        self.assertEqual(status, 202)
        self.assertEqual(pending, {"status": "pending", "pending": collection()["tasks"]})
        self.assertEqual(self.room.office_request("/collections/take-1")[0], 404)
        self.assertEqual(facts(self.room.office_db, "SELECT COUNT(*) FROM collection_items"), [(0,)])
        self.room.start_press()
        status, recovered = self.room.press_request("/impressions/a")
        self.assertEqual(status, 200)
        self.assertEqual(self.press(operation("a", "A")), recovered)
        status, error = self.room.press_request("/impressions", operation("a", "A", "q"))
        self.assertEqual((status, error["error"]), (409, "operation_conflict"))
        status, partial = self.room.office_request("/collections", collection())
        self.assertEqual(status, 202)
        self.assertEqual(partial["pending"], collection(tasks=("B",))["tasks"])
        self.assertEqual(facts(self.room.office_db, "SELECT COUNT(*) FROM collections"), [(0,)])
        b = self.press(operation("b", "B"))

        status, archive = self.room.office_request("/collections", collection())
        self.assertEqual(status, 200)
        expected = [["A", "q", "copy-a"], ["B", "p", "copy-b"]]
        items = [[item["task_id"], item["paper_id"], item["product_id"]] for item in archive["items"]]
        self.assertEqual(items, expected)
        self.assertEqual([item["product_id"] for item in archive["items"]], [recovered["product_id"], b["product_id"]])
        self.assertEqual(self.room.office_request("/collections/take-1"), (200, archive))
        self.assertEqual(self.room.office_request("/collections", collection()), (200, archive))
        status, error = self.room.office_request("/collections", collection("duplicate"))
        self.assertEqual((status, error["error"]), (409, "product_already_collected"))
        self.assertEqual(facts(self.room.office_db, "SELECT COUNT(*) FROM collection_items"), [(2,)])
        scenario("v8", {"release": snapshot["release_id"], "lost_operation": "a", "tasks": collection()["tasks"]},
                 "pending", pending["status"], expected, items,
                 ["press/impressions.py", "press/receipts.py", "handover/reconcile.py", "handover/collections.py"],
                 "提交后断连接时无法从停开的现场取证。重开后对照原回执确认 A 用 q、B 用 p，再归档实际成品。")

    def test_v8_wrong_origin_from_real_receipt_cannot_be_collected(self):
        snapshot = self.issue()
        actual = self.press(operation("same-op", "A", release=snapshot))
        alternate = batch()
        alternate["release_id"] = "other-release"
        alternate["class_id"] = "other-class"
        other_snapshot = self.issue(alternate)
        other = Running(serve_press(Path(self.room.temp.name) / "other.sqlite", port=0))
        self.addCleanup(other.close)
        status, other_receipt = json_request(other.url, "/impressions", operation("same-op", "A", release=other_snapshot))
        self.assertEqual(status, 200)
        self.assertEqual(other_receipt["operation"], actual["operation"])
        self.assertNotEqual(other_receipt["release_id"], actual["release_id"])
        self.room.stop_office()
        self.room.start_office(press_url=other.url)
        request = collection(tasks=("A",))
        self.assertEqual(self.room.office_request("/collections", request),
                         (202, {"status": "pending", "pending": request["tasks"]}))
        self.assertEqual(facts(self.room.office_db, "SELECT COUNT(*) FROM collections"), [(0,)])
        self.room.stop_office()
        self.room.start_office()
        status, verified = self.room.office_request("/collections", request)
        self.assertEqual(status, 200)
        self.assertEqual(verified["items"][0]["release_id"], actual["release_id"])
        self.assertEqual(verified["items"][0]["product_id"], actual["product_id"])
