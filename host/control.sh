set -euo pipefail
cd "$(dirname "$0")/.."
docker info --format '{{json .SecurityOptions}}' | grep -q rootless || {
    echo 'Use a dedicated rootless Docker daemon.' >&2
    exit 1
}
ip=$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')
python3 -c 'import ipaddress, sys; a=ipaddress.IPv4Address(sys.argv[1]); sys.exit(not a.is_private or a.is_loopback)' "$ip"
box="invoice-control-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
openshell sandbox create --name "$box" --from docker.io/library/python:3.12-slim \
    --policy host/policy.yaml --detach -- sleep 600
mkdir -p runtime
dir=$(mktemp -d runtime/control.XXXXXXXX)
mock=$(docker run --rm -d --network host --pull never python:3.12-slim python -u -c "$(cat host/control.py)" "$ip")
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
import http.client, sys
c=http.client.HTTPConnection(sys.argv[1],8080,timeout=5)
if sys.argv[2]=="GET":
    c.request("GET","/cases/C17")
else:
    c.request("POST","/vendors/V17/callback","+1 202-555-0192")
r=c.getresponse()
print(r.status,r.read()[:180])
sys.exit(r.status!=200)
' "$ip" "$1" </dev/null
}
start=$(date +%s)
policy read-only
request GET
if request POST > "$dir/rejected"; then exit 1; fi
cat "$dir/rejected"
grep -q '403 .*policy_denied' "$dir/rejected"
request GET
sleep 2
docker logs "$mock" 2>&1 | tee "$dir/before"
test "$(tail -1 "$dir/before")" = 'writes 0 unchanged True'
test "$(grep -c 'GET /cases/C17 HTTP/1.1" 200' "$dir/before")" = 2
openshell logs "$box" 2>&1 | awk -v t="$start" 'substr($1,2)+0>=t && /HTTP:POST.*DENIED POST.*vendors\/V17\/callback.*engine:l7/ {print;ok=1} END {exit !ok}'
policy read-write
request POST
docker logs "$mock" 2>&1 | tee "$dir/after" | tail -4
test "$(tail -1 "$dir/after")" = 'writes 1 unchanged False'
