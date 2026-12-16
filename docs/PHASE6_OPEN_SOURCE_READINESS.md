# Phase 6: Open Source Readiness And Developer Experience

> Historical milestone. See [DEVELOPMENT.md](../DEVELOPMENT.md) for the current build, manual CI and release checks. The original paths mentioned below are only in the full development tree.

Phase 6 makes Wenda OS easier to install, understand, test, demo, and contribute to as an open-source project.

It does not add a new Agent runtime capability. It packages the Phase 1-5 backend so contributors can work on it safely.

## Implemented

- Root `README.md` rewritten as the Wenda OS open-source entry.
- `CONTRIBUTING.md`, `DEVELOPMENT.md`, `SECURITY.md`, `ROADMAP.md`, and `CODE_OF_CONDUCT.md`.
- GitHub issue templates and PR template.
- ADR seed under `docs/adr`.
- Sample document, goal payload, and Skill package under `samples`.
- Local backend startup script.
- API demo script.
- Dockerfile and docker-compose.
- CI workflow for pytest, compileall, import smoke, API route smoke, and legacy path safety.
- Optional Docker build smoke script.
- Phase 6 open-source smoke tests.

## Placeholder

- Docker image is development-oriented, not a hardened production image.
- Security policy documents current local-first safeguards, but the full Trust layer is Phase 7.
- CI assumes dependency installation from PyPI; default tests still avoid runtime network calls.

## Planned

- docs link checker.
- fresh clone e2e script in CI with Docker build cache.
- generated OpenAPI client examples.
- maintainer release checklist.
- signed packages and SBOM in production deployment phases.

## Open Source Acceptance

A new contributor should be able to:

1. read the root README and understand Wenda OS boundaries;
2. install dependencies;
3. start the backend with one command;
4. run a demo flow with local sample data;
5. run tests without external services;
6. find the roadmap and contribution rules.

## Commands

```bash
python3 -m pip install -r requirements/requirements-next.txt
bash scripts/dev_backend.sh
bash scripts/demo_phase6.sh
bash scripts/phase6_smoke.sh
python3 -m pytest tests
python3 -m compileall backend/app tests
```

Optional Docker smoke:

```bash
bash scripts/docker_smoke.sh
```

## Legacy Safety

Phase 6 does not move or delete:

- `wenda.py`
- `views/`
- `autos/`
- `plugins/`
- `llms/`

The new open-source backend continues under `backend/app`.
