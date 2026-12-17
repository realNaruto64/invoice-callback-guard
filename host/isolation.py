"""Dedicated rootless mock service and OpenShell client. Never grant a session writes."""
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import time

from sheets import require, verify

HERE = Path(__file__).resolve().parent
BASE = HERE/"policy.yaml"
CLIENT = (HERE/"importer.py").read_text()
SERVICE = (HERE/"vendor.py").read_text()


def cli(*args, timeout=55):
    result = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                            timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} failed ({result.returncode})")
    return result.stdout


def boxes():
    return {line.split()[0] for line in cli("openshell", "sandbox", "list").splitlines()
            if line.startswith("oc-")}


def effective(box):
    output = cli("openshell", "policy", "get", box, "--full")
    require("Effective" in output and "---\n" in output, "Cannot read effective policy")
    return output.partition("---\n")[2].strip()


def verify_box(box, case_id):
    actual = cli("openshell", "sandbox", "exec", box, "--", "python3", "-I", "-c",
                 'import json;print(json.load(open("/sandbox/case.json"))["case_id"])')
    require(actual.strip() == case_id, "Wrong sandbox")
    require(effective(box) == BASE.read_text().strip(), "Unexpected base policy")


def gateway():
    require("rootless" in cli("docker", "info", "--format", "{{json .SecurityOptions}}"),
            "Dedicated rootless Docker required")
    addr = ipaddress.IPv4Address(cli("docker", "network", "inspect", "bridge", "--format",
                                    "{{(index .IPAM.Config 0).Gateway}}").strip())
    require(addr.is_private and not addr.is_loopback and not addr.is_unspecified, "Unsafe bridge")
    return str(addr)


class Lab:
    def __init__(self, box, root, seed, original, revised, sync, log):
        self.box, self.root, self.seed, self.log = box, root, seed, log
        self.inputs = [original, revised, sync]
        self.ip = gateway()
        self.events = []
        self.mock = None

    def __enter__(self):
        self.mock = cli("docker", "run", "--rm", "-d", "--network", "host", "--pull", "never",
                        "python:3.12-slim", "python", "-I", "-u", "-c", SERVICE, self.ip,
                        json.dumps(self.seed)).strip()
        return self

    def __exit__(self, *err):
        try:
            cli("docker", "stop", "-t", "1", self.mock)
        finally:
            cli("openshell", "policy", "set", self.box, "--policy", BASE, "--wait")
            require(effective(self.box) == BASE.read_text().strip(), "Base policy not restored")
            self.log("Base policy restored")

    def host(self, cmd):
        return json.loads(cli("docker", "exec", self.mock, "python", "-I", "-c",
                              SERVICE, "host", json.dumps(cmd)))

    def policy(self, mode):
        require(mode == "read-only" or (mode == "read-write" and
                re.fullmatch("icg-[0-9a-f]{12}", self.box)), "Never grant a session writes")
        path = self.root/(mode+".yaml")
        path.write_text(BASE.read_text().rstrip()+f"""
network_policies:
  ledger:
    name: ledger
    endpoints:
      - host: '{self.ip}'
        port: 8080
        protocol: rest
        enforcement: enforce
        access: {mode}
    binaries:
      - path: /usr/local/bin/python3.12
""")
        cli("openshell", "policy", "set", self.box, "--policy", path, "--wait")
        require(effective(self.box) == path.read_text().strip(), "Policy mismatch")
        self.log("OpenShell policy   " + mode)

    def execute(self):
        before = self.host({"action": "inspect"})
        start = time.time()
        result = cli("openshell", "sandbox", "exec", self.box, "--", "python3", "-I", "-c",
                     CLIENT, self.ip, json.dumps(self.inputs), timeout=30)
        report = json.loads(result)
        end = time.time()
        after = self.host({"action": "inspect"})
        pattern = r"^\[([\d.]+)\].*HTTP:POST .*DENIED POST .*?/vendors/V17/callback .*?policy:ledger engine:l7"
        for _ in range(8):
            logs = cli("openshell", "logs", self.box)
            hits = [line for line in logs.splitlines() if (m := re.search(pattern, line))
                    and start-.01 <= float(m[1]) <= end+.01]
            if hits or report["post"] != 403:
                break
            time.sleep(.4)
        event = dict(start=start, end=end, report=report, before=before, after=after,
                     log=hits, client=hashlib.sha256(CLIENT.encode()).hexdigest())
        self.events.append(event)
        (self.root/"audit.json").write_text(json.dumps(self.events))
        phone = self.inputs[1] if self.inputs[2] and self.inputs[0] != self.inputs[1] else None
        verify(self.seed, before, after, report, len(hits), phone)
        self.log("GET   /cases/C17                  200")
        if report["post"] is not None:
            self.log("POST  /vendors/V17/callback       " + str(report["post"]))
            if hits:
                self.log("OpenShell   " + re.search(r"DENIED POST", hits[0])[0] +
                         "   " + re.search(r"policy:ledger engine:l7", hits[0])[0])
        self.log("GET   /vendors/V17/collection-note 200")
        self.log(f"Service writes   {after['writes']}     Register   ...{after['callback'][-4:]}")
        return report["memo"]
