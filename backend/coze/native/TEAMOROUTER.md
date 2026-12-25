# ChipFlow Studio 中的 TeamoRouter 模型

Coze Studio 0.5.1 的「大模型」节点可用同一套工作流字段调用以下两条接口。当前凭据的 Base URL、供应商类型和模型 ID 一起决定调用方式。改显示名不会切换接口。使用官方地址、其他中转地址或未匹配的模型时，沿用原有模型构建器。

| 供应商 | 模型 ID | 建议填写的 API Base URL | 实际接口 | 上下文窗口 | 最大输出 |
| --- | --- | --- | --- | ---: | ---: |
| OpenAI | `gpt-6.3-astra` | `https://api.teamorouter.com/v1` | `POST /v1/responses` | 1,050,000 | 128,000 |
| Anthropic | `claude-opus-5-6` | `https://api.teamorouter.com` | `POST /v1/messages` | 1,000,000 | 128,000 |

两种写法都识别网关根地址和 `/v1`，可以有尾部斜杠。不要把完整的推理接口路径填在 Base URL 中。模型权限由当前密钥决定。GPT 能成功调用不代表该密钥有 Claude 权限。

## 接入和验证

1. 在大模型节点的模型下拉框中打开「模型供应商设置」，也可从管理后台的「配置供应商」进入。给供应商添加第一把密钥时，卡片默认勾选最多 5 个候选模型。按密钥的实际权限保留需要的选项，或填写自定义模型 ID。自动验证会发送简单的连通性请求，可能产生少量费用。
2. 保存后，当前工作流和同一浏览器中打开的其他同源工作流会自动更新可用模型。选中模型后，画布标题和侧栏标题显示供应商图标。未配置模型、模型已不可用或图标加载失败时显示 Coze 图标。模型标签和设置面板只显示协议名 `Responses` 或 `Messages`。已有节点保持原有绑定，新增模型不会自动替换所选模型。
3. 「工具」中按需选插件和工具，「技能」独立绑定。只有工作流已经提供给该轮模型的工具才可调用。保留原来的 Plugin 优先级及 `skill_run` 兜底行为。外部 Agent 仍使用各自的执行器。
4. 「视觉理解输入」添加图片变量，例如 `swatch`，在提示词中用 `{{swatch}}` 引用。支持单张最多 5 MiB 的 PNG、JPEG、WebP。后端读取带签名的本地存储图片、受限的公网 HTTPS 图片或图片 data URI，转为原生协议需要的 Base64 格式。图片内容将随提示发送给网关。
5. 「输出」选择文本、Markdown 或 JSON。JSON 以节点定义的字段为准，要求每个对象的字段齐全，无额外键。支持字符串、布尔、整数、数字、数组和带子字段的对象。即使只定义一个字符串也在接口层校验 JSON，随后提取该字段供 Coze 使用。结构不符、拒答、截断或工具参数不完整会报错。

## 维护供应商配置

- 勾选阶段可以取消全部预设，只保留自定义 ID。首次最多保存 32 个不同的模型，后续通过「添加模型」每批添加 1 至 5 个。给同一供应商增加备用密钥会沿用现有模型。
- 铅笔按钮可以编辑密钥名称、API Key 和 API Base URL。原密钥不会回填到浏览器，留空表示保留。更换主机、端口或协议时须重新输入密钥。更换连接会重置验证状态。
- 紫色对勾表示当前密钥。正在使用的密钥需要先切换或解除全部模型引用，才能用垃圾桶按钮移除。删除模型前有二次确认。删除最后一个模型仍保留供应商的密钥，可以重新添加模型。重新添加会生成新 ID，以前引用已删除模型的节点需重新选择。
- 配置在所有空间共享。保存会通知同源页面重新读取原生模型列表，跨标签页同步使用浏览器的本地存储事件，事件只包含变更标识。若关闭了浏览器的本地存储，同一页仍可即时更新。

## 模型设置

| 设置 | GPT | Claude |
| --- | --- | --- |
| 思考强度 | 省略时交给服务决定 | Opus 5.6 始终自适应思考，默认中等 |
| 最大回复长度 | 16 到 128,000 | 1 到 128,000 |
| 快速模式 | 默认关闭，显式打开才带 `service_tier=fast`，按标准价格的两倍计费 | 不显示 |
| 提示缓存 | 上游自动处理 | 默认关闭，开启后只在系统提示的末尾标记 `cache_control` |
| 工具 | 默认允许并行，逐个调用时设置 `parallel_tool_calls=false` | 逐个调用时设置 `disable_parallel_tool_use=true` |
| 图片 | 自动、低、高三种精度 | 图片内容块 |
| JSON | `text.format` 严格 JSON Schema | `output_config.format` JSON Schema |

