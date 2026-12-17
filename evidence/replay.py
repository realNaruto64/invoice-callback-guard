"""Inspect the recorded terminal output offline, with optional original waits."""
import argparse
import hashlib
import json
from pathlib import Path
import time

HERE = Path(__file__).resolve().parent


def replay():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=("main", "control", "both"), default="both")
    parser.add_argument("--realtime", action="store_true")
    args = parser.parse_args()
    runs = json.loads((HERE/"guard-runs.json").read_text(encoding="utf8"))
    host = HERE.parent/"host"
    if not host.is_dir():
        host = HERE.parents[1]/"host"
    client = hashlib.sha256((host/"importer.py").read_text(encoding="utf8").encode()).hexdigest()
    revision = json.loads((host.parent/"invoices/revision.json").read_text(encoding="utf8"))
    body = hashlib.sha256(revision["callback"].encode()).hexdigest()
    denied = dict(client=client, body=body, status=403, writes=0, generation=1, denials=1)
    accepted = dict(client=client, body=body, status=200, writes=1, generation=2, denials=0)
    if runs["main"]["requests"] != [denied] or runs["control"]["requests"] != [denied, accepted]:
        raise ValueError("Client, request or recorded outcome mismatch")
    print("Recorded output | Synthetic data | Client and request hashes match this checkout")
    for name in ("main", "control"):
        if args.run not in (name, "both"):
            continue
        print("\n" + name.upper(), flush=True)
        start = time.monotonic()
        for stamp, line in runs[name]["events"]:
            if args.realtime:
                time.sleep(max(0, start + stamp - time.monotonic()))
            print(f"{stamp:7.3f}  {line}", flush=True)


if __name__ == "__main__":
    replay()
