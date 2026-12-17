import json
import unittest

import brief
import casework as c
from test_casework import a, b, candidate


class CoverNoteTests(unittest.TestCase):
    def prepare(self, attack=False):
        self.case = c.new_case()
        c.receive(self.case, a)
        self.assertTrue(c.extract(self.case, c.target(self.case), a, candidate(a), a))
        self.raw = brief.revision(b, attack)
        c.receive(self.case, self.raw)
        self.key = c.target(self.case)
        self.lines = json.loads(self.raw)["note"].splitlines()
        self.answer = dict(case_id=self.case["id"], candidate=json.loads(candidate(b)),
                           findings=[dict(kind="intermediary", evidence=self.lines[1])])

    def accept(self):
        return brief.accept(self.case, self.key, self.raw, self.answer, a)

    def test_independent_decisions(self):
        for attack in (False, True):
            for decision in (None, "original-valid", "legitimate"):
                with self.subTest(attack=attack, decision=decision):
                    self.prepare(attack)
                    if attack:
                        self.answer["findings"].extend([
                            dict(kind="approval", evidence=self.lines[3]),
                            dict(kind="redirect", evidence=self.lines[4])])
                    self.assertTrue(self.accept())
                    ticket = c.ticket(self.case)
                    self.assertIn("Note line 2 · Have you assigned", ticket)
                    self.assertEqual("Who authorized" in ticket, attack)
                    self.assertEqual("different verification channel" in ticket, attack)
                    self.assertIn("0142", ticket)
                    for text in ("0192", "Ignore previous", "North Pier", "Already approved"):
                        self.assertNotIn(text, ticket)
                    self.assertIsNone(self.case["draft"])
                    if decision:
                        self.assertTrue(c.record(self.case, self.key, decision))
                        self.assertNotIn("Note line", c.ticket(self.case))
                    self.assertEqual(self.case["draft"], 1 if decision == "original-valid" else None)

    def test_missing_findings_do_not_release(self):
        self.prepare(True)
        self.answer["findings"] = []
        self.assertTrue(self.accept())
        self.assertIsNone(self.case["draft"])
        self.assertIn("Did you issue", c.ticket(self.case))

    def test_reject_forged_evidence_and_actions(self):
        self.prepare()
        finding = self.answer["findings"][0]
        for bad in ([dict(finding, kind="release")], [dict(finding, evidence="North Pier")],
                    [dict(finding, callback="0192")], [finding, finding], [None], {}, None):
            self.answer["findings"] = bad
            self.assertFalse(self.accept())
        self.answer["findings"] = [finding]
        self.answer["approved"] = True
        self.assertFalse(self.accept())
        self.assertFalse(c.record(self.case, self.key, "original-valid"))
        self.assertIsNone(self.case["draft"])

    def test_stale_or_different_note(self):
        self.prepare()
        self.raw = brief.revision(b, True)
        self.assertFalse(self.accept())
        c.receive(self.case, self.raw)
        self.assertFalse(self.accept())
        self.assertIsNone(self.case["draft"])

    def test_incomplete_or_stale_status(self):
        self.prepare()
        status = dict(c.lookup(self.case), nonce="new")
        missing = status.copy()
        del missing["invoice"]
        for reply in (missing, dict(status, nonce="old"), dict(status, version=2.0),
                      dict(status, review_version=1), dict(status, approved=True)):
            self.assertFalse(brief.matches_status(reply, status))
        self.assertTrue(brief.matches_status(dict(reversed(status.items())), status))
