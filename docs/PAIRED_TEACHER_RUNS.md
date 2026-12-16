# 模型实验室与历史运行

[中文任务工作台](TASK_IMPROVEMENT_WORKBENCH.md) 位于 `/console/lab`。新建任务使用本机 Ollama，只有一个模型也能完成自主执行和同证据诊断。需要对照时再选一个不同模型。单题结果只说明本次任务的表现，不做通用能力排名。

## 阅读已有记录

原 `/console/pairs?run=...` 链接继续打开当前工作台。旧备份恢复和报价任务归入“历史验收样例”，不作为用户材料任务直接交付。新安装不含个人运行、历史请求或签收。刷新可以继续查看已提交的运行，进程中断不会自动重试。

在本地实验目录中查找含 `trajectory.sqlite` 的运行文件夹，将路径赋给 `P`。下面的报告命令读取原始账本并更新该目录的报告文件，不发网络请求。`export` 不加 `--write` 只核算可导出的样本数。

```sh
P=outputs/trajectory/your-existing-run
python3 -m backend.app.trajectory report "$P"
python3 -m backend.app.trajectory report "$P" --blind --swap
python3 -m backend.app.trajectory export "$P"
```

- 在 `report.html` 中按编号展开请求、取证和响应。`report.json` 提供结构化数据，`review-queue.json` 是待审队列。
- 盲评报告 `blind.html` 隐藏界面中的模型名称，并支持双模型换边。原始输出仍可能包含身份线索。请妥善保管审计文件，不要提交到公开仓库。
- 历史恢复案例中，两侧曾因直接探测或先读说明而使用不同的步骤数。另一次实验中，模型用 Markdown 围栏包裹了 JSON。尽管围栏内四项核验和引用均正确，原始动作仍未通过严格协议。审核者去除围栏、追加纠正后，通过了同一输入和验证器的复验。人改目标与模型自主通过分别记录，复验不授予训练许可。

## 在本机运行内置任务

先以 `ollama list` 查看本机已有的对话模型，将完整标识填入 `LOCAL_MODEL`。选择一个尚不存在的新运行目录，确认本次调用后执行。

```sh
python3 -m backend.app.trajectory run outputs/trajectory/local-quote-01 \
  --task quote-review-v1 --left "$LOCAL_MODEL" --allow-local
```

如有另一个已安装的对话模型，可在上述命令中增加 `--right "$SECOND_MODEL"`。不传 `--right` 时只记录实际运行的一侧。默认每侧最多 3 次自主请求和 1 次同证据诊断，每次最多请求 1200 个输出 token，无自动重试。未安装、限额和工具故障分别留档，无模拟回退。

- `quote-review-v1` 以确定性算术核对示例报价。
- `restore-review-v1` 在隔离的临时数据库和备份副本中执行实际恢复逻辑，检查恢复前后持久层与已启动进程可见的状态。实验目录保留内置夹具种子与哈希，便于重放。
- 扩展内置任务见 `backend/app/trajectory/tasks.py`。固定输入、工具和独立验证器，不执行模型返回的代码、任意路径或命令。

## 兼容中转配置

默认关闭。常规 `start.py` 启动会清理中转配置。仅当可信操作者已核对服务商、费用、材料外发许可和账户权限后，可在单独管理的服务进程中设置下列环境变量，并按[工作台说明](TASK_IMPROVEMENT_WORKBENCH.md#启动与验收)直接运行单进程 uvicorn。只绑定回环地址并禁用代理头。

| 环境变量 | 限制 |
| --- | --- |
| `WENDA_LAB_RELAY_HOST` | 仅一个可信 DNS 域名，不含协议、用户信息、端口、路径、查询参数或 IP |
| `WENDA_LAB_RELAY_MODELS` | 逗号分隔的允许模型标识，至少一个 |
| `WENDA_LAB_RELAY_KEY` | 可选。缺省时由本机页面或 CLI 无回显提示逐次读取，勿放入命令参数、代码或版本库 |

域名或模型列表缺失、无效时，中转保持关闭。服务端只向指定域名的 HTTPS `/api/v1/chat/completions` 发起请求，不跟随重定向，不使用环境代理。页面不接受自定义 URL。密钥只用于请求，不写入账本或浏览器存储。

- 网页上主动选择“兼容中转”，确认本次执行和付费外发。选中的任务描述及模型可见的材料、观测会发送到页面显示的域名，未获许可的材料请留在本机。
- 调用工作台 API 时，对应模型引用使用 `provider: "relay"`。本次请求必须同时提供 `authorize: true`、`authorize_cloud: true`，以及与服务端配置完全一致的 `relay_host`。只有服务端配置决定请求目标。若未配置密钥，调用方通过 `X-Wenda-Relay-Key` 请求头提供一次性密钥。版本验证沿用相同检查。
- CLI 运行内置任务时，需用 `--allow-relay HOST` 显式授权该次中转调用，HOST 必须与可信配置一致，两侧名称均须在允许列表。不能与 `--allow-local` 同时使用。
- 超时不代表服务商未计费。网关报告的别名不能证明底层权重身份或采样参数相同。凭据可用、运行审核通过、训练许可、导出和实际训练分别核对。

## 人工复核与数据许可

样本来自实际发送的消息，目标只包含当步可见的输出，不记录隐藏推理字段。`accept` 和 `correct` 会复验引用和结构化断言，说明文字由人核对。纠正只能使用当时已经看到的证据。若需替换工具动作，应重新运行，不可伪造已执行记录。

以下命令为操作模板。每一步均应由实际责任人确认。将 `P` 指向需审核的实验目录，`RESPONSE` 指向真实响应编号，`SIDE` 选择已运行的 `left` 或 `right`。

```sh
python3 -m backend.app.trajectory review "$P" "$RESPONSE" correct --by "$REVIEWER" \
  --reason "$REVIEW_REASON" --replacement /path/to/reviewed-action.json
python3 -m backend.app.trajectory rights "$P" "$SIDE" grant --by "$RIGHTS_OWNER" --basis "$LICENSE_BASIS"
python3 -m backend.app.trajectory export "$P" --write /path/to/new-dataset
python3 -m backend.app.trajectory validate /path/to/new-dataset
```

- `review` 支持 accept、correct、reject、unknown，保留原输出、改答、理由和独立复验。`rights` 按侧记录材料、模型输出训练和导出许可。撤销能阻止新的导出，已经分发的文件无法追回。
- `messages.jsonl` 只以通过复验的人审目标为正例。`preferences.jsonl` 仅在相同输入、工具和协议下有经复核的好坏输出时生成。缺少合适对照时可以为空。人工改答标明作者。
- `provenance.jsonl` 关联运行、侧别、请求、响应、验证、许可和复核。`manifest.json` 含版本、任务族、split、行数及哈希。仅作 development 样本，不混入留出评测。校验器无需闻达数据库、模型权重或网络。
- 可选的 `python3 -m backend.app.trajectory register "$P"` **会写当前配置的闻达状态库**。它为任务创建 Goal，按实际模型侧别建立 Run，并登记摘要。重复登记不复制记录。原始消息仍留在独立账本。

## 离线验证

`python3 -m pytest -q tests/test_teacher_trajectory.py tests/test_pair_lab.py tests/test_workbench.py` 默认不发外部请求。未设置 `WENDA_KNOWLEDGE_MODEL` 时跳过真实模型集成测试。测试、复核和数据交付均不执行模型训练。
