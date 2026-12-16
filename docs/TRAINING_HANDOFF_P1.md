# 本地 TRL 数据交付

## 已实现

- 不改写原始批次，另存 append-only `workbench_handoff`；接口沿用本机同源访问限制。
- 读取当前真实轨迹账本，重新核对审核与授权，再核对原始 manifest、样本目标、请求、签收、许可、证据事件。
- Qwen/Qwen3-1.7B tokenizer 固定在 `70d244cc86ccca08cf5af4e1e306ecf908b1ad5e`，校验公开文件 SHA-256 和库版本。运行 API 只能离线加载，不支持任意 URL、远程代码或模型下载。
- 标准 conversational prompt/completion，以及 TRL 0.23.1 可读取的预分词 `input_ids/attention_mask/completion_mask`。
- 仅监督最后签收答案和结束符。历史 assistant、工具返回、用户/系统输入及官方非思考模板的空 thinking 前缀均 mask；不导出隐藏思维链。
- 验证模板 token 前缀、答案逐字还原、EOS、监督 token 数、label/mask 哈希。连续 user 消息不合并、不丢弃。
- 超过 max_length 拒绝整包交付；不静默截断、裁掉证据或缩短答案。blocked 报告可查看但不可下载训练包。
- ZIP 固定成员时间戳，支持稳定文件 SHA-256；重新下载再次检查授权撤销和原批次变化。
- 提供离线 `verify_package.py`，以及使用官方 TRL 参数解析器、datasets 和 CPU collator 的可选 `verify_trl_contract.py`。两者均不创建训练器或加载模型。
- 工作台「数据交付」可生成、查看逐样本分词/监督范围/溯源、下载 TRL 包、查看独立评测草案。

## 安装与预检

后端默认依赖不包含训练框架。需要分词交付时：

```sh
python3 -m pip install -r requirements/requirements-handoff.txt
python3 scripts/prepare_handoff_tokenizer.py
```

第二条命令只 GET 固定公开 tokenizer JSON 和 LICENSE，不读取任务、不发送用户数据、不下载权重。API 本身不会补下载。

解压交付 ZIP 后：

```sh
python3 verify_package.py
```

默认真实复分词；`--integrity-only` 仅检验文件和数据映射，不证明 tokenizer 正确。
可选独立 Python 3.11/3.12 环境安装包内 `requirements-external.txt`，运行 `verify_trl_contract.py`。
这一步仅做官方数据/损失掩码契约检查，CPU 执行，不实例化 SFTTrainer，不训练。

## API

| 方法 | 路径 | 行为 |
|---|---|---|
| POST | `/api/workbench/exports/{id}/handoffs` | `{max_length:8192,evaluation_task_ids:[]}`，返回 ready 或 blocked 的持久预检 |
| GET | `/api/workbench/handoffs/{id}` | 分词、掩码、溯源、独立评测引用与文件清单 |
| GET | `/api/workbench/handoffs/{id}/download` | 授权仍有效且 ready 才返回 ZIP |
| GET | `/api/workbench/state` | 增加 handoffs，现有字段保留 |

模型和 tokenizer 此版仅接受固定 `qwen3-1.7b`；`truncation_policy` 仅接受 `reject`。
授权撤销或审核改变时返回 409。已经拷贝出去的数据不能被远程召回。

## 交付内容

`sft/train.jsonl` 保留标准对话；`trl/train.jsonl` 是官方配置默认读取的预分词数据。
`training-config.yaml` 使用官方 `trl sft` 的参数，不包含闻达训练循环。
默认 `completion_only_loss=true`、`assistant_only_loss=false`、`packing=false`、`use_peft=false`、`push_to_hub=false`、`report_to=none`。
模型路径是 `./base-model`，包中无权重。未获得下一阶段算力和训练授权前，不运行配置中的训练入口。
少量样本只适合验证数据接口，训练配方尚未证明收敛或提升，显存、数值精度和最终作业配置须由外部训练操作者确认。

`source/export.json`、`source/events.json` 和 `sample-map.jsonl` 保留本地已授权样本的出处；偏好对仅存档，不开展 DPO。
checksum 是完整性检查，不是用户身份签名，也不能替代材料/教师服务条款的授权核验。
tokenizer 原文件、模板、revision、库版本、逐文件 SHA-256、Apache-2.0 LICENSE 随包交付。

## 独立评测隔离

每道评测题需保存材料快照、来源和验收依据。来自同一份材料的多个回答应分在同一组。先人工复核、封存独立题集，再确定数据交付版本。不得倒填封存时间。评测正文和答案留在本机，训练包只引用任务标识与摘要。相似题、语义泄漏和外部数据污染仍需人工复核。

## 明确未做

- 无训练作业、LoRA、模型权重下载、外部数据传输或付费模型调用。
- 尚未核实新模型身份或证明训练收益。
- 不从单个源码审计任务推断通用 Agent 能力。
- 不提供远程训练调度、GPU 资源分配、训练质量承诺。

接口依据：[TRL 0.23.1 SFT](https://huggingface.co/docs/trl/v0.23.1/sft_trainer)、[官方 CLI](https://huggingface.co/docs/trl/v0.23.1/clis)。固定版本用于可复核契约，不宣称它是最新版本。
