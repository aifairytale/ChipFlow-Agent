# 2026-12-24 · EasyEDA CLI 与大模型节点工具管理

- [EasyEDA CLI 插件 986](backend/coze/native/EASYEDA_CLI.md) 提供 18 个规范工具和 3 个兼容入口，按 7 个类别组织。保留 `cli_detect`，支持 Windows 本机执行和权限校验。
- 大模型节点独立绑定 Skill 和 Plugin，优先调用已选插件工具。未绑定插件时，`skill_run` 可在授权范围内兜底。外部 Agent 保留原有执行方式。
- 工具选择窗口支持全部添加和按类别添加。节点侧栏按插件、类别、工具三级折叠，各级垃圾桶图标只解除对应范围的绑定。分类规则见 [plugin-groups.json](backend/coze/native/plugin-groups.json)。
- 修复严格文件权限下发布的前端静态资源可能无法被 Nginx 读取的问题。验收记录见 [测试说明](backend/coze/native/acceptance/README.md)。

# 2026-12-24 · Coze Studio 0.5.1 集成更新

- 外部 Agent 接入 Codex 和项目独立安装的 DSH，替换旧桥接服务。DSH 支持系统提示词、思考强度、权限预设和自定义工具，默认低强度、自动执行，联网由用户选择。详见 [DSH 配置](backend/coze/native/DSH.md)。
- 增加独立、工作流共享和持久会话。并行节点读取分支前的历史快照，后续节点合并可见历史。详见 [会话规则](backend/coze/native/SESSIONS.md)。
- 资源库与节点共享 Skills，支持导入、包内预览、生成短描述。增加 Windows 本机运行、隔离执行和 EasyEDA CLI 工具插件。详见 [运行环境](backend/coze/native/runtime/README.md)。
- 资源库、后台和工作流接入模型供应商配置，支持密钥与 Base URL 联动、模型开关、搜索、能力标签和连接检测。
- 增加根目录启停脚本、构建及发布补丁、前后端测试。部署步骤见 [安装说明](backend/INSTALL.md)。本机凭据、运行数据和上游源码不随提交分发。
