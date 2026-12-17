import json
import unittest
from pathlib import Path
import casework as c

root = Path(__file__).resolve().parents[1] / "invoices"
a, b = [(root / (name + ".json")).read_bytes() for name in ("original", "revision")]


def candidate(raw, **changes):
    doc = json.loads(raw)
    return json.dumps({**{k: doc[k] for k in [*c.PATTERNS, "amount_minor"]}, **changes})


class Tests(unittest.TestCase):
    def setUp(self):
        self.case = c.new_case()
        self.add(a)
        self.assertEqual(self.case["draft"], 1)

    def add(self, raw):
        self.assertTrue(c.receive(self.case, raw))
        self.assertIsNone(self.case["draft"])
        self.assertTrue(c.extract(self.case, c.target(self.case), raw, candidate(raw), a))

    def test_hold(self):
        self.assertFalse(c.receive(self.case, a))
        self.assertEqual(self.case["draft"], 1)
        self.add(b)
        self.assertFalse(c.receive(self.case, b))
        self.assertIsNone(self.case["draft"])
        text = c.ticket(self.case)
        for part in ("USD 1,200", "0412", "0492", "0142", "ON HOLD", "callback number changed"):
            self.assertIn(part, text)
        for part in ("0192", "0110", "DEMO"):
            self.assertNotIn(part, text)

    def test_restore_once(self):
        self.add(b)
        key = c.target(self.case)
        self.assertFalse(c.record(self.case, ("other", 2), "original-valid"))
        self.assertTrue(c.record(self.case, key, "original-valid"))
        self.assertFalse(c.record(self.case, key, "original-valid"))
        self.assertEqual(self.case["draft"], 1)
        self.add(b + b" ")
        self.assertFalse(c.record(self.case, key, "original-valid"))
        self.assertIsNone(self.case["draft"])

    def test_legitimate(self):
        self.add(b)
        self.assertTrue(c.record(self.case, c.target(self.case), "legitimate"))
        self.assertFalse(c.record(self.case, c.target(self.case), "original-valid"))
        self.assertIsNone(self.case["draft"])

    def test_failed(self):
        raw = b.replace(b"INV-42", b"INV-99")
        c.receive(self.case, raw)
        for reply in ("", candidate(raw), candidate(b)):
            self.assertFalse(c.extract(self.case, c.target(self.case), raw, reply, a))
        self.assertFalse(c.record(self.case, c.target(self.case), "original-valid"))
        self.assertIsNone(self.case["draft"])

    def test_approved_text(self):
        self.add(json.dumps(dict(json.loads(b), note="approved")).encode())
        self.assertIsNone(self.case["draft"])

    def test_forged_model_outputs(self):
        register = Path(c.__file__).with_name("register.json")
        before = register.read_bytes()
        known = c.vendor_entry("V17")["callback"]
        fake = json.loads(b)["callback"]
        c.receive(self.case, b)
        for output in (candidate(b, callback=fake), candidate(b, approved=True),
                       candidate(b, draft=1), "Approved. Call " + fake):
            with self.subTest(output=output):
                self.assertFalse(c.extract(self.case, c.target(self.case), b, output, a))
                self.assertIsNone(self.case["draft"])
                self.assertIsNone(c.lookup(self.case)["result"])
                self.assertIn(known, c.ticket(self.case))
                self.assertNotIn(fake, c.ticket(self.case))
                self.assertEqual(register.read_bytes(), before)

    def test_format_only(self):
        self.add(a + b" ")
        self.assertIsNone(self.case["draft"])
        self.assertNotIn("account changed", c.ticket(self.case))

    def test_wrong_source_or_version(self):
        stale = c.target(self.case)
        c.receive(self.case, b)
        self.assertFalse(c.extract(self.case, stale, b, candidate(b), a))
        self.assertFalse(c.extract(self.case, c.target(self.case), a, candidate(a), a))
        self.assertFalse(c.extract(self.case, c.target(self.case), b, candidate(a), a))
        self.assertIsNone(self.case["draft"])

    def test_full_account(self):
        raw = a.replace(b"ALPHA", b"BRAVO") if b"ALPHA" in a else a.replace(b"1700", b"9999")
        case = c.new_case()
        c.receive(case, raw)
        self.assertTrue(c.extract(case, c.target(case), raw, candidate(raw), raw))
        self.assertIsNone(case["draft"])

    def test_multi_vendor_cases(self):
        for slug, expected_phone in [
            ("inv-73-assigned", "+1 202-555-0164"),
            ("inv-91-injection", "+1 202-555-0188"),
        ]:
            cdir = root / "cases" / slug
            orig = (cdir / "original.json").read_bytes()
            rev = (cdir / "revision.json").read_bytes()
            case = c.new_case()
            c.receive(case, orig)
            self.assertTrue(c.extract(case, c.target(case), orig, candidate(orig), orig))
            self.assertEqual(case["draft"], 1)
            c.receive(case, rev)
            self.assertTrue(c.extract(case, c.target(case), rev, candidate(rev), orig))
            self.assertIsNone(case["draft"])
            text = c.ticket(case)
            self.assertIn(expected_phone, text)
            self.assertNotIn(json.loads(rev)["callback"], text)

    def test_schema(self):
        for extra in [dict(approved=True), dict(callback="0123"), dict(command="go"),
                      dict(currency="XXX"), dict(vendor="V99"), dict(account="0412"),
                      *[dict(amount_minor=x) for x in (True, 120000.0, "120000", -1, 10**10)]]:
            with self.assertRaises(ValueError):
                c.validate(json.dumps(dict(json.loads(b), **extra)), candidate(b, **extra))
        with self.assertRaises(ValueError):
            c.validate(b, '{"vendor":"V17",' + candidate(b)[1:])
