package llm

import (
	"context"
	"fmt"
	"maps"
	"slices"
	"strings"

	"github.com/cloudwego/eino/components"
	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/components/tool"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	"github.com/getkin/kin-openapi/openapi3"
)

// Graphs can be built without an operator and reused across requests. Bind
// model tools only when the root execution's trusted scope is available.
type cliModel struct {
	model.ToolCallingChatModel
	ids []string
	// actual model-facing name -> canonical row, including manually bound plugins
	gated    map[string]externalagents.CLITool
	explicit bool
	all      []*schema.ToolInfo
}

func (m *cliModel) IsCallbacksEnabled() bool {
	return components.IsCallbacksEnabled(m.ToolCallingChatModel)
}
func (m *cliModel) WithTools(all []*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	next := *m
	next.all = all
	return &next, nil
}

// Command discovery cannot answer part-number or component-library lookups.
// Consider only the latest user turn, never tool output or the Skill catalog.
// Explicit command discovery still takes precedence in a mixed request.
func componentLookup(input []*schema.Message) bool {
	for i := len(input) - 1; i >= 0; i-- {
		msg := input[i]
		if msg == nil || msg.Role != schema.User {
			continue
		}
		var b strings.Builder
		b.WriteString(msg.Content)
		for _, p := range msg.MultiContent {
			if p.Type == schema.ChatMessagePartTypeText {
				b.WriteString(" ")
				b.WriteString(p.Text)
			}
		}
		query := strings.ToLower(b.String())
		mentions := func(terms ...string) bool {
			return slices.ContainsFunc(terms, func(s string) bool { return strings.Contains(query, s) })
		}
		if mentions("--search", "cli_search", "命令", "子指令", "指令名", "command") {
			return false
		}
		return mentions("器件", "元件", "料号", "物料编码", "component", "part number", "parts library") &&
			mentions("搜", "查", "找", "检索", "推荐", "选型", "库存", "价格", "search", "find", "look up", "lookup", "stock", "price")
	}
	return false
}

