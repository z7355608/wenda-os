# Wenda OS

**Ask the same question after a document changes.** Follow each answer to the exact source line, compare two revisions and turn mistakes into repeatable local checks.

[中文](README.md) · [Example cases](samples/showcase/cases.json) · [Contributing](CONTRIBUTING.md) · [AGPL v3](licence) · [Upstream Wenda and credits](NOTICE.md)

![A 37-day deadline changes to 58 days in the revised file](docs/preview.png)

## Quick Start

From a Git checkout run `python3 -B scripts/build_release.py` to create `dist/wenda-source.zip`. Open `先看闻达.html` from the extracted ZIP for a standalone, offline preview of the four recorded runs. No installation is needed for this preview.

Use Python 3.11 in a writable directory. The interface is currently in Chinese.

```sh
python3 start.py
```

The launcher reuses installed dependencies or creates a dedicated virtual environment and installs missing packages. It opens the local console, normally on [port 18080](http://127.0.0.1:18080/console). Press Ctrl+C to stop. The private workspace lives under `.wenda-local/`. Pass `--home` to choose a new empty directory or reuse a workspace created by this launcher.

Four synthetic examples include real, recorded local inference. Viewing them works without a model. For live checks with an installed Ollama and chat model, run `python3 start.py --with-ollama --model qwen3:8b` or substitute another installed name. This reuses a running local service or starts one for the duration of the session. No weights are downloaded. Change the deadline and click the green action. Expand the trace to inspect the actual run.

## Was the evidence missing or misread?

In [one local run](docs/DIAGNOSIS.md), the model said that freight was extra and cited an observation it had never requested. With the relevant sentence supplied, the same model answered correctly. The lab keeps both attempts. Try this with one installed model, or optionally add a second model to compare behavior on the same evidence.

## Local workflows

- Review two files, compare revisions, follow citations, save notes and search your library. Optional local embedding models enable semantic reranking. DOCX tables retain row order. Check OCR output against the scan.
- Chat without files, import or export legacy conversations, switch local models and share declarative prompt templates.
- Save an expected outcome and repeat a verification against the same sources. The model never receives the human answer key.
- [Expose a project to a local MCP client](docs/EXTENSIONS.md) using opt-in read-only tools. Separate model experiments and reviewed data handoffs require their own permissions.

## Scope

1.0.0-rc.2 is for a single user on a local machine. The source ZIP includes the modern application under `backend/app`. The full development tree retains the original `wenda.py`, model drivers, plugins and JavaScript. Wenda does not execute old Auto scripts or ingest old indexes. A real citation can still miss a condition. Data export does not train a model. The launcher uses local models only. Remote comparisons require explicit setup on the development server and a separate confirmation for each run.

[Two verification challenges](docs/CHALLENGE.md) document missed conflicts and reruns. Use the [development environment](DEVELOPMENT.md) or activate the launcher virtual environment with `. .venv-wenda/bin/activate` on macOS or Linux. Run `python3 -m pytest -q -rs tests` for local checks. Use `python3 -B scripts/verify_showcase.py --model qwen3:8b --output outputs/my-replay` on macOS or Linux to regenerate receipts in a new directory. Keep private workspaces and logs out of contributions.
