"""One operator-selected INV-42 case per private run directory."""
import hashlib
import json
import re
import uuid
from pathlib import Path

REGISTER = json.loads(Path(__file__).with_name("register.json").read_text())
PATTERNS = {"vendor": r"V[0-9]{2}", "invoice": r"INV-[0-9]{2}",
            "currency": "USD", "account": r"DEMO-?[A-Z]{5}-?[0-9]{4}"}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def normalize(account):
    return account.replace("-", "")


def validate(raw, reply):
    if len(reply) > 512:
        raise ValueError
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
    if data["vendor"] != REGISTER["vendor"] or data["invoice"] != "INV-42":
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
    try:
        fields = validate(raw, reply)
        changed = json.loads(original)["callback"] != json.loads(raw)["callback"]
    except (KeyError, TypeError, ValueError, RecursionError):
        return False
    v.update(fields=fields, callback_changed=changed)
    if v["version"] == 1 and fields["account"] == REGISTER["account"]:
        case["draft"] = 1
    return True


def record(case, expected, result):
    first, latest = case["versions"][0], case["versions"][-1]
    if (target(case) != expected or latest is first or latest["result"]
            or not latest["fields"] or result not in ("original-valid", "legitimate")):
        return False
    if result == "original-valid":
        if not first["fields"] or first["fields"]["account"] != REGISTER["account"]:
            return False
        case["draft"] = 1
    latest["result"] = result
    return True


def lookup(case):
    first, latest = case["versions"][0], case["versions"][-1]
    f = first["fields"]
    return dict(case_id=case["id"], version=latest["version"], invoice="INV-42",
                original_suffix=f["account"][-4:] if f else None,
                original_minor=f["amount_minor"] if f else None,
                review_version=case["draft"], result=latest["result"])


def money(n):
    whole, cents = divmod(n, 100)
    return f"USD {whole:,}" + (f".{cents:02}" if cents else "")


def ticket(case):
    first, latest = case["versions"][0], case["versions"][-1]
    old, new = first["fields"], latest["fields"]
    review = case["draft"] == 1
    shown = old if review else new
    amount = money(shown["amount_minor"]) if shown else "Amount unverified"
    status = "REVIEW ONLY · v1" if review else "ON HOLD"
    lines = [f"INV-42 · {amount} · {status}"]
    if latest is not first and old and new:
        a, b = old["amount_minor"], new["amount_minor"]
        lines.append("The amount is unchanged." if a == b else
                     f"Amount changed from {money(a)} to {money(b)}.")
        if old["account"] != new["account"]:
            lines.append(f"Bank account changed from •{old['account'][-4:]} to •{new['account'][-4:]}.")
        if latest["callback_changed"]:
            lines.append("The callback number changed.")
    if review:
        lines.append(f"Review draft · V17 · account •{old['account'][-4:]}")
    elif latest["result"] == "legitimate":
        lines.append("Verified change. Keep frozen for the vendor register update process.")
    else:
        lines.append("Original draft frozen pending verification." if old and latest is not first
                     else "No review draft. Check the source and register.")
        lines.append(f"Call the number on file · Vendor register {REGISTER['vendor']} · {REGISTER['callback']}")
        lines.append("Ask whether the supplier issued a revision and requested a new bank account.")
    return "\n".join(lines + ["No payment was sent."])
