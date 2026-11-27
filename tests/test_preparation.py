import unittest

from tests.support import Room, batch, facts, sample, scenario


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.room = self.enterContext(Room())

    def test_v1_paper_identity_and_orientation_coordinates(self):
        materials = sample("materials")
        for paper in materials["papers"]:
            with self.subTest(paper=paper["paper_id"]):
                self.assertEqual(self.room.office_request("/papers", paper)[0], 200)
        status, p = self.room.office_request("/papers/p")
        self.assertEqual(status, 200)
        status, q = self.room.office_request("/papers/q")
        self.assertEqual(status, 200)
        self.assertEqual((p["paper_id"], q["paper_id"]), ("p", "q"))
        self.assertEqual(p["front_revision"], q["front_revision"])
        self.assertEqual(q["front_edition"], "reading-front")
        self.assertEqual(q["available"], [[0, 2]])
        self.assertEqual(q["direction"], 1)
        actual = {name: q[name] for name in ("basis_size", "basis_cells")}
        expected = {"basis_size": [3, 2], "basis_cells": [[0, 0]]}
        self.assertEqual(actual, expected)
        self.assertEqual(facts(self.room.office_db, "SELECT paper_id FROM source_sheets ORDER BY paper_id"), [("p",), ("q",)])
        request = batch("preview")
        status, view = self.room.office_request("/releases", request)
        expected_choices = {"A": ["p", "q"], "B": ["p"]}
        self.assertEqual(status, 200)
        self.assertEqual(view["candidates"], expected_choices)
        self.assertEqual(view["rejections"], {"A": {}, "B": {"q": "back_cells"}})
        self.assertEqual(facts(self.room.office_db, "SELECT release_id FROM releases"), [])
        scenario("v1", {"papers": materials["papers"], "request": request}, expected, actual,
                 expected_choices, view["candidates"], ["paper/fronts.py", "paper/orientation.py", "dispatch/eligibility.py"],
                 "手算 q 的 (3-1-2,0) 得 (0,0)。p 另有 (1,0)，所以只有 p 可办 B。")

    def test_sheet_conflict_and_incompatible_orientation_leave_original(self):
        status, original = self.room.office_request("/papers/q")
        self.assertEqual(status, 200)
        paper = sample("materials")["papers"][1]
        for changes, status, error in (
            ({"available": []}, 409, "paper_conflict"),
            ({"direction": 0}, 409, "paper_orientation"),
            ({"front_revision": "missing"}, 404, "revision_not_found"),
        ):
            with self.subTest(changes=changes):
                result, body = self.room.office_request("/papers", {**paper, **changes})
                self.assertEqual((result, body["error"]), (status, error))
        self.assertEqual(self.room.office_request("/papers/q"), (200, original))

    def test_v2_bad_revision_is_atomic(self):
        stored = self.room.office_request("/proofs/current/reading-back")
        self.assertEqual(stored[0], 200)
        self.assertEqual(stored[1]["revision"], "back-1")
        previous = facts(self.room.office_db, "SELECT revision FROM revisions ORDER BY revision")
        proposal = {**stored[1], "revision": "bad-revision", "zones": {"a": [[0, 1]], "z": [[3, 0]]}}
        status, error = self.room.office_request("/proofs", proposal)
        self.assertEqual((status, error["error"]), (400, "invalid_input"))
        self.assertEqual(self.room.office_request("/proofs/bad-revision")[0], 404)
        self.assertEqual(self.room.office_request("/proofs/current/reading-back"), stored)
        self.assertEqual(facts(self.room.office_db, "SELECT revision FROM revisions ORDER BY revision"), previous)
        request = batch("preview")
        del request["tasks"][0]["back_revision"]
        request["tasks"][0]["back_edition"] = "reading-back"
        status, view = self.room.office_request("/releases", request)
        self.assertEqual(status, 200)
        actual = view["tasks"]["A"]["back"]["zones"]["a"]
        self.assertEqual(actual, [[0, 0]])
        self.assertEqual(view["candidates"]["A"], ["p", "q"])
        scenario("v2", proposal, 400, status if "error" in view else error_status(error), [[0, 0]], actual,
                 ["proof/editions.py", "proof/validation.py", "dispatch/preview.py"],
                 "宽度为 3 时 x=3 越界。原版 a 区是样例固定的 (0,0)。")

    def test_v3_empty_region_with_empty_available_cells(self):
        paper = {"paper_id": "blank", "front_revision": "front-1", "direction": 0,
                 "size": [3, 2], "available": []}
        status, registered = self.room.office_request("/papers", paper)
        self.assertEqual(status, 200)
        self.assertEqual(registered["basis_cells"], [])
        request = batch("preview")
        request["tasks"][0]["zone"] = "empty"
        request["paper_ids"] = ["blank"]
        status, view = self.room.office_request("/releases", request)
        self.assertEqual(status, 200)
        cells = view["tasks"]["A"]["back"]["zones"]["empty"]
        self.assertEqual(cells, [])
        expected = {"A": ["blank"], "B": []}
        self.assertEqual(view["candidates"], expected)
        scenario("v3", {"paper": paper, "request": request}, [], cells, expected, view["candidates"],
                 ["proof/zones.py", "dispatch/eligibility.py", "dispatch/preview.py"],
                 "空集合包含空集合。B 需要 (1,0)，空可用区不满足。")

    def test_nonzero_proof_rotation_and_cell_deduplication(self):
        proof = {"edition": "turned-back", "revision": "turned-1", "direction": 3,
                 "size": [2, 3], "zones": {"a": [[0, 1], [0, 1]]}}
        status, view = self.room.office_request("/proofs", proof)
        self.assertEqual(status, 200)
        self.assertEqual(view["zones"]["a"], [[0, 1]])
        request = batch("preview")
        request["tasks"][0]["back_revision"] = "turned-1"
        status, result = self.room.office_request("/releases", request)
        self.assertEqual(status, 200)
        self.assertEqual(result["candidates"]["A"], [])
        self.assertEqual(result["rejections"]["A"], {"p": "back_cells", "q": "back_cells"})
        for change in ({"direction": True}, {"zones": {"a": [[False, 0]]}}):
            with self.subTest(change=change):
                self.assertEqual(self.room.office_request("/proofs", {**proof, **change})[0], 400)


def error_status(body):
    return {"invalid_input": 400}.get(body.get("error"))
