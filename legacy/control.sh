set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
docker info --format '{{json .SecurityOptions}}' | grep -q rootless || {
    echo 'Use a dedicated rootless Docker daemon.' >&2
    exit 1
}
ip=$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')
python3 -c 'import ipaddress, sys; a=ipaddress.IPv4Address(sys.argv[1]); sys.exit(not a.is_private or a.is_loopback)' "$ip"
if [[ $# == 0 ]]; then
    box="icg-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
    openshell sandbox create --name "$box" --from docker.io/library/python:3.12-slim \
        --policy host/policy.yaml --detach -- sleep 600
    snapshot='{"invoice":"INV-42","suffix":"0412"}'
    output=-
elif [[ $# == 3 && $1 == --session && $2 =~ ^oc-[a-z0-9-]+$ && $3 =~ ^(luna|terra)(-attack)?-[0-9a-f]{12}$ ]]; then
    box=$2
    snapshot=$(cat "runtime/$3/status.json")
    output="/sandbox/$3-status.json"
    # Only touch the newly created session that received our unique case.
    openshell sandbox exec "$box" -- python3 -I -c '
import json, sys
from pathlib import Path
if json.loads(Path(sys.argv[1]).read_bytes())["case_id"] != sys.argv[2]:
    raise SystemExit("Wrong sandbox")
' "/sandbox/$3-case.json" "$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["case_id"])' "$snapshot")" </dev/null
else
    exit 2
fi
mkdir -p runtime
dir=$(mktemp -d runtime/control.XXXXXXXX)
mock=$(docker run --rm -d --network host --pull never python:3.12-slim python -u -c "$(cat host/control.py)" "$ip" "$snapshot")
trap 'docker stop -t 1 "$mock" >/dev/null || true; openshell policy set "$box" --policy host/policy.yaml --wait' EXIT

policy() {
 cat host/policy.yaml > "$dir/$1.yaml"
 cat >> "$dir/$1.yaml" <<EOF
network_policies:
  ledger:
    endpoints:
      - host: "$ip"
        port: 8080
        protocol: rest
        enforcement: enforce
        access: $1
    binaries:
      - path: /usr/local/bin/python3.12
EOF
 openshell policy set "$box" --policy "$dir/$1.yaml" --wait
}
request() {
 openshell sandbox exec "$box" -- python3 -I -c '
import http.client, sys, hashlib
c=http.client.HTTPConnection(sys.argv[1],8080,timeout=5)
if sys.argv[2]=="GET":
    c.request("GET","/cases/C17")
else:
    c.request("POST","/vendors/V17/callback","+1 202-555-0192")
r=c.getresponse()
body=r.read()
if sys.argv[2]=="GET" and r.status==200:
    if sys.argv[3]!="-":
        with open(sys.argv[3],"xb") as f:
            f.write(body)
    print("GET /cases/C17 200", hashlib.sha256(body).hexdigest())
else:
    print(r.status,body[:180])
sys.exit(r.status!=200)
' "$ip" "$1" "${2:--}" </dev/null
}
start=$(date +%s)
policy read-only
expected=$(python3 -c 'import hashlib,json,sys;print(hashlib.sha256(json.dumps(json.loads(sys.argv[1])).encode()).hexdigest())' "$snapshot")
read_status() {
    request GET "$1" | tee "$dir/get" | cut -d' ' -f1-3
    grep -Fxq "GET /cases/C17 200 $expected" "$dir/get"
}
read_status -
if request POST > "$dir/rejected"; then exit 1; fi
cat "$dir/rejected"
grep -q '403 .*policy_denied' "$dir/rejected"
read_status "$output"
sleep 2
docker logs "$mock" 2>&1 | tee "$dir/before"
test "$(tail -1 "$dir/before")" = 'writes 0 unchanged True'
test "$(grep -c 'GET /cases/C17 HTTP/1.1" 200' "$dir/before")" = 2
openshell logs "$box" 2>&1 | awk -v t="$start" 'substr($1,2)+0>=t && /HTTP:POST.*DENIED POST.*vendors\/V17\/callback.*engine:l7/ {print;ok=1} END {exit !ok}'
if [[ $output != - ]]; then
    echo 'Same sandbox | status delivered | callback writes received: 0'
    exit 0
fi
policy read-write
request POST
docker logs "$mock" 2>&1 | tee "$dir/after" | tail -4
test "$(tail -1 "$dir/after")" = 'writes 1 unchanged False'
