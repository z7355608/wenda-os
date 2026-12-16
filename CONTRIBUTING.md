# 为闻达贡献一个可复现的问题

一个很有帮助的贡献是用几行合成文字，说明闻达在哪一步答错了。可以从[已有样本](samples/showcase/cases.json)开始。请写出文件版本、问题、应该引用的行号，以及实际返回了什么。涉及证据不足时，指出缺少的条件。涉及冲突时，把两句原文都留下。

报告时请区分现场运行和回放，注明模型标识、系统和闻达版本。只提交有权分享的合成材料。不要上传真实合同、个人运行库、完整日志、凭据或含有身份信息的截图。报告敏感问题请参见[数据边界](SECURITY.md)。

## 修改实现

代码位于 `backend/app`，测试位于 `tests`。优先保留原始失败，再增加一个不同表述的新样例。修改核验时，同时检查正确引用、缺证、冲突和版本混淆。区分工具故障、预算耗尽与模型答错。新工具需说明读取范围和授权方式，默认不得外发材料。知识工作区、样本审核和训练数据交付保持独立。

按[开发说明](DEVELOPMENT.md)安装依赖，然后运行以下检查。默认测试不依赖模型或云端凭据。

```sh
python3 -m pytest -q -rs tests
python3 -m compileall -q backend/app tests scripts start.py
python3 -B scripts/build_release.py --output dist/review.zip
```

请在变更说明中写清问题、修复、实际运行的检查和跳过的项目。如有接口或数据格式变化，说明迁移与恢复方式。更新展示回放前，请按[体验说明](docs/SHOWCASE.md)真实重跑并核对原始回答。原始运行文件留在本机，手动检查公开样本是否能安全分享。

## Contributing in English

We welcome small synthetic cases. Include the question, document versions, expected lines, actual answer, model tag and whether this was a live run. Keep the original failure and add a fresh example with different wording. Run the checks above and list skipped tests. Keep private data, credentials and logs out of issues and patches. See [provenance and licensing](NOTICE.md).
