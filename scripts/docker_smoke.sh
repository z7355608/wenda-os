#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
image="${WENDA_OS_DOCKER_IMAGE:-wenda-os:local-check}"
docker build -t "$image" .

# Check the actual image command and anonymous data volume. Do not attach the
# developer's Compose volume, host folders, published ports, credentials or model.
container=""
cleanup() {
    if [[ -n "$container" ]]; then
        docker stop --time 10 "$container" >/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
container="$(docker run --detach --rm --network none --read-only --tmpfs /tmp \
    --mount type=volume,destination=/var/lib/wenda --cap-drop ALL \
    --security-opt no-new-privileges:true "$image")"
docker exec -i "$container" python3 - <<'PY'
import http.client
import json
import os
from pathlib import Path
import time


def read(path):
    connection = http.client.HTTPConnection("127.0.0.1", 18080, timeout=3)
    try:
        connection.request("GET", path, headers={"Sec-Fetch-Site": "same-origin"})
        response = connection.getresponse()
        assert response.status == 200, (path, response.status)
        return response.read()
    finally:
        connection.close()


assert os.getuid() != 0
assert not any(Path(name).exists() for name in ("outputs", ".git", ".env", "data", ".wenda-local", "tests"))
for name in ("docs/preview.png", "samples/showcase/cases.json", "requirements/requirements-handoff.txt",
             "scripts/verify_trl_handoff.py", "licence", "NOTICE.md"):
    assert Path(name).is_file(), name
deadline = time.monotonic() + 40
while True:
    try:
        ready = json.loads(read("/api/health/ready"))
        break
    except (OSError, http.client.HTTPException):
        if time.monotonic() >= deadline:
            raise
        time.sleep(.25)

assert ready["status"] == "ready"
for key in ("state", "graph"):
    expected = Path("/var/lib/wenda") / (key + ".sqlite")
    assert Path(ready["checks"][key + "_db"]["path"]) == expected and expected.is_file()
assert json.loads(read("/api/notebooks")) == []
assert json.loads(read("/console/assets/replay.json"))["cases"]
assert json.loads(read("/console/assets/wrong-answer.json"))["answer"]
for page in ("knowledge", "lab", "system", "chat", "recheck"):
    assert b"<html" in read("/console/" + page), page
print("OK: image command, isolated writable volume, readiness, console and replay")
PY
