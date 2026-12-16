# 模型实验室

初次使用可先按[运费核验案例](DIAGNOSIS.md)试一次本机单模型。

## 入口与交互

- 任务入口为 `/console/lab`。默认 `/console` 打开知识工作区。原 `/console/pairs?run=...` 链接继续打开同一工作台的对应历史记录。
- 任务、失败分析、样本审核、训练版本、版本验证、数据交付共用侧栏和状态。搜索按当前列表过滤；刷新不删除记录。
- 系统管理迁至 `/console/system`，保留旧目标、运行、审批、技能与调试接口；旧 `views/` 没有改动。
- 参考 Apple 的 [Sidebars](https://developer.apple.com/design/human-interface-guidelines/sidebars) 和 [Toolbars](https://developer.apple.com/design/human-interface-guidelines/toolbars)：浅色分栏、系统字体、单一主要操作、折叠侧栏、标准图标。图标是随应用附带的 Lucide 0.468.0（ISC 许可保留在脚本头），没有运行时 CDN 或 Node 构建要求。这是 Web 应用，不是假装原生 macOS 客户端。
- 表单支持标签与键盘焦点、Escape 关闭、未保存更改确认、提交锁、字段错误保留。授权默认不勾选，密钥不进入浏览器存储。移动端侧栏可展开，详情与列表不会产生页面横向溢出。

## 真实任务范围

当前实现的是**用户材料驱动的知识核验任务**，不是任意编码/浏览器/机器操作任务。

1. 填写目标，粘贴或导入 TXT、MD、PDF、DOCX、HTML 材料（文件最大 1 MB，提取正文最大 18000 字符）。
2. 给出最多 12 条可判定陈述、成立/不成立标签，以及材料中的原文依据。
3. 保存即冻结；复用 DocumentParser、IngestionService、DocumentChunk 和 Goal 存储。标签属于人工验收依据，不交给执行模型，不宣称机器独立判定了事实真伪。
4. 选“运行任务”，默认使用本机 Ollama，预选已安装的对话模型。对照模型留空即可单独运行。需要比较时，指定另一种模型或版本。两侧共用任务、材料、工具和预算。每次提交均需确认，每个模型最多 3 次自主请求和 1 次同证据诊断，每次最多请求 1200 个输出 token。
5. 失败分析区分格式错误、调用不可用、预算用尽和未通过的验收项；不自动归因为“模型弱”。

历史备份探针和报价夹具留在“历史验收样例”，不注入真实任务列表，不允许从该界面导出为真实任务数据。原始历史内容不翻译改写，界面标签中文；技术原始值与模型名称保留。

## 本机模型与可选中转

实验室只从本机 `127.0.0.1:11434` 查询 Ollama 模型目录。若 `WENDA_KNOWLEDGE_MODEL` 指定的对话模型已安装，将优先显示。目录过滤已知向量模型、云端别名和缺少权重摘要的条目。若未检测到可用模型，请检查 Ollama 和 `ollama list`，再刷新实验室。执行前会复查权重与远程标记，缺失时按不可用记录，不自动下载、不改用外部服务。

单模型运行只记录一侧的原始响应、取证和验收结果。自主执行与同证据诊断分别展示，不生成第二个模型或改善结论。训练前后版本验证仍要求两个不同的模型引用。

中转默认关闭。只有可信操作者能在服务进程中指定一个 HTTPS 域名和允许的模型，见[兼容中转配置](PAIRED_TEACHER_RUNS.md#兼容中转配置)。用户每次运行或验证均需核对发送目标、材料范围和预算，并单独授权该次付费调用。旧记录可以直接阅读，过去的授权不会沿用。

## 审核与数据交付

响应审核复用 append-only review 账本。结构化答案可以逐项纠正，原始响应、当时输入、证据编号仍可查看。审核提交后重新运行原任务验证器；不能用未来证据修补旧步骤。原始 JSON 仅作为技术详情或非结构化动作的兼容编辑入口。

训练数据冻结需要明确材料和教师输出的训练/导出许可，选择相应模型侧别并签署依据。复用现有 dataset compiler；只接受已审核正样本，Mock/模拟标记会排除。同输入条件下才能生成偏好对。

数据包包含 manifest、messages、preferences、provenance，可下载 ZIP。数据批次和校验值持久化在 SQLite JSON state store。审核/授权改变后阻止下载旧快照；不能追回已经分发的副本。审核、导出、版本登记、运行收尾进入 Record、WorldGraph（通过 Record 关系）和 KernelEvent。

## 外部训练结果与版本验证

闻达**不训练模型**，也不会从“导出成功”推断“训练完成”。

- 登记一个真实交付批次、训练前/训练后模型标识、外部训练回执、产物 SHA-256 声明和登记人。初始状态只为 `registered`。
- 导入不执行脚本、不访问任意模型下载 URL、不下载权重。当前权重身份字段始终 `artifact_verified=false`，不把用户提供的 hash 当作已校验的权重。
- 候选默认在本机 Ollama 提供服务，也可在启用兼容中转后使用允许列表中的模型。真实模型版本与训练过程仍需外部证据，网关模型别名不能证明权重身份。
- 验证任务需标记 `validation`，在训练批次冻结前创建，且材料及任务指纹不能与该批次相同。验证专用任务不能导出训练数据。
- 此隔离检查是**内容指纹与时间门槛**，不检查所有近似题，不掌握外部训练全集；不是密码学盲测或完整数据污染检测。用户必须另行排查变体泄漏。
- 以固定任务、工具与预算真实调用旧、新版本，比较自主执行的逐项检查和调用数。同证据诊断仅用于分析，不替代自主执行成绩。
- 结果可以是证据不足、此任务退化、未测得提升、此任务有改善。中断、模拟或无最终判定的运行不能作为改进证据。不自动晋级或部署模型。

**闭环可操作不等于 RSI 已被证明。** 还需要真实外部训练产物、可核实的模型身份、更多独立任务与重复测量、训练数据对照及跨轮次的因果证据。现有 Temporal grounding 参数搜索保持原边界，不参与此处的模型提升结论。

## 新增接口

所有新增接口仅允许本机同源，沿用单用户、单进程边界：

| 接口 | 用途 |
| --- | --- |
| GET /api/pair-lab/catalog | 查询本机 `local_models`、可选中转域名和中转允许列表，不触发推理 |
| GET /api/workbench/state | 任务、版本、批次、验证、运行索引 |
| POST /api/workbench/materials | 提取上传材料，不调用模型 |
| POST /api/workbench/tasks | 冻结用户任务并建立 Goal/Document/Chunk |
| POST /api/workbench/tasks/{id}/runs | 显式授权后运行单模型或双模型 |
| POST /api/workbench/runs/{id}/cancel | 当前请求返回后停止后续调用 |
| POST /api/workbench/runs/{id}/exports | 审核和许可门槛后冻结数据 |
| GET /api/workbench/exports/{id}/download | 下载校验过的 ZIP 包 |
| POST /api/workbench/versions | 登记外部版本及回执 |
| POST /api/workbench/versions/{id}/validations | 固定任务运行版本对照 |

本机运行请求传入 `{"left":{"model":"<已安装的模型标识>"},"authorize":true}`。第二侧可省略，需要对照时增加同结构的 `right`。省略 `provider` 时使用 `ollama`。

审核复用 `POST /api/pair-lab/runs/{id}/reviews`，运行详情复用 `GET /api/pair-lab/runs/{id}`。执行状态直到 OS 记录收尾完成才变为结束。停止不会取消已经发给供应商的计费请求；进程中断也不会自动重付费执行。

## 启动与验收

```sh
python3 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 18080 --no-proxy-headers
python3 -m pytest -q tests
python3 -m compileall -q backend/app tests
```

`tests/test_workbench.py` 在临时 SQLite 中验证任务、审核、导出、外部版本登记、独立任务验证及重启恢复。其中 work_run 使用 WENDA_KNOWLEDGE_MODEL 指定的真实本机模型，并在另一侧验证模型缺失。未设置时相关用例跳过。不得把测试分数作为真实模型提升。

`scripts/verify_workbench_ui.cjs` 是可选浏览器验收，要求已有 Playwright 和独立 18081 夹具服务，不能对用户服务直接运行。验收覆盖表单、脏数据保护、失败纠正、下载、版本接入、刷新恢复及 1440/390 宽度。测试数据仅在临时库，不填充主应用。

本次交付没有付费模型调用、没有真实训练、没有自动宣称 RSI 或模型提升。
