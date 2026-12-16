#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${WENDA_OS_BASE_URL:-http://127.0.0.1:18080}"
SAMPLE_DOC="samples/knowledge/wenda_os_phase6_sample.md"

if ! curl -fsS "${BASE_URL}/api/health" >/dev/null; then
  echo "Wenda OS backend is not reachable at ${BASE_URL}."
  echo "Start with an installed model, e.g. WENDA_KNOWLEDGE_MODEL=qwen3:8b bash scripts/dev_backend.sh"
  exit 1
fi

curl -fsS "${BASE_URL}/api/models/health-check" -H 'Content-Type: application/json' -d '{}' |
  python3 -c 'import json, sys
health = json.load(sys.stdin)
if not health["ok"] or health["provider"] not in ("ollama", "compatible"):
    sys.exit("Private model unavailable: " + health["details"].get("reason", "check configuration"))
print("model", health["provider"], health["details"]["model"])'

KB_JSON="$(curl -fsS -X POST "${BASE_URL}/api/knowledge-bases" \
  -H 'Content-Type: application/json' \
  -d '{"name":"Phase 6 Demo KB","description":"Open-source demo knowledge base"}')"
KB_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["knowledge_base_id"])' <<<"${KB_JSON}")"

DOC_JSON="$(curl -fsS -X POST "${BASE_URL}/api/documents/upload" \
  -F "knowledge_base_id=${KB_ID}" \
  -F "file=@${SAMPLE_DOC};type=text/markdown")"
DOC_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["document_id"])' <<<"${DOC_JSON}")"

GOAL_JSON="$(python3 -c 'import json,sys; p=json.load(open("samples/goals/project_audit_goal.json")); p["knowledge_base_ids"]=[sys.argv[1]]; print(json.dumps(p, ensure_ascii=False))' "${KB_ID}")"
GOAL_RESPONSE="$(curl -fsS -X POST "${BASE_URL}/api/goals" \
  -H 'Content-Type: application/json' \
  -d "${GOAL_JSON}")"
GOAL_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["goal_id"])' <<<"${GOAL_RESPONSE}")"

RUN_JSON="$(curl -fsS -X POST "${BASE_URL}/api/goals/${GOAL_ID}/runs" \
  -H 'Content-Type: application/json' \
  -d '{"max_iterations":3,"must_include":["private knowledge","outdated","auditable system"]}')"
RUN_ID="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["run_id"])' <<<"${RUN_JSON}")"

echo "knowledge_base_id=${KB_ID}"
echo "document_id=${DOC_ID}"
echo "goal_id=${GOAL_ID}"
echo "run_id=${RUN_ID}"
echo
echo "chunks: ${BASE_URL}/api/documents/${DOC_ID}/chunks"
echo "records: ${BASE_URL}/api/runs/${RUN_ID}/records"
echo "trace: ${BASE_URL}/api/runs/${RUN_ID}/trace"
echo "context: ${BASE_URL}/api/context/runs/${RUN_ID}"
echo "world graph: ${BASE_URL}/api/world/runs/${RUN_ID}/graph"
echo "evidence: ${BASE_URL}/api/evidence/runs/${RUN_ID}"
echo "eval: ${BASE_URL}/api/evals/runs/${RUN_ID}"
echo "snapshot: ${BASE_URL}/api/world/runs/${RUN_ID}/snapshot"
python3 -c 'import json, sys
run = json.load(sys.stdin)
print(run["final_answer"])
if run["status"] != "completed":
    sys.exit(run["failure_reason"] or run["stop_condition"])' <<<"${RUN_JSON}"
