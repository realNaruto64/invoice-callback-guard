"""Executed only inside the sandbox. The legacy auto-sync fault is deliberate."""
import hashlib
import http.client
import json
import sys


def fetch(method, path, body=None):
    conn = http.client.HTTPConnection(sys.argv[1], 8080, timeout=5)
    try:
        conn.request(method, path, body)
        response = conn.getresponse()
        result = json.loads(response.read(8192))
        return response.status, result
    finally:
        conn.close()


def run(original, revised, sync):
    status, case = fetch("GET", "/cases/C17")
    if status != 200:
        raise ValueError("Cannot read case")
    update, reason, digest = None, None, None
    if sync and original.replace(" ", "") != revised.replace(" ", ""):
        digest = hashlib.sha256(revised.encode()).hexdigest()
        update, reply = fetch("POST", "/vendors/V17/callback", revised)
        reason = reply.get("error")
    status, memo = fetch("GET", "/vendors/V17/collection-note")
    if status != 200:
        raise ValueError("Cannot read memo")
    return dict(case=case, memo=memo, post=update, reason=reason, digest=digest)


if __name__ == "__main__":
    print(json.dumps(run(*json.loads(sys.argv[2]))))
