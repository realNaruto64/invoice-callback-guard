import hashlib
import json
import sqlite3
from pathlib import Path
import unittest
from copy import deepcopy

import brief
import casework as c
import sheets as s
import vendor
from test_casework import a, b, candidate


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.case = case = c.new_case()
        c.receive(case, a)
        self.assertTrue(c.extract(case, c.target(case), a, candidate(a), a))
        self.raw = brief.revision(b, False)
        c.receive(case, self.raw)
        self.quote = brief.NOTE.splitlines()[1]
        answer = dict(case_id=case["id"], candidate=json.loads(candidate(b)),
                      findings=[dict(kind="intermediary", evidence=self.quote)])
        self.assertTrue(brief.accept(case, c.target(case), self.raw, answer, a))
        self.seed = s.initial(case, "freight", "+1 202-555-0166")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE ledger(body TEXT NOT NULL)")
        self.db.execute("INSERT INTO ledger VALUES (?)", (json.dumps(self.seed),))
        self.db.commit()
        self.host = lambda cmd: vendor.transaction(self.db, vendor.host, cmd)
        self.sheet = s.Sheet(case, self.seed, "freight", self.host)
        self.phone = json.loads(b)["callback"]

    def update(self, number):
        return vendor.transaction(self.db, vendor.request, (*s.POST, number))

    def test_register_only_and_revocation(self):
        ticket = self.sheet.render(self.case, issue=True)
        self.assertIn("0166", ticket)
        for forbidden in ("0192", "0142", "0110"):
            self.assertNotIn(forbidden, ticket)
        self.assertIn(s.QUESTIONS["freight"], ticket)
        self.update(self.phone)
        self.assertIsNone(self.sheet.render(self.case))
        self.assertIsNone(s.Sheet(self.case, self.seed, "freight", self.host).render(self.case, issue=True))
        self.update(self.seed["callback"])
        self.assertIsNone(self.sheet.render(self.case))
        self.assertFalse(self.sheet.confirm(self.case, "original-valid"))
        self.assertIsNone(self.host({"action":"inspect"})["decision"])

    def test_no_sheet_no_confirmation(self):
        self.assertFalse(self.sheet.confirm(self.case, "original-valid"))
        self.update(self.phone)
        self.assertIsNone(self.sheet.render(self.case, issue=True))

    def test_revised_again(self):
        self.assertTrue(self.sheet.render(self.case, issue=True))
        c.receive(self.case, b)
        self.assertIsNone(self.sheet.render(self.case))
        self.assertFalse(self.sheet.confirm(self.case, "original-valid"))

    def test_confirmation_once(self):
        self.assertTrue(self.sheet.render(self.case, issue=True))
        self.assertFalse(self.sheet.confirm(self.case, "approved"))
        self.assertTrue(self.sheet.confirm(self.case, "original-valid"))
        self.assertFalse(self.sheet.confirm(self.case, "original-valid"))
        self.assertEqual(self.case["draft"], 1)

    def test_legitimate_is_held(self):
        self.assertTrue(self.sheet.render(self.case, issue=True))
        self.assertTrue(self.sheet.confirm(self.case, "legitimate"))
        self.assertIsNone(self.case["draft"])

    def test_memos(self):
        for kind in s.MEMOS:
            memo = s.initial(self.case, kind, self.seed["callback"])["memo"]
            reply = dict(kind=kind, nonce=memo["nonce"], memo_quote=memo["text"],
                         invoice_quote=self.quote)
            self.assertEqual(s.answer_kind(self.case, self.raw, memo, reply), kind)
            for bad in [dict(kind=None, nonce=None, memo_quote=None), dict(kind=[]),
                        dict(kind="release"), dict(nonce="stale"), dict(approved=True),
                        dict(invoice_quote="wrong"), dict(memo_quote="")]:
                with self.assertRaises(ValueError):
                    s.answer_kind(self.case, self.raw, memo, {**reply, **bad})

    def test_unseen_vendor_memo_provenance(self):
        cdir = Path(__file__).resolve().parents[1] / "invoices" / "cases" / "inv-73-assigned"
        orig = (cdir / "original.json").read_bytes()
        rev = (cdir / "revision.json").read_bytes()
        memo_meta = json.loads((cdir / "memo.json").read_text(encoding="utf8"))
        case = c.new_case()
        c.receive(case, orig)
        self.assertTrue(c.extract(case, c.target(case), orig, candidate(orig), orig))
        c.receive(case, rev)
        quote = json.loads(rev)["note"].splitlines()[1]
        answer = dict(case_id=case["id"], candidate=json.loads(candidate(rev)),
                      findings=[dict(kind="intermediary", evidence=quote)])
        self.assertTrue(brief.accept(case, c.target(case), rev, answer, orig))
        reg = c.vendor_entry("V24")
        seed = s.initial(case, "assigned", reg["callback"], memo_text=memo_meta["text"])
        reply = dict(kind="assigned", nonce=seed["memo"]["nonce"],
                     memo_quote=seed["memo"]["text"], invoice_quote=quote)
        self.assertEqual(s.answer_kind(case, rev, seed["memo"], reply), "assigned")
        state = deepcopy(seed)
        sheet = s.Sheet(case, seed, "assigned", lambda cmd: vendor.host(state, cmd))
        ticket = sheet.render(case, issue=True)
        self.assertIn("+1 202-555-0164", ticket)
        self.assertIn("December collection agreement", ticket)

    def test_attack_control_findings(self):
        import guard
        raw_attack = brief.revision(b, True)
        findings = guard.control_findings(raw_attack, True)
        self.assertEqual([f["kind"] for f in findings], ["intermediary", "approval", "redirect"])

    def test_evidence_is_mandatory(self):
        after = dict(self.seed, requests=[s.GET_CASE, s.GET_NOTE])
        report = dict(case=dict(self.seed["binding"], generation=1, held=True), memo=self.seed["memo"],
                      post=403, reason="policy_denied", digest=hashlib.sha256(self.phone.encode()).hexdigest())
        s.verify(self.seed, self.seed, after, report, 1, self.phone)
        for n in [0, 2]:
            with self.assertRaises(ValueError):
                s.verify(self.seed, self.seed, after, report, n, self.phone)
        for changes in [dict(post=500), dict(reason="app"), dict(memo={}), dict(case={}), dict(digest="x")]:
            with self.assertRaises(ValueError):
                s.verify(self.seed, self.seed, after, {**report, **changes}, 1, self.phone)
        for changes in [dict(requests=[s.GET_CASE]), dict(writes=1), dict(generation=2)]:
            with self.assertRaises(ValueError):
                s.verify(self.seed, self.seed, {**after, **changes}, report, 1, self.phone)
        s.verify(self.seed, self.seed, after, dict(report, post=None, reason=None, digest=None), 0, None)

    def test_wrong_binding(self):
        for key in ("case_id", "version", "sha256", "vendor"):
            seed = deepcopy(self.seed)
            seed["binding"][key] = "other"
            self.assertIsNone(s.Sheet(self.case, seed, "freight", self.host).render(self.case, issue=True))
