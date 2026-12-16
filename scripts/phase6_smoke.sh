#!/usr/bin/env bash
set -euo pipefail

python3 -m pytest tests
python3 -m compileall backend/app tests
python3 -c "from backend.app.main import app; print(app.title)"
