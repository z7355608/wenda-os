# 开发与构建

个人使用请先看[在自己的电脑打开闻达](docs/LOCAL_START.md)。下列命令从项目根目录运行，推荐 Python 3.11。默认只在本机、单进程内使用。仓库中的阶段文档记录了当时的实现范围，当前启动路径和交互请以入口文档为准。

发行包中的 `先看闻达.html` 由构建脚本将模板、界面资源和合成回执内嵌生成。开发时修改 `samples/showcase/preview.html` 模板后需重新构建。

## 开发环境

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements/requirements-next.txt
python3 -B start.py --no-install --no-open --home .wenda-local --port 18080
```

如需自定义模型地址或验证开发 API，可单独使用 `bash scripts/dev_backend.sh`。开发服务沿用原有配置。切勿同时从两个入口打开同一数据库。

| 环境变量 | 开发服务默认值 |
| --- | --- |
| `WENDA_OS_HOST` 与 `WENDA_OS_PORT` | `127.0.0.1` 和 `18080` |
| `WENDA_OS_STATE_DB_PATH` | `data/wenda_os.sqlite3` |
| `WENDA_OS_GRAPH_DB_PATH` | `/tmp/wenda_os_phase2_graph.sqlite3` |
| `WENDA_OS_BACKUP_DIR` | `data/backups` |
| `WENDA_PAIR_DIR` | `outputs/trajectory` |
| `WENDA_KNOWLEDGE_MODEL` | 需显式指定本机已安装的模型名 |
| `WENDA_LOCAL_OLLAMA_URL` | `http://127.0.0.1:11434` |

`X-Wenda-User`、`X-Wenda-Workspace`、`X-Wenda-Project` 仅标记本地范围，不能用于身份认证。保留原开发服务时，建议显式配置独立的持久化图数据库和备份目录。备份全部工作数据时同时保留实验日志。

## 离线回归与真实模型验收

```sh
python3 -m pytest -q -rs tests
python3 -m compileall -q backend/app scripts tests start.py
```

pytest 使用临时存储。未设置模型名时，依赖真实推理的测试会标记跳过。固定 tokenizer、Temporal 开发服务、系统 OCR 也有各自的条件。不要把离线夹具测试计入模型正确率。

有本机模型后可按[示例说明](docs/SHOWCASE.md)重跑，或执行 `python3 -m tests.real_model_acceptance --model qwen3:8b`。运行前确认真实推理预算。独立包不含以往的本机运行日志。使用 tests/verify_real_evidence.py 时请用 --source 指定自己生成的推理回执。旧 `scripts/demo_phase6.sh` 会向已启动的开发 API 写入一个示例知识库和运行记录。

阅读页浏览器测试需要单独安装 Playwright、Chrome 和本地 `qwen3:8b`。在独立工作目录启动端口 18081 的服务。另开终端分别运行以下命令，使用 `samples/reader/` 中的两份合成交付说明。

```sh
WENDA_READER_RECEIPTS=outputs/reader-check node scripts/check_reader_flow.cjs
WENDA_NOTEBOOK_RECEIPTS=outputs/notebook-check node scripts/check_knowledge_workspace.cjs
```

第二项会写入测试对话、笔记和旧版聊天 JSON。完整源码树使用原版浏览器导出脚本，独立 ZIP 使用该消息数组格式直接测试导入。要验证重启恢复，停服后按原端口和工作目录重启，在第二条命令末尾加 `resume`。保留测试输出时请使用新的回执目录。

## 生成可独立解压的新版源码

```sh
python3 -B scripts/build_release.py --output dist/wenda-source.zip
```

构建只读公开源码、指定文档和合成样本。不会构建镜像、安装依赖、上传或发布。新增运行文件时先审查 `scripts/build_release.py` 及 `.dockerignore` 的允许范围。默认输出为 `dist/wenda-source.zip` 和 `dist/wenda-source.zip.sha256`。内容相同可重复执行，已有不同内容时请另选文件名。ZIP 固定路径、排序、权限与时间，内含逐文件的 `SHA256SUMS`。校验值用于核对内容，不能证明作者身份。

解压到空目录，切换到解压后的 `wenda/`，使用已安装依赖的 Python 检查包内清单、独立启动、工作区空库与示例资源。

```sh
python3 -B scripts/check_release.py
python3 -B scripts/build_release.py
```

第一条命令仅为检查启动随机回环端口和临时库，结束后退出并清理。在干净的 Python 环境中可加 `--bootstrap` 测试首次安装。这会访问所配置的包源。随后可用新环境去掉该选项复测。第二条命令在包内重新构建。相同源码的两份 ZIP 应当逐字节一致。独立包保留新版实现和测试，省略原版应用、个人工作目录、历史回执及权重。包根的 `conftest.py` 仅标注七个要求原版源码目录存在的测试为跳过。完整源码树不跳过这些路径检查。

## 维护独立仓库

仓库、完整开发目录和 ZIP 使用同一份构建规则。仓库只跟踪公开源码、示例和测试，构建时生成的离线预览页和校验清单只随 ZIP 分发。根目录的 `conftest.py` 由构建器生成，修改豁免名单时请同步构建器与该文件。开发目录额外保留原版和本地工作区，请勿整目录提交。默认在独立仓库中开发新版。

在 Actions 中手动运行 Wenda OS checks，选 `all` 或单独选择 `linux`、`windows`、`docker`。工作流只读源码，不发布文件，不用模型。检查解压后的 ZIP 时，向 `scripts/check_release.py --archive` 传入原 ZIP 的绝对路径可同时核对外部摘要和重新构建结果。

## 容器开发范围

`bash scripts/docker_smoke.sh` 构建本地镜像，在断网的验收容器内检查非 root 身份、空库、健康接口和示例。构建可能需要获取基础镜像和 Python 依赖。也可用 `docker compose up --build` 在宿主机回环地址查看 `/api/health/ready`，数据位于专用 Docker 卷。容器无法直接使用宿主机回环地址上的 Ollama，且浏览器通过容器端口转发时可能被本机同源检查拒绝。面向个人的实际阅读与核验请使用宿主机启动器。
