# 本地 Temporal 工作流：有界的证据验证策略进化

实现范围是 **Goal Run 的 grounding 策略**。Temporal 保存实验的调度历史，处理重试和 Worker 恢复；SQLite 记录每个候选、父版本、发现集和验收集的错误变化及晋级/拒绝原因。没有新增调度状态机。现有 Goal Loop 没有整体迁移到 Temporal。实验不训练模型、不改代码、不改权限、不调用远程模型，也不会自动覆盖默认策略。

## 启动一次本地实验

需要 Python 3.11+、[Temporal CLI](https://docs.temporal.io/cli/command-reference/server) 和三个本地终端。在仓库根目录、同一虚拟环境中操作。普通后端不需要安装 Temporal SDK。已有 Temporal 实例时，使用自己受控的独立 namespace；不要复用其他项目的生产队列、凭据或状态库。

```sh
python3 -m pip install -r requirements/requirements-temporal.txt
mkdir -p data
temporal server start-dev --ip 127.0.0.1 --namespace wenda-local --db-filename data/wenda-temporal.sqlite
```

```sh
# 第二个终端：工作进程
python3 -m backend.app.evolution.temporal_cli worker
```

```sh
# 第三个终端：启动和读取结果。每次新实验使用不同 ID。
python3 -m backend.app.evolution.temporal_cli start demo-01 --rounds 5
python3 -m backend.app.evolution.temporal_cli result demo-01
```

默认连接 127.0.0.1:7233，namespace 为 `wenda-local`，队列为 `wenda-grounding-rsi-v1`。可用 `WENDA_TEMPORAL_ADDRESS` / `WENDA_TEMPORAL_NAMESPACE` 覆盖，仅用于受信本地开发环境；未配置生产 TLS 或鉴权。CLI、Worker 和闻达后端必须指向**同一份本地** `WENDA_OS_STATE_DB_PATH`。远程多机不共享 SQLite 的部署不在本次支持范围。实验最多五轮，每次 Activity 最多三次尝试，工作流限时十二分钟，没有改进就停止。

## 用于实际 Goal Run / 回退

结果中的 `version` 是最后被接受的版本；每个 trial 都带 `parent_version`。创建 Run 时显式选择版本：

```sh
curl -sS -X POST "http://127.0.0.1:18080/api/goals/$GOAL_ID/runs" \
  -H 'Content-Type: application/json' \
  -d "{\"grounding_policy_version\":\"$VERSION\"}"
```

回退时传先前的父版本或 `baseline`，仅影响这个新 Run，不改写历史。未知或未通过的版本会被拒绝。验证记录及 Trace 均保留版本号；证据不足时保留引用，但不会为未通过的草稿建立“已支持”的答案 Claim。默认摘录任务逐条校验来源编号和对应原文，额外策略可以拒绝未通过其阈值的文本。

## 反馈和验收边界

初始发现集包含本地示例。要让实验从真实错误中学习，用审核过的本地 Trace 制作反馈文件，追加 `--feedback feedback.json`；可以用 `--parent VERSION` 从已选版本继续。正文必须与同一 Trace 的 `draft_answer` 和按原顺序排列的所有 `citations[].snippet` 完全相同。人工标注 `expected` 表示引文是否支持答案，不使用 Agent 自己的分数作标签。

```json
{"cases":[{"trace_id":"实际 trace ID","answer":"实际 draft_answer","snippets":["实际引用片段"],"expected":false}]}
```

只支持默认本地项目。反馈冻结在 SQLite 中，Temporal 历史只接收反馈 ID、参数和汇总，不接收私有正文。搜索空间只包括逐句词项重合度、数字覆盖和否定标记；提出候选时不读验收答案。只有发现集及独立验收集都减少至少一条错误且不新增错误，版本才可用于 Run。Activity 重试按同一工作流执行和轮次去重。

自带 7 条验收样例是**公开的小型回归门槛**，不是盲测、语义蕴含模型或泛化证明。相同词项的主客体调换、复杂否定、单位换算仍可能误判。验收集重复使用，不宜据此自动上线；推广到团队前应补充人工审核的未见案例。

## 验证

```sh
python3 -m pytest tests/test_grounding_evolution.py
WENDA_TEST_TEMPORAL_CLI="$(command -v temporal)" python3 -m pytest tests/test_evolution_temporal.py
```

第二条在安装了 SDK 且提供 CLI 时启动独占的临时开发服务。Worker A 排出 Activity 即退出，Worker B 接替运行，并从服务端历史执行 replay；测试不访问正在运行的共享服务。普通测试默认不下载 CLI、不启动服务。手动使用结束后可分别用 Ctrl-C 关闭 Worker 和 dev server。
