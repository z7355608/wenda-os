# 闻达 Wenda OS

**合同改版后，验收期限到底是 37 天，还是 58 天？**

闻达让你在自己的电脑上对读两版文件。点开回答里的数字就能回到原文，看到它属于哪一版、哪一行。发现错误，可以记下理由，用同样的材料和问题再验一次。

[English](README-en.md) · [三分钟体验](docs/SHOWCASE.md) · [本机启动](docs/LOCAL_START.md) · [贡献指南](CONTRIBUTING.md) · [AGPL v3](licence) · [源自开源项目「闻达」](NOTICE.md)

![闻达在同名文件的第 3 行标出 37 天与 58 天](docs/preview.png)

## Quick Start

**只想先看效果？** 在源码目录运行 `python3 -B scripts/build_release.py`，或直接使用已有的源码包。解压 `dist/wenda-source.zip` 中的 `wenda/` 目录，双击 `先看闻达.html`，可离线切换四个真实回放并查看运行过程。这个文件不读取个人资料，也不需要 Python。

要使用自己的资料，请在项目目录运行以下命令，建议使用 Python 3.11。macOS 也可双击 `启动闻达.command`，Windows 可使用 `start.cmd`。

```sh
python3 start.py
```

首次缺少依赖时，启动器在专用虚拟环境安装。浏览器自动打开[本机工作台](http://127.0.0.1:18080/console)，端口冲突时以终端为准。数据保存在独立的 `.wenda-local/` 中。用完按 Ctrl+C 退出。

**没有模型也可以试。** 首屏展示四个用本机模型跑过的合成案例。点「纠错回放」，看看一条确实存在的餐费规定，怎样误导了关于交通补助的回答。回放和现场运行分别标识。

**想换成自己的数字？** 已装 Ollama 和本地对话模型时，在 macOS 双击 `启动闻达与本机模型.command` 或运行 `python3 start.py --with-ollama`。若 Ollama 已在运行可直接用普通启动器。启动器优先选择 `qwen3:8b`，也可使用 `python3 start.py --model 你的本机模型名`。在「版本对读」改动天数，点击「用新数字核验」，再点任意引用。模型不可用时会明确告知，不会代为下载权重或切换到云端。

## 答错了，问题出在哪一步？

我们给本机模型一道运费题。它没读材料就回答「不包含」，还引用了一个不存在的观察记录。闻达留住了这次错误。直接给同一个模型看「总价四百元已包含运输费用」后，它答对了。你可以[用自己的模型重跑这个实验](docs/DIAGNOSIS.md)，看模型有没有去找证据、证据到手后能不能用对。

## 从一个问题开始

| 你想做什么 | 从哪里开始 |
| --- | --- |
| 对读两版合同、追问、存笔记 | [知识工作区](docs/LOCAL_KNOWLEDGE_WORKSPACE.md)，支持 TXT、Markdown、HTML、PDF、DOCX 和可选[扫描识别](docs/OCR.md) |
| 在本地资料中找到某条约定 | [检索原文](docs/SEARCH.md)，全文检索或使用本机向量模型进行混合检索 |
| 不上传文件直接对话，导入原版聊天，使用写作、摘要、改写模板 | [自由对话](docs/LOCAL_CHAT.md) |
| 判断回答是否切题，固定预期并再次验证 | [纠错与复验](docs/RECHECK.md)，保留原回答，模型看不到人工预期 |
| 检查一个模型有没有先读材料，也可添加第二个模型对照 | [模型实验室](docs/TASK_IMPROVEMENT_WORKBENCH.md)，另有[样本审核与训练数据交付](docs/TRAINING_HANDOFF_P1.md) |
| 让本机 Agent 查询指定项目 | [只读 MCP 工具](docs/EXTENSIONS.md)，由使用者指定项目范围 |
| 回看检索、上下文、模型调用、评测与决策 | 系统管理 `/console/system` 或本机 API 文档 `/api/docs` |

## 适用范围

**1.0.0-rc.2 · 本地单用户候选版**。优先用于个人阅读、资料核验和可复现实验。长文核验只覆盖入选片段，引用正确也可能用错条件。扫描页请回看原件。资料和笔记不会自动进入模型实验室。快捷启动器仅使用本机模型。开发服务须显式配置中转并逐次确认，才能运行远程对照。数据包可供外部训练程序读取，闻达本身不执行训练。

原版 `wenda.py`、`views/`、`autos/`、`llms/`、`plugins/` 在完整开发目录保留。独立源码包只收录新版。旧聊天可导入，旧 JavaScript、旧向量库、外部搜索插件和旧模型驱动不会被自动加载。多用户公网部署、任意脚本执行和自动更新模型权重均不在本版支持范围内。

## 开发与复验

[两组核验挑战](docs/CHALLENGE.md)保留首次错误和修正记录，可在自己的模型上重跑。先按[开发说明](DEVELOPMENT.md)准备环境。若使用启动器生成的虚拟环境，在 macOS 或 Linux 先执行 `. .venv-wenda/bin/activate`。

```sh
python3 -m pytest -q -rs tests
python3 -B scripts/build_release.py
```

默认回归可离线运行。显式设置 `WENDA_KNOWLEDGE_MODEL` 才会运行本机模型集成测试。希望贡献新案例，可从 [四个合成样本](samples/showcase/cases.json) 开始，提交问题、资料、应该支持的行号或应该拒答的理由。请勿提交个人资料、历史运行库、模型密钥或私有日志。

应用位于 `backend/app`。详细说明见 [开发与验收](DEVELOPMENT.md)、[数据边界](SECURITY.md)、[路线图](ROADMAP.md)。
