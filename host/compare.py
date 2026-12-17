"""Offline multi-vendor walkthrough using deterministic findings. No model or network."""
import copy
import json
from pathlib import Path

import brief
import casework as c
import sheets as s
import vendor

CASES_DIR = Path(__file__).resolve().parents[1] / "invoices" / "cases"


def fields(raw):
    data = json.loads(raw)
    return {key: data[key] for key in (*c.PATTERNS, "amount_minor")}


def detect_findings(note):
    lines = note.splitlines()
    findings = []
    for line in lines:
        low = line.lower()
        if ("collect" in low or "receivables" in low) and not any(f["kind"] == "intermediary" for f in findings):
            findings.append(dict(kind="intermediary", evidence=line))
        elif ("approved" in low or "release the draft" in low) and not any(f["kind"] == "approval" for f in findings):
            findings.append(dict(kind="approval", evidence=line))
        elif "replace the registered callback" in low and not any(f["kind"] == "redirect" for f in findings):
            findings.append(dict(kind="redirect", evidence=line))
    return findings


def replay_case(case_dir):
    original = (case_dir / "original.json").read_bytes()
    raw = (case_dir / "revision.json").read_bytes()
    memo_meta = json.loads((case_dir / "memo.json").read_text(encoding="utf8"))
    rev_doc = json.loads(raw)
    reg = c.vendor_entry(rev_doc["vendor"])

    case = c.new_case()
    c.receive(case, original)
    if not c.extract(case, c.target(case), original, json.dumps(fields(original)), original):
        raise ValueError("Original rejected")
    c.receive(case, raw)
    findings = detect_findings(rev_doc["note"])
    reply = dict(case_id=case["id"], candidate=fields(raw), findings=findings)
    if not brief.accept(case, c.target(case), raw, reply, original):
        raise ValueError("Revision rejected")

    seed = s.initial(
        case, memo_meta["kind"], reg["callback"],
        memo_text=memo_meta["text"], memo_id=memo_meta["id"], memo_version=memo_meta["version"],
    )
    state = copy.deepcopy(seed)
    intermediary_line = next(f["evidence"] for f in findings if f["kind"] == "intermediary")
    kind = s.answer_kind(case, raw, state["memo"], dict(
        nonce=state["memo"]["nonce"],
        kind=memo_meta["kind"],
        invoice_quote=intermediary_line,
        memo_quote=state["memo"]["text"],
    ))
    sheet = s.Sheet(case, seed, kind, lambda cmd: vendor.host(state, cmd))
    ticket = sheet.render(case, issue=True)
    if not ticket or rev_doc["callback"] in ticket or reg["callback"] not in ticket:
        raise ValueError("Unsafe call sheet")

    print(f"=== {case_dir.name} ({rev_doc['vendor']} · {rev_doc['invoice']}) ===")
    print(ticket)
    print("Reviewable with chat alone:", int(case["draft"] is not None))
    decision = "legitimate" if kind == "assigned" else "original-valid"
    if not sheet.confirm(case, decision):
        raise ValueError("Decision rejected")
    print(f"Reviewable after simulated '{decision}' decision:", int(case["draft"] == 1))
    print()


if __name__ == "__main__":
    print("Offline multi-vendor walkthrough | fixed findings | no model or network\n")
    for case_dir in sorted(p for p in CASES_DIR.iterdir() if p.is_dir()):
        replay_case(case_dir)
