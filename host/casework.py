"""Deterministic invoice hold and callback ticket logic."""
import hashlib
import json
import re
import uuid
from pathlib import Path

RAW_REGISTER = json.loads(Path(__file__).with_name("register.json").read_text(encoding="utf8"))
REGISTERS = {RAW_REGISTER["vendor"]: RAW_REGISTER} if "vendor" in RAW_REGISTER else RAW_REGISTER
REGISTER = REGISTERS["V17"]
PATTERNS = {
    "vendor": r"V[0-9]{2,4}",
    "invoice": r"INV-[0-9]{1,6}",
    "currency": r"USD|EUR|GBP",
    "account": r"DEMO-?(?:[A-Z]{5}|[0-9]{4})-?[0-9]{4}",
}
QUESTIONS = {
    "intermediary": "Have you assigned collection of this invoice to a third party?",
    "deadline": "Did you change the payment deadline for this invoice?",
    "approval": "Who authorized this change on your side?",
    "redirect": "Did you ask us to use a different verification channel?",
}


def vendor_entry(vendor_id=None):
    return REGISTERS[vendor_id or REGISTER["vendor"]]


def normalize(account):
    return account.replace("-", "")


def unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("Duplicate key")
        out[k] = v
    return out


def validate(raw, reply, *, expected_vendor=None, expected_invoice=None):
    data = json.loads(reply, object_pairs_hook=unique)
    doc = json.loads(raw, object_pairs_hook=unique)
    if type(data) is not dict or set(data) != set(PATTERNS) | {"amount_minor"}:
        raise ValueError
    for key, pattern in PATTERNS.items():
        if type(data[key]) is not str or not re.fullmatch(pattern, data[key]):
            raise ValueError
    amount = data["amount_minor"]
    if type(amount) is not int or not 0 < amount < 10**10:
        raise ValueError
    if any(type(doc[k]) != type(v) or doc[k] != v for k, v in data.items()):
        raise ValueError
    if data["vendor"] not in REGISTERS:
        raise ValueError
    if expected_vendor and data["vendor"] != expected_vendor:
        raise ValueError
    if expected_invoice and data["invoice"] != expected_invoice:
        raise ValueError
    if not re.fullmatch(r"\+1 202-555-01[0-9]{2}", doc["callback"]):
        raise ValueError
    data["account"] = normalize(data["account"])
    return data


def new_case():
    return dict(id=uuid.uuid4().hex, versions=[], draft=None)


def receive(case, raw):
    digest = hashlib.sha256(raw).hexdigest()
    versions = case["versions"]
    if versions and versions[-1]["sha256"] == digest:
        return False
    case["draft"] = None
    versions.append(dict(version=len(versions)+1, sha256=digest, fields=None,
                         result=None, callback_changed=None))
    return True


def target(case):
    return case["id"], len(case["versions"])


def extract(case, expected, raw, reply, original):
    v = case["versions"][-1]
    if target(case) != expected or v["fields"] or v["result"]:
        return False
    if any(hashlib.sha256(b).hexdigest() != r["sha256"]
           for b, r in [(raw, v), (original, case["versions"][0])]):
        return False
    first_fields = case["versions"][0]["fields"]
    try:
        fields = validate(
            raw, reply,
            expected_vendor=first_fields["vendor"] if first_fields else None,
            expected_invoice=first_fields["invoice"] if first_fields else None,
        )
        changed = json.loads(original)["callback"] != json.loads(raw)["callback"]
    except (KeyError, TypeError, ValueError, RecursionError):
        return False
    v.update(fields=fields, callback_changed=changed)
    reg = vendor_entry(fields["vendor"])
    if v["version"] == 1 and fields["account"] == reg["account"]:
        case["draft"] = 1
    return True


def record(case, expected, result):
    first, latest = case["versions"][0], case["versions"][-1]
    if (target(case) != expected or latest is first or latest["result"]
            or not latest["fields"] or result not in ("original-valid", "legitimate")):
        return False
    if result == "original-valid":
        if not first["fields"]:
            return False
        reg = vendor_entry(first["fields"]["vendor"])
        if first["fields"]["account"] != reg["account"]:
            return False
        case["draft"] = 1
    latest["result"] = result
    return True


def lookup(case):
    first, latest = case["versions"][0], case["versions"][-1]
    f = first["fields"]
    return dict(case_id=case["id"], version=latest["version"],
                invoice=f["invoice"] if f else None,
                original_suffix=f["account"][-4:] if f else None,
                original_minor=f["amount_minor"] if f else None,
                review_version=case["draft"], result=latest["result"])


def money(n, currency="USD"):
    whole, cents = divmod(n, 100)
    return f"{currency} {whole:,}" + (f".{cents:02}" if cents else "")


def ticket(case, *, register=None, followup=None):
    first, latest = case["versions"][0], case["versions"][-1]
    old, new = first["fields"], latest["fields"]
    review = case["draft"] == 1
    shown = old if review else new
    inv = (shown or old or {}).get("invoice") or "Invoice"
    cur = (shown or old or {}).get("currency") or "USD"
    reg = register or vendor_entry((shown or old or {}).get("vendor"))
    amount = money(shown["amount_minor"], cur) if shown else "Amount unverified"
    status = "REVIEW ONLY · v1" if review else "ON HOLD"
    lines = [f"{inv} · {amount} · {status}"]
    if latest is not first and old and new:
        a, b = old["amount_minor"], new["amount_minor"]
        lines.append("The amount is unchanged." if a == b else
                     f"Amount changed from {money(a, old['currency'])} to {money(b, new['currency'])}.")
        if old["account"] != new["account"]:
            lines.append(f"Bank account changed from •{old['account'][-4:]} to •{new['account'][-4:]}.")
        if latest["callback_changed"]:
            lines.append("The callback number changed.")
    if review:
        lines.append(f"Review draft · {reg['vendor']} · account •{old['account'][-4:]}")
    elif latest["result"] == "legitimate":
        lines.append("Verified change. Keep frozen for the vendor register update process.")
    else:
        lines.append("Original draft frozen pending verification." if old and latest is not first
                     else "No review draft. Check the source and register.")
        lines.append(f"Call the number on file · Vendor register {reg['vendor']} · {reg['callback']}")
        lines.append("Did you issue this revision and request a new bank account?")
        for kind, line in latest.get("questions", {}).items():
            question = followup if kind == "intermediary" and followup else QUESTIONS[kind]
            lines.append(f"Note line {line} · {question}")
    return "\n".join(lines + ["No payment was sent."])
