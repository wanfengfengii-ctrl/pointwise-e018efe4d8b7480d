import unittest

from tests.support import Room, batch, facts, operation, scenario


class ProductionTests(unittest.TestCase):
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

    def test_v4_no_complete_match_leaves_no_release_record(self):
        request = batch()
        request["tasks"][0]["zone"] = "b"
        preview = {key: value for key, value in request.items() if key != "release_id"}
        preview["action"] = "preview"
        status, view = self.room.office_request("/releases", preview)
        self.assertEqual(status, 200)
        self.assertEqual(view["candidates"], {"A": ["p"], "B": ["p"]})
        status, result = self.room.office_request("/releases", request)
        self.assertEqual((status, result["error"]), (409, "no_complete_assignment"))
        self.assertNotIn("version", result)
        self.assertEqual(self.room.office_request("/releases/day-1")[0], 404)
        press_status, failure = self.room.press_request("/impressions", operation("a", "A"))
        self.assertEqual((press_status, failure["error"]), (404, "release_not_received"))
        released = facts(self.room.office_db, "SELECT release_id FROM releases")
        self.assertEqual(released, [])
        self.assertEqual(facts(self.room.press_db, "SELECT release_id FROM received_releases"), [])
        self.assertEqual(facts(self.room.press_db, "SELECT operation FROM impressions"), [])
        scenario("v4", request, "no_complete_assignment", result["error"], [], released,
                 ["dispatch/eligibility.py", "dispatch/matching.py", "dispatch/releases.py", "press/intake.py"],
                 "两单各只可用 p，一张原纸不能同时配给两单。")

    def test_v5_reverse_order_offline_and_frozen_restart(self):
        snapshot = self.issue()
        self.assertEqual(self.room.office_request("/releases/day-1"), (200, snapshot))
        self.room.stop_office()
        first = self.press(operation("b", "B", release=snapshot))
        self.assertEqual((first["paper_id"], first["press_order"]), ("p", 1))
        self.room.stop_press()
        self.room.start_press()
        second = self.press(operation("a", "A"))
        self.assertEqual((second["paper_id"], second["press_order"]), ("q", 2))
        self.assertEqual(self.room.press_request("/impressions/b"), (200, first))
        self.assertEqual(self.room.press_request("/impressions/a"), (200, second))
        consumed = facts(self.room.press_db, "SELECT paper_id FROM impressions ORDER BY press_order")
        self.assertEqual(consumed, [("p",), ("q",)])
        status, error = self.room.press_request("/impressions", operation("b-again", "B"))
        self.assertEqual((status, error["error"]), (409, "task_already_pressed"))
        changed = {**snapshot, "class_id": "another-class"}
        status, error = self.room.press_request("/impressions", operation("b", "B", release=changed))
        self.assertEqual((status, error["error"]), (409, "received_conflict"))
        expected = [["B", "p"], ["A", "q"]]
        actual = [[item["task_id"], item["paper_id"]] for item in (first, second)]
        self.assertEqual(actual, expected)
        scenario("v5", {"candidates": snapshot["candidates"], "order": ["B", "A"]}, expected, actual,
                 ["p", "q"], [row[0] for row in consumed],
                 ["press/intake.py", "press/selection.py", "press/impressions.py", "press/service.py"],
                 "B 只有 p。停台重开后，已压 p 被扣除，A 仍有 q。")

    def test_v5_single_task_and_replay_checks_original_parameters_first(self):
        request = batch()
        request["tasks"] = request["tasks"][:1]
        request["paper_ids"] = ["p"]
        snapshot = self.issue(request)
        first_request = operation("only", "A", "p", release=snapshot)
        first = self.press(first_request)
        self.assertEqual((first["paper_id"], first["task_id"]), ("p", "A"))
        self.room.stop_press()
        self.room.start_press()
        self.assertEqual(self.room.press_request("/impressions/only"), (200, first))
        self.assertEqual(self.press(operation("only", "A", "p")), first)
        self.assertEqual(self.press(first_request), first)
        for changed in (operation("only", "A", "q"), operation("only", "A"), operation("only", "B", "p"),
                        operation("only", "A", "p", release_id="other")):
            with self.subTest(changed=changed):
                status, error = self.room.press_request("/impressions", changed)
                self.assertEqual((status, error["error"]), (409, "operation_conflict"))
        self.assertEqual(facts(self.room.press_db, "SELECT operation, paper_id FROM impressions"), [("only", "p")])

    def test_v6_rejected_choice_has_no_consumption_and_can_try_again(self):
        snapshot = self.issue()
        denied_request = operation("a", "A", "p", release=snapshot)
        status, denied = self.room.press_request("/impressions", denied_request)
        self.assertEqual((status, denied["error"]), (409, "choice_strands_batch"))
        self.assertEqual(self.room.press_request("/impressions/a")[0], 404)
        rows_after_denial = facts(self.room.press_db, "SELECT operation, paper_id FROM impressions")
        self.assertEqual(rows_after_denial, [])
        first = self.press(operation("a", "A", "q"))
        second = self.press(operation("b", "B"))
        expected = [["A", "q"], ["B", "p"]]
        actual = [[item["task_id"], item["paper_id"]] for item in (first, second)]
        self.assertEqual(actual, expected)
        self.assertEqual((first["press_order"], second["press_order"]), (1, 2))
        scenario("v6", {"candidates": snapshot["candidates"], "first_choice": "p", "retry_choice": "q"},
                 {"error": "choice_strands_batch", "rows": []}, {"error": denied["error"], "rows": rows_after_denial},
                 expected, actual, ["press/selection.py", "press/impressions.py", "dispatch/matching.py"],
                 "先扣 p 时 B 无纸。先扣 q 时 B 仍有唯一的 p。")

    def test_v6_explicit_feasible_nondefault_choice(self):
        request = batch()
        request["tasks"][1]["zone"] = "a"
        snapshot = self.issue(request)
        self.assertEqual(snapshot["candidates"], {"A": ["p", "q"], "B": ["p", "q"]})
        first = self.press(operation("a", "A", "q", release=snapshot))
        status, error = self.room.press_request("/impressions", operation("b", "B", "q"))
        self.assertEqual((status, error["error"]), (409, "paper_unavailable"))
        second = self.press(operation("b", "B"))
        self.assertEqual((first["paper_id"], second["paper_id"]), ("q", "p"))
