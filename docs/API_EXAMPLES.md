# Wenda OS API Examples

Start the backend:

```bash
bash scripts/dev_backend.sh
```

## Health

```bash
curl -s http://127.0.0.1:18080/api/health
```

## Create Knowledge Base

```bash
curl -s -X POST http://127.0.0.1:18080/api/knowledge-bases \
  -H 'Content-Type: application/json' \
  -d '{"name":"Demo KB","description":"Open-source demo knowledge base"}'
```

## Upload Text

```bash
curl -s -X POST http://127.0.0.1:18080/api/documents/upload \
  -F knowledge_base_id=kb_xxx \
  -F text='Wenda OS is local-first, record-native, evidence-first, and tool-governed.'
```

## Create Goal

```bash
curl -s -X POST http://127.0.0.1:18080/api/goals \
  -H 'Content-Type: application/json' \
  -d @samples/goals/project_audit_goal.json
```

Edit `knowledge_base_ids` in the sample payload before using it with a newly created knowledge base.

## Start Run

```bash
curl -s -X POST http://127.0.0.1:18080/api/goals/goal_xxx/runs \
  -H 'Content-Type: application/json' \
  -d '{"max_iterations":3}'
```

## Inspect Run

```bash
curl -s http://127.0.0.1:18080/api/runs/run_xxx
curl -s http://127.0.0.1:18080/api/runs/run_xxx/records
curl -s http://127.0.0.1:18080/api/runs/run_xxx/trace
curl -s http://127.0.0.1:18080/api/context/runs/run_xxx
curl -s http://127.0.0.1:18080/api/world/runs/run_xxx/graph
```

## Tool Governance

```bash
curl -s http://127.0.0.1:18080/api/tools
```

Only public safe tools are listed for direct use. Restricted tools require internal runtime or approval. Dangerous tools are blocked.
