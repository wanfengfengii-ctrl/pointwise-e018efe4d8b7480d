import unittest

from tests.http_relay import Relay
from tests.support import Room, batch, facts, operation, scenario


class BagTests(unittest.TestCase):
    def setUp(self):
        self.room = self.enterContext(Room())

    def bag_release(self, **changes):
        request = dict(batch())
        request["delivery"] = "bag"
        request.update(changes)
        status, snapshot = self.room.office_request("/releases", request)
        self.assertEqual(status, 200, snapshot)
        return request, snapshot

    def press(self, body):
        status, receipt = self.room.press_request("/impressions", body)
        self.assertEqual(status, 200, receipt)
        return receipt

    def seal(self, body):
        return self.room.press_request("/bags", body)

    def decide(self, body):
        return self.room.office_request("/bag-decisions", body)

    def test_v9_mixed_decision_return_confirm_and_second_bag(self):
        request, snapshot = self.bag_release()
        self.assertEqual(snapshot["delivery"], "bag")
        self.assertEqual(self.room.office_request("/releases/day-1"), (200, snapshot))
        self.room.stop_office()
        a = self.press(operation("A1", "A", release=snapshot))
        b = self.press(operation("B1", "B"))
        self.assertEqual((a["product_id"], b["product_id"]), ("copy-A1", "copy-B1"))
        status, first = self.seal({"bag_id": "S1", "release_id": "day-1",
                                   "product_ids": ["copy-A1", "copy-B1"]})
        self.assertEqual(status, 200)
        self.assertEqual(first["class_id"], "morning")
        self.assertEqual([item["product_id"] for item in first["items"]],
                         [a["product_id"], b["product_id"]])
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-B1", "copy-A1"]})[0], 200)
        self.room.start_office()

        decision = {"decision_id": "D1", "class_id": "morning", "bag_id": "S1",
                    "accepted": ["copy-A1"], "returned": ["copy-B1"]}
        status, decided = self.decide(decision)
        self.assertEqual(status, 200)
        self.assertEqual([(item["product_id"], item["outcome"]) for item in decided["items"]],
                         [("copy-A1", "accepted"), ("copy-B1", "returned")])
        self.assertEqual(decided["release_id"], "day-1")
        self.assertEqual(self.room.office_request("/bag-decisions/D1"), (200, decided))
        self.assertEqual(self.room.office_request("/bag-decisions/unknown")[0], 404)

        # The returned product stays locked until the site confirms that outcome.
        self.assertEqual(self.seal({"bag_id": "S2-early", "release_id": "day-1",
                                    "product_ids": ["copy-B1"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "S3-early", "release_id": "day-1",
                                    "product_ids": ["copy-A1"]})[0], 409)

        status, confirmed = self.room.office_request("/bag-decisions/D1/confirm-return", {})
        self.assertEqual(status, 200)
        self.assertEqual(confirmed, {"decision_id": "D1", "returned": ["copy-B1"]})
        self.assertEqual(self.room.office_request("/bag-decisions/D1/confirm-return", {})[0], 200)

        status, second = self.seal({"bag_id": "S2", "release_id": "day-1",
                                    "product_ids": ["copy-B1"]})
        self.assertEqual(status, 200)
        self.assertEqual([item["product_id"] for item in second["items"]], ["copy-B1"])
        # The settled first bag still replays its fixed members, and so does the
        # second bag once copy-B1 has legally moved into it.
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-B1"]}), (200, first))

        # A late replay of the first-bag decision or its confirmation must not
        # pull copy-B1 back out of the new bag.
        self.assertEqual(self.decide(decision)[0], 200)
        self.assertEqual(self.room.office_request("/bag-decisions/D1/confirm-return", {})[0], 200)
        status, hold = self.room.press_request("/bags/S2")
        self.assertEqual(status, 200)
        self.assertEqual([item["product_id"] for item in hold["items"]], ["copy-B1"])
        status, error = self.seal({"bag_id": "S4", "release_id": "day-1",
                                   "product_ids": ["copy-A1"]})
        self.assertEqual((status, error["error"]), (409, "product_already_accepted"))

        self.room.stop_press()
        self.room.start_press()
        self.assertEqual(self.room.press_request("/bags/S2"), (200, second))
        status, decision_two = self.decide({"decision_id": "D2", "class_id": "morning",
                                            "bag_id": "S2", "accepted": ["copy-B1"],
                                            "returned": []})
        self.assertEqual(status, 200)
        self.assertEqual([(item["product_id"], item["outcome"]) for item in decision_two["items"]],
                         [("copy-B1", "accepted")])

        # With the site stopped, both decisions still resolve by number on the office.
        self.room.stop_press()
        status, one_after = self.room.office_request("/bag-decisions/D1")
        self.assertEqual(status, 200)
        self.assertEqual(one_after, decided)
        status, after_stop = self.room.office_request("/bag-decisions/D2")
        self.assertEqual(status, 200)
        self.assertEqual(after_stop, decision_two)
        self.assertEqual(one_after["bag_id"], "S1")
        self.assertEqual(after_stop["bag_id"], "S2")
        self.assertEqual([[item["paper_id"], item["front_revision"], item["back_revision"]]
                          for item in one_after["items"]],
                         [["q", "front-1", "back-1"], ["p", "front-1", "back-1"]])
        self.assertEqual([[item["paper_id"], item["front_revision"], item["back_revision"]]
                          for item in after_stop["items"]],
                         [["p", "front-1", "back-1"]])
        self.room.start_press()

        lineage = [[item["task_id"], item["paper_id"], item["front_revision"],
                    item["back_revision"], item["outcome"]] for item in decision_two["items"]]
        self.assertEqual(lineage, [["B", "p", "front-1", "back-1", "accepted"]])
        scenario("v9", {"release": request, "decision": decision, "second_bag": "S2"},
                 [["A", "q", "accepted"], ["B", "p", "returned"]],
                 [[item["task_id"], item["paper_id"], item["outcome"]] for item in decided["items"]],
                 "copy-B1 stays in S2 after replays", hold["items"][0]["product_id"],
                 ["dispatch/release_payload.py", "press/bags.py", "handover/bags.py"],
                 "首袋混合判决定案；退回确认前 B 仍锁在原袋；确认后 B 进 S2 且迟到重投不能释放它。")

    def test_v10_bag_sealing_rules_and_direct_bypass(self):
        _, snapshot = self.bag_release()
        self.room.stop_office()
        a = self.press(operation("A1", "A", release=snapshot))
        b1 = self.press(operation("B1", "B"))
        self.assertEqual((a["paper_id"], b1["paper_id"]), ("q", "p"))
        self.room.start_office()

        # A direct-delivery batch may never have its products bagged.
        paper = {"paper_id": "r", "front_revision": "front-1", "direction": 0,
                 "size": [3, 2], "available": [[0, 0]]}
        self.assertEqual(self.room.office_request("/papers", paper)[0], 200)
        spare = {"paper_id": "s", "front_revision": "front-1", "direction": 0,
                 "size": [3, 2], "available": [[0, 0]]}
        self.assertEqual(self.room.office_request("/papers", spare)[0], 200)
        direct_request = {"action": "issue", "release_id": "direct-1", "class_id": "morning",
                          "paper_ids": ["r"],
                          "tasks": [{"task_id": "A", "front_revision": "front-1",
                                     "back_revision": "back-1", "zone": "a"}]}
        direct = self.room.office_request("/releases", direct_request)[1]
        self.assertNotIn("delivery", direct)
        self.room.stop_office()
        d = self.press(operation("D1", "A", release=direct))
        self.assertEqual(self.seal({"bag_id": "S9", "release_id": "direct-1",
                                    "product_ids": ["copy-D1"]})[0], 409)

        # The bag-delivery batch itself accepts only bound product numbers.
        alternate = dict(batch())
        alternate["release_id"] = "other-1"
        alternate["class_id"] = "evening"
        alternate["delivery"] = "bag"
        alternate["paper_ids"] = ["s"]
        alternate["tasks"] = [{"task_id": "A", "front_revision": "front-1",
                               "back_revision": "back-1", "zone": "a"}]
        self.room.start_office()
        self.assertEqual(self.room.office_request("/releases", alternate)[0], 200)
        other = self.room.office_request("/releases", alternate)[1]
        self.room.stop_office()
        self.press(operation("O1", "A", release=other))

        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-B1"]})[0], 200)
        self.assertEqual(self.seal({"bag_id": "X1", "release_id": "day-1",
                                    "product_ids": ["copy-O1"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "X2", "release_id": "other-1",
                                    "product_ids": ["copy-A1"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "X3", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-O1"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "X4", "release_id": "day-1",
                                    "product_ids": ["missing-product"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "S-open", "release_id": "day-1",
                                    "product_ids": ["copy-A1"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "other-1",
                                    "product_ids": ["copy-A1", "copy-B1"]})[0], 409)
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-A1"]})[0], 400)
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": []})[0], 400)
        self.room.start_office()
        status, error = self.decide({"decision_id": "D1", "class_id": "evening",
                                     "bag_id": "S1", "accepted": [], "returned": ["copy-A1", "copy-B1"]})
        self.assertEqual((status, error["error"]), (409, "wrong_class"))
        for accepted, returned, code in (
            (["copy-A1", "copy-A1"], ["copy-B1"], 400),
            (["copy-A1"], ["copy-A1"], 400),
            (["copy-A1"], [], 409),
            ([], ["copy-B1"], 409),
            ([], [], 409),
            (["copy-Z"], ["copy-B1"], 409),
        ):
            with self.subTest(accepted=accepted, returned=returned):
                status, error = self.decide({"decision_id": "BADD", "class_id": "morning",
                                             "bag_id": "S1", "accepted": accepted,
                                             "returned": returned})
                self.assertEqual(status, code)
        self.assertEqual(facts(self.room.press_db, "SELECT COUNT(*) FROM bag_decisions"), [(0,)])
        status, archive = self.room.office_request("/collections", {
            "collection_id": "take-X", "class_id": "morning",
            "tasks": [{"release_id": "day-1", "task_id": "A"}]})
        self.assertEqual((status, archive["error"]), (409, "bag_release_not_collectable"))
        self.assertEqual(self.room.office_request("/collections", {
            "collection_id": "take-D", "class_id": "morning",
            "tasks": [{"release_id": "direct-1", "task_id": "A"}]})[0], 200)
        scenario("v10", {"bag_release": snapshot["release_id"], "other": other["release_id"],
                         "direct": direct["release_id"]},
                 "409", status, "bag_release_not_collectable", archive["error"],
                 ["press/bags.py", "handover/bags.py", "handover/collections.py"],
                 "直交批、异批、未封袋成员不得进袋；封袋批不得走直接交件，直交批照常交件。")

    def test_v10_press_records_and_serves_decision_while_office_is_stopped(self):
        _, snapshot = self.bag_release()
        self.room.stop_office()
        self.press(operation("A1", "A", release=snapshot))
        self.press(operation("B1", "B"))
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-B1"]})[0], 200)
        decision = {"decision_id": "D1", "class_id": "morning", "bag_id": "S1",
                    "accepted": ["copy-A1"], "returned": ["copy-B1"]}
        status, recorded = self.room.press_request("/bag-decisions", decision)
        self.assertEqual(status, 200)
        self.assertEqual(self.room.press_request("/bag-decisions/D1"), (200, recorded))
        self.assertEqual(self.room.press_request("/bag-decisions/missing")[0], 404)
        self.room.stop_press()
        self.room.start_press()
        self.assertEqual(self.room.press_request("/bag-decisions/D1"), (200, recorded))
        self.assertEqual(self.room.press_request("/bag-decisions/D1/confirm-return", {})[0], 200)
        self.assertEqual(self.seal({"bag_id": "S2", "release_id": "day-1",
                                    "product_ids": ["copy-B1"]})[0], 200)
        # Later the office can adopt the press record by replaying the original number.
        self.room.start_office()
        self.assertEqual(self.decide(decision)[0], 200)
        self.assertEqual(self.room.office_request("/bag-decisions/D1")[1]["items"],
                         recorded["items"])
        self.assertEqual(self.room.office_request("/bag-decisions/D1/confirm-return", {})[0], 200)

    def test_v10_confirmation_adopts_a_decision_recorded_only_at_the_press(self):
        _, snapshot = self.bag_release()
        self.room.stop_office()
        self.press(operation("A1", "A", release=snapshot))
        self.press(operation("B1", "B"))
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-B1"]})[0], 200)
        decision = {"decision_id": "P1", "class_id": "morning", "bag_id": "S1",
                    "accepted": ["copy-A1"], "returned": ["copy-B1"]}
        status, recorded = self.room.press_request("/bag-decisions", decision)
        self.assertEqual(status, 200)
        self.assertEqual(self.room.press_request("/bag-decisions/P1/confirm-return", {})[0], 200)
        self.assertEqual(self.seal({"bag_id": "S2", "release_id": "day-1",
                                    "product_ids": ["copy-B1"]})[0], 200)

        self.room.start_office()
        self.assertEqual(self.room.office_request("/bag-decisions/P1")[0], 404)
        status, confirmed = self.room.office_request("/bag-decisions/P1/confirm-return", {})
        self.assertEqual(status, 200, confirmed)
        self.assertEqual(confirmed, {"decision_id": "P1", "returned": ["copy-B1"]})
        status, adopted = self.room.office_request("/bag-decisions/P1")
        self.assertEqual(status, 200)
        self.assertEqual(adopted, recorded)
        self.assertEqual(self.room.press_request("/bags/S2")[1]["items"][0]["product_id"],
                         "copy-B1")

    def test_v10_delivery_mode_is_fixed_per_release_number(self):
        self.assertEqual(self.room.office_request("/releases", batch())[0], 200)
        direct = self.room.office_request("/releases", batch())[1]
        self.assertNotIn("delivery", direct)
        status, error = self.room.office_request("/releases", {**batch(), "delivery": "bag"})
        self.assertEqual((status, error["error"]), (409, "release_conflict"))
        status, error = self.room.office_request("/releases", {**batch(), "delivery": "direct"})
        self.assertEqual(status, 200, error)  # explicit direct is the omitted default
        rejected = self.room.office_request("/releases", {**batch(), "delivery": "mail"})
        self.assertEqual((rejected[0], rejected[1]["error"]), (400, "invalid_input"))
        self.assertEqual(self.room.office_request("/releases/day-1"), (200, direct))

    def test_v10_confirm_return_shape_and_unknown_numbers(self):
        _, snapshot = self.bag_release()
        self.room.stop_office()
        self.press(operation("A1", "A", release=snapshot))
        self.press(operation("B1", "B"))
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-B1"]})[0], 200)
        self.room.start_office()
        decision = {"decision_id": "D1", "class_id": "morning", "bag_id": "S1",
                    "accepted": ["copy-A1"], "returned": ["copy-B1"]}
        self.assertEqual(self.decide(decision)[0], 200)
        for bad in ("x", [], {"confirm": True}):
            with self.subTest(body=bad):
                self.assertEqual(
                    self.room.office_request("/bag-decisions/D1/confirm-return", bad)[0], 400)
        self.assertEqual(self.room.office_request("/bag-decisions/NOPE/confirm-return", {})[0], 404)
        self.assertEqual(self.room.office_request("/bag-decisions/NOPE")[0], 404)
        self.assertEqual(self.decide({**decision, "decision_id": "OTHER",
                                      "accepted": ["copy-B1"], "returned": ["copy-A1"]})[0],
                         409)
    def test_v11_pending_decision_replays_to_the_original_result(self):
        _, snapshot = self.bag_release()
        self.room.stop_office()
        self.press(operation("A1", "A", release=snapshot))
        self.press(operation("B1", "B"))
        self.assertEqual(self.seal({"bag_id": "S1", "release_id": "day-1",
                                    "product_ids": ["copy-A1", "copy-B1"]})[0], 200)
        decision = {"decision_id": "D1", "class_id": "morning", "bag_id": "S1",
                    "accepted": ["copy-A1"], "returned": ["copy-B1"]}
        with Relay(self.room.press.url) as link:
            self.room.start_office(press_url=link.url)
            with link.block("GET", "/bags/S1"):
                self.assertEqual(self.decide(decision), (202, {"status": "pending"}))
                self.assertEqual(self.room.office_request("/bag-decisions/D1")[0], 404)
            with link.block("POST", "/bag-decisions"):
                status, pending = self.decide(decision)
                self.assertEqual(status, 202)
                self.assertEqual(pending, {"status": "pending"})
            # The press may commit before its reply is lost; the office reports
            # pending and the same number replays to the committed result.
            link.drop_next("POST", "/bag-decisions")
            self.assertEqual(self.decide(decision), (202, {"status": "pending"}))
            self.assertEqual(self.room.office_request("/bag-decisions/D1")[0], 404)
            self.assertEqual(self.room.press_request("/bag-decisions/D1")[1]["decision_id"], "D1")
            status, archived = self.decide(decision)
            self.assertEqual(status, 200)
            self.assertEqual(archived, self.room.press_request("/bag-decisions/D1")[1])
            self.assertEqual(self.decide(decision), (200, archived))
            with link.block("POST", "/bag-decisions/D1/confirm-return"):
                status, pending = self.room.office_request("/bag-decisions/D1/confirm-return", {})
                self.assertEqual(status, 202)
            link.drop_next("POST", "/bag-decisions/D1/confirm-return")
            status, pending = self.room.office_request("/bag-decisions/D1/confirm-return", {})
            self.assertEqual(status, 202)
            self.assertEqual(self.room.press_request("/bag-decisions/D1/confirm-return", {})[0], 200)
            status, confirmed = self.room.office_request("/bag-decisions/D1/confirm-return", {})
            self.assertEqual((status, confirmed),
                             (200, {"decision_id": "D1", "returned": ["copy-B1"]}))
            self.assertEqual(self.room.office_request("/bag-decisions/D1/confirm-return", {}),
                             (200, confirmed))
        self.room.stop_office()
        self.room.start_office()
        self.assertEqual(self.seal({"bag_id": "S2", "release_id": "day-1",
                                    "product_ids": ["copy-B1"]})[0], 200)
        self.assertEqual(self.room.office_request("/bag-decisions/D1"), (200, archived))
        scenario("v11", decision, (202, 202, 200), ("bag", "decision", archived["decision_id"]),
                 "copy-B1", self.room.press_request("/bags/S2")[1]["items"][0]["product_id"],
                 ["tests/http_relay.py", "dispatch/service.py", "handover/bags.py"],
                 "封袋读取被阻断、判定被阻断或回包丢失时按原号重投，取得现场已定的同一份结果。")