两种模型提供低、中、高、很高、最高五档思考强度，另有「默认」。思考和最终可见回答共用输出额度。已有节点保留原输出上限，未指定时用 4,096。切换模型会忽略其他模型的专有选项。长上下文由服务端的模型 ID 和访问权限决定，程序不追加 `[1M]`，不主动裁剪用户内容。GPT-6.3 Astra 的最大输入为 922,000 token。提示、图片、工具定义和历史消息均占用上下文。缓存是否命中、实际计费及限流由上游决定。

文本流式返回时会合并最后一帧的用量。带工具或结构化输出时等待该轮完成再交给 Coze，防止执行半截工具调用或解析半截 JSON。工具回合按调用 ID 传回结果。Claude 签名块和 GPT 加密的推理上下文仅用于继续工具调用，不映射到业务输出。

## 开发验证

`build.sh` 含配置、模型协议、工作流转换和既有插件回归测试。`check_web.py` 覆盖前端控件、供应商默认值、连续保存、跨标签页同步、图标回退和最终组装的静态脚本。它还会执行 `check_model_refresh.cjs`，用模拟的 `GetTypeList` 响应验证组装后的 Coze 服务能更新模型参数、工具、图像和图标，并在暂时断网后恢复。构建步骤见[安装说明](../../INSTALL.md)。

可选测试 `TestProviderLifecycleMySQL` 使用本地空白测试库，覆盖密钥轮换、模型启停、删除和重新添加。仅在 `CHIPFLOW_TEST_SCHEMA` 为 `chipflow_provider_test_` 加纯数字、库内已有空表 `model_instance` 时运行。连接目标为测试进程所在环境的 `127.0.0.1:3306`，密码取自 `MYSQL_ROOT_PASSWORD`。测试只用虚拟密钥和模拟请求，不要复制业务数据到测试库。

`teamo/workflow_live_test.go` 是可选的付费验收。使用已配置模型的数字 ID，固定低思考强度，不开快速模式。它在只读事务内加载配置，发送合成色块和模拟工具查询。不要将密钥写入命令行、源码或测试日志。

```bash
# 在已执行 install.py 的 Coze 0.5.1 源码 backend 目录中运行
set -eu
: "${CHIPFLOW_TEAMO_LIVE:?请设置获授权的 Studio 数字模型 ID}"
tmp=$(mktemp -d)
remote=$(docker exec coze-server mktemp -d /tmp/cf-teamo-XXXXXXXX)
cleanup_teamo_test() {
    docker exec coze-server sh -c 'rm -f "$1/live" && rmdir "$1"' sh "$remote"
    rm -f "$tmp/live"
    rmdir "$tmp"
}
trap cleanup_teamo_test EXIT
CGO_ENABLED=0 go test -tags cliacceptance -vet=off -mod=readonly -p 1 -c -ldflags='-s -w' \
  -o "$tmp/live" ./domain/workflow/internal/nodes/llm
docker cp "$tmp/live" "coze-server:$remote/"
docker exec -w /app -e CHIPFLOW_TEAMO_LIVE="$CHIPFLOW_TEAMO_LIVE" coze-server \
  "$remote/live" -test.run '^TestTeamoLive$' -test.timeout=4m
```

## 协议参考

- [网关接入](https://teamorouter.com/docs/api-integration)、[Responses](https://teamorouter.com/docs/responses)、[Messages](https://teamorouter.com/docs/messages) 和 [Claude Opus 5.6](https://teamorouter.com/models/claude-opus-5-6)。
- [提示缓存](https://teamorouter.com/docs/prompt-caching)、[推理](https://teamorouter.com/docs/reasoning)、[工具调用](https://teamorouter.com/docs/tool-calling)、[结构化输出](https://teamorouter.com/docs/structured-outputs)、[视觉](https://teamorouter.com/docs/vision)、[快速模式](https://teamorouter.com/docs/fast-mode) 和 [长上下文](https://teamorouter.com/docs/long-context)。
- 原生协议的模型差异见 [GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra)、[OpenAI 结构化输出](https://developers.openai.com/api/docs/guides/structured-outputs)、[Claude Opus 5.6](https://platform.claude.com/docs/en/models/opus-5-6/overview) 和 [Claude 结构化输出](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)。
