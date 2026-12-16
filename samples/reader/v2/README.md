# 交付说明 · 修订稿（合成示例）
离线验收时仍使用 verify_package.py 核对文件清单和样本校验值。
另增加 verify_trl_contract.py 检查数据字段和监督范围是否符合约定。
该校验不会创建 Trainer，也不执行训练。
外部 Python 环境可使用 Python 3.11 或 Python 3.12。
