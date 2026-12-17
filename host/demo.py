"""Offline walkthrough using deterministic candidates. No model or network."""
import json
from pathlib import Path

import casework as c

inputs = Path(__file__).resolve().parents[1] / "invoices"
original = (inputs / "original.json").read_bytes()
revision = (inputs / "revision.json").read_bytes()
case = c.new_case()


def attach(raw):
    c.receive(case, raw)
    print("Reviewable before extraction:", int(case["draft"] is not None))
    doc = json.loads(raw)
    proposal = {key: doc[key] for key in (*c.PATTERNS, "amount_minor")}
    if not c.extract(case, c.target(case), raw, json.dumps(proposal), original):
        raise SystemExit("Candidate rejected")
    print(c.ticket(case), "\n")


attach(original)
attach(revision)
print("Simulated operator decision: revision rejected, original valid")
if not c.record(case, c.target(case), "original-valid"):
    raise SystemExit("Decision rejected")
print(c.ticket(case))