func (m *cliModel) bind(ctx context.Context, input []*schema.Message) (model.ToolCallingChatModel, []*schema.Message, error) {
	scope := externalagents.CurrentCLI(ctx)
	allow := scope.Allowed()
	visible := make([]*schema.ToolInfo, 0, len(m.all))
	var index strings.Builder
	filesIndex := -1
	stage := false
	parts := componentLookup(input)
	for _, item := range m.all {
		if row, ok := m.gated[item.Name]; ok {
			if !slices.Contains(allow, row.Name) || parts && row.Name == "cli_search" {
				continue
			}
			fmt.Fprintf(&index, "\n%s → %s", row.Cmd, item.Name)
			if row.Name == "cli_invoke" || row.Name == "cli_format_validate" {
				stage = true
			}
		}
		if item.Name == "skill_files" {
			filesIndex = len(visible)
		}
		visible = append(visible, item)
	}
	if index.Len() > 0 {
		instructions := "\nEasyEDA CLI 已绑定。对 easyeda-pro 和 lceda-pro 使用下列映射，优先于技能正文中的 shell 示例。不要用 skill_run 执行 CLI。未列出的操作未授权，不得绕过。"
		instructions += "如果同时绑定了 easyeda-cli 技能，可按需阅读 SKILL.md。每次新任务必须先独立调用安装检测器，再依据返回值处理用户要求的业务操作。已有本轮安装检测回执时可复用，不要重复检测。检测脚本 detect-easyeda-cli.sh/.cmd/.ps1 使用同一入口。用户直接输入 easyeda-pro doctor 或 lceda-pro doctor、单独诊断编辑器时，必须用下列 doctor 对应工具，参数为 {}。如需前置安装检测只传 {}，不能用检测器的 doctor=true 替代独立命令。只有同时要求检查安装与连接时才给检测器传 doctor=true。--search 搜 CLI 命令名；doc api 搜 API；doc format 搜数据格式。不能用命令搜索器件。"
		if parts {
			instructions += "本次请求涉及器件检索。CLI 工具清单已完整列出，无需通过 help 或命令搜索来猜测功能。查询实际器件和料号要使用已绑定的专用器件工具，缺少时直接说明缺少该能力；询问如何调用接口时可以查 doc api。不能把 API 说明当成器件库搜索结果。"
		}
		if !strings.Contains(index.String(), "detect-easyeda-cli.ps1") {
			instructions += "当前子集未提供安装检测器，可直接用下列已授权的独立工具。"
		}
		instructions += "用户只查询帮助、搜索接口、列举命令或查询格式时，一次查询即可作答。全局帮助包含子命令列表，不要逐项展开。关键词命中后直接报告匹配项；只有在用户要求具体签名、详细用法或编写程序时才深入类和方法。"
		instructions += "一次只做用户指定的业务操作。已有本次任务的 sessionId 时直接调用目标命令，执行器自动校验会话归属，除非用户要求列举或缺少 ID，无需预先 session list。明确要求切换且给出目标时直接请求 mode switch，执行器会复查当前模式并要求本机审批，不要额外先调 mode query。只查模式时用 mode query。"
		instructions += "参数从 --class-name 等转为 class_name；文件参数必须用本次工作流的 artifact_id。批量脚本或 JS 产物 cf_… 必须原样放入 invoke 的 code_file，fn 仅限已注册函数名。只有获准的脚本可执行，写后等待对应 API 的同步屏障并核验 value。工具成功并满足请求后就报告结果，禁止重复调用，超时不可重放。不要改动用户会话。\n当前可用工具：" + index.String()
		if stage && filesIndex >= 0 && scope.Official(m.ids) {
			text := func(desc string) *openapi3.Schema {
				s := openapi3.NewStringSchema()
				s.Description = desc
				return s
			}
			info := *visible[filesIndex]
			params, err := info.ToOpenAPIV3()
			if err != nil || params == nil {
				return nil, nil, fmt.Errorf("无法绑定工作流文件工具")
			}
			copy := *params
			copy.Properties = maps.Clone(params.Properties)
			copy.Properties["save_as"] = &openapi3.SchemaRef{Value: text("仅 easyeda-cli：保存新产物的简单文件名，例如 batch.js 或 sheet.esch2")}
			copy.Properties["content"] = &openapi3.SchemaRef{Value: text("与 save_as 同用，传入 UTF-8 文本。仅保存，不运行。")}
			info.ParamsOneOf = schema.NewParamsOneOfByOpenAPIV3(&copy)
			info.Desc += " For easyeda-cli only, save_as + content stages a new script or design source as a task artifact."
			visible[filesIndex] = &info
			instructions += "\n仅在需要新建脚本或设计源码时用 skill_files(skill=对应编号,save_as=文件名,content=完整文本) 获取本任务 artifact_id。已有产物编号应直接使用。"
		}
		input = slices.Clone(input)
		if len(input) > 0 && input[0].Role == schema.System {
			msg := *input[0]
			if len(msg.MultiContent) > 0 {
				msg.MultiContent = append(slices.Clone(msg.MultiContent), schema.ChatMessagePart{Type: schema.ChatMessagePartTypeText, Text: instructions})
			} else {
				msg.Content += instructions
			}
			input[0] = &msg
		} else {
			input = append([]*schema.Message{schema.SystemMessage(instructions)}, input...)
		}
	}
	if len(visible) == 0 {
		if parts && slices.Contains(allow, "cli_search") {
			return nil, nil, fmt.Errorf("命令搜索只能查询 CLI 命令名称，查询元器件需另行绑定器件库工具")
		}
		return nil, nil, fmt.Errorf("当前没有已授权的 CLI 工具，请检查插件、用户、空间和本机服务")
	}
	bound, err := m.ToolCallingChatModel.WithTools(visible)
	if err != nil {
		return nil, nil, fmt.Errorf("当前模型无法绑定工具，请选择支持工具调用的模型: %w", err)
	}
	return bound, input, nil
}
func (m *cliModel) Generate(ctx context.Context, input []*schema.Message, opts ...model.Option) (*schema.Message, error) {
	bound, messages, err := m.bind(ctx, input)
	if err != nil {
		return nil, err
	}
	return bound.Generate(ctx, messages, opts...)
}
func (m *cliModel) Stream(ctx context.Context, input []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	bound, messages, err := m.bind(ctx, input)
	if err != nil {
		return nil, err
	}
	return bound.Stream(ctx, messages, opts...)
}
func bindCLI(ctx context.Context, ids []string, tools []tool.BaseTool) ([]tool.BaseTool, *cliModel, error) {
	gate := &cliModel{ids: ids, gated: map[string]externalagents.CLITool{}}
	for _, t := range tools {
		info, err := t.Info(ctx)
		if err != nil {
			return nil, nil, err
		}
		if p, ok := t.(*pluginInvokableTool); ok && p.edaID != 0 {
			gate.explicit = true
			for _, row := range externalagents.CLIRegistry {
				if row.ID == p.edaID {
					gate.gated[info.Name] = row
				}
			}
		}
	}
	if gate.explicit && len(gate.gated) > 0 {
		// An explicit canonical subset takes precedence over legacy aliases.
		seen := map[int64]bool{}
		tools = slices.DeleteFunc(tools, func(t tool.BaseTool) bool {
			p, ok := t.(*pluginInvokableTool)
			if !ok || p.edaID == 0 {
				return false
			}
			if p.edaID < 9860004 || seen[p.edaID] {
				return true
			}
			seen[p.edaID] = true
			return false
		})
	}
	if len(gate.gated) == 0 {
		return tools, nil, nil
	}
	return tools, gate, nil
}

// ExternalTools prevents forwarding the interactive desktop plugin over A2A.
// Existing manual read-only plugin IDs remain compatible.
func ExternalTools(tools []tool.BaseTool) []tool.BaseTool {
	return slices.DeleteFunc(tools, func(t tool.BaseTool) bool {
		p, ok := t.(*pluginInvokableTool)
		return ok && p.edaID >= 9860004 && p.edaID <= 9860021
	})
}
