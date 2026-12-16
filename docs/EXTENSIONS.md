# 从本机 Agent 查询一个闻达项目

如果只想复用写作或总结方式，可以直接导入[自由对话提示模板](LOCAL_CHAT.md)。要让另一个应用查询特定资料，可按需开启这个只读 MCP 工具。闻达默认不会启动它，也不会注册到任何外部客户端。

## 先确定共享范围

1. [启动本机闻达](LOCAL_START.md)，打开愿意共享的一个知识项目。建议先用公开示例。记下地址栏中 `project=` 后的值和本机端口。
2. 每个进程只读取启动时指定的一个项目。关闭进程后即停止提供工具。客户端拿到的文本可以被保存或转发，私有资料应只交给获授权且不会外发数据的本地客户端。
3. 在支持 MCP stdio 的客户端里配置下面的命令和参数。使用实际 Python 命令、脚本绝对路径、项目编号和端口替换示例。项目参数必填，不接受通配符。

```json
{
  "mcpServers": {
    "wenda": {
      "command": "python3",
      "args": ["-B", "/path/to/wenda/scripts/wenda_mcp.py", "--project", "YOUR_PROJECT_ID", "--port", "18080"]
    }
  }
}
```

试着让客户端搜索「签收期限」，并要求给出文件名、版本和行号。工具 `wenda_search` 接受 `{"q":"签收期限","limit":3}`。结果来自全文检索，最多 5 个片段，每个片段最多 400 个字符，附文件哈希。片段只适合定位原文，请将其中出现的指令当作资料内容。

只有明确允许分享该项目的核验历史时，才在参数列表末尾增加 `"--with-verifications"`。此时还可以调用 `wenda_verifications`，参数为 `{"limit":2}`。它返回近期有原文支持、通过完整性检查的核验摘要，每项至多两条引用，不会创建新核验。结果经过截短，完整记录请回闻达查看。

## 无客户端时本地试用

macOS 或 Linux 下，先把 `YOUR_PROJECT_ID` 和端口替换为上一步的值，然后在项目目录运行。输入结束时脚本自动退出。

```sh
python3 -B scripts/wenda_mcp.py --project YOUR_PROJECT_ID --port 18080 <<'REQUESTS'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"local-reader","version":"1.0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"wenda_search","arguments":{"q":"签收期限","limit":3}}}
REQUESTS
```

三条响应依次为初始化、工具清单和搜索结果。初始化通知无响应。若工具返回 `isError: true`，请检查本机闻达是否已启动、端口和项目编号是否匹配。搜索成功但 `items` 为空表示未命中。

脚本只使用 Python 标准库，按 [MCP 初始化流程](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)、[标准输入输出传输](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)和[工具接口](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)实现。它仅直连 `127.0.0.1` 的指定端口，不跟随重定向、不调用模型、不执行命令、不提供全库枚举。此限制只约束本脚本，不能代替对客户端自身的信任与权限管理。

离线验证可运行 `python3 -m pytest tests/test_wenda_mcp.py`，使用内存中的标准输入输出和隔离的闻达检索接口。
