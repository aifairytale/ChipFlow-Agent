# chipflow.external-agent/v1
# 原生节点 905 的画布兼容入口。选择开始节点的 agent 参数切换运行器。
# 由 Coze Go 在编排期识别，不在此处执行 Python 或 HTTP。
async def main(args: Args) -> Output:
    raise RuntimeError("未加载 ChipFlow ExternalAgent，请检查 Coze 后端版本")
