package llm

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/cloudwego/eino/components/tool"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/execute"
	"strconv"
	"strings"
)

// IDs come from the node, never from model arguments. Resolve the owner at invocation time.
type skillTool struct {
	cliGate *cliModel
	remote  bool
	ids     []string
	info    *schema.ToolInfo
}

func (t *skillTool) Info(context.Context) (*schema.ToolInfo, error) { return t.info, nil }
func SkillTools(ids []string, remote ...bool) []tool.BaseTool {
	if len(ids) == 0 {
		return nil
	}
	var tools []tool.BaseTool
	text := func(desc string, required bool) *schema.ParameterInfo {
		return &schema.ParameterInfo{Type: schema.String, Desc: desc, Required: required}
	}
	number := func(desc string) *schema.ParameterInfo {
		return &schema.ParameterInfo{Type: schema.Integer, Desc: desc}
	}
	array := func(desc string) *schema.ParameterInfo {
		return &schema.ParameterInfo{Type: schema.Array, Desc: desc, ElemInfo: text("value", false)}
	}
	add := func(name, desc string, m map[string]*schema.ParameterInfo) {
		m["skill"] = &schema.ParameterInfo{Type: schema.Integer, Desc: "1-based skill number in the bound skill catalog", Required: true}
		tools = append(tools, &skillTool{ids: ids, remote: len(remote) > 0 && remote[0], info: &schema.ToolInfo{Name: name, Desc: desc, ParamsOneOf: schema.NewParamsOneOfByParams(m)}})
	}
	add("skill_files", "Search paths inside a bound skill. Returns files with the runnable flag. Paginate with next.", map[string]*schema.ParameterInfo{
		"query": text("Substring of path", false), "offset": number("File offset"), "scripts": {Type: schema.Boolean, Desc: "Only Node.js and Python files"},
	})
	add("skill_read", "Read a bound SKILL.md, reference, script, template or example as text. Continue at next byte if next < total.", map[string]*schema.ParameterInfo{
		"path": text("Exact package-relative path. Default SKILL.md", false), "offset": number("Byte offset supplied by previous read"),
	})
	add("skill_run", "Execute one approved entry in the runtime specified in the catalog. cwd is the package root. Use inputs/ for new files and outputs/ for artifacts. Check stdout, stderr, exit_code and files. Include exact download links for users.", map[string]*schema.ParameterInfo{
		"script": text("Exact relative path. Never use a shell or a command line.", true),
		"args":   array("Separate argv values without executable or script name, e.g. [\"--doc\",\"BOARD\",\"...\"]"),
		"stdin":  text("Optional standard input", false),
		"inputs": {Type: schema.Array, Desc: "Create inputs/<name> from text or a previous same-skill output. With unpack=true, a ZIP is extracted below inputs/<name>/ preserving its archived top-level folder.", ElemInfo: &schema.ParameterInfo{Type: schema.Object, SubParams: map[string]*schema.ParameterInfo{
			"name": text("Filename under inputs/", true), "text": text("UTF-8 content", false), "run": text("Previous run id", false), "file": text("Previous output name", false), "unpack": {Type: schema.Boolean, Desc: "Extract this ZIP in inputs/<name>/ so a later script can edit the folder"},
		}}},
		"outputs": array("Optional relative paths to collect. Folders returned as ZIP. Default: contents of outputs/."),
	})
	if len(remote) == 0 || !remote[0] {
		tools[len(tools)-1].(*skillTool).info.Desc += " 优先使用已绑定的对应插件工具。未配置对应插件时才用 skill_run 兜底，仅限已授权入口。不要绕过插件拒绝、超时或审核。"
	}
	return tools
}
func (t *skillTool) InvokableRun(ctx context.Context, args string, opts ...tool.Option) (string, error) {
	x := execute.GetExeCtx(ctx)
	if x == nil || x.RootWorkflowBasic == nil {
		return "", fmt.Errorf("missing skill execution context")
	}
	payload, err := t.call(ctx, x.ExeCfg.Operator, x.RootWorkflowBasic.SpaceID, args)
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	if err != nil {
		payload = map[string]string{"error": err.Error()}
	}
	b, err := json.Marshal(payload)
	return string(b), err
}
func (t *skillTool) call(ctx context.Context, uid, space int64, args string) (any, error) {
	var q struct {
		Skill   json.Number `json:"skill"`
		Path    string      `json:"path"`
		Query   string      `json:"query"`
		Scripts bool        `json:"scripts"`
		Offset  int         `json:"offset"`
		SaveAs  string      `json:"save_as"`
		Content string      `json:"content"`
		externalagents.SkillCommand
	}
	if err := json.Unmarshal([]byte(args), &q); err != nil {
		return nil, err
	}
	i, err := strconv.Atoi(strings.TrimSpace(q.Skill.String()))
	if err != nil || i < 1 || i > len(t.ids) {
		return nil, fmt.Errorf("use the numeric index of a bound skill, 1..%d", len(t.ids))
	}
	if q.SaveAs != "" || q.Content != "" {
		if t.remote || t.info.Name != "skill_files" || q.Query != "" || q.Offset != 0 || q.Scripts {
			return nil, fmt.Errorf("不支持的文件操作")
		}
		return externalagents.CurrentCLI(ctx).StageCLIFile(ctx, t.ids[i-1], q.SaveAs, q.Content)
	}
	if !t.remote && t.cliGate != nil && t.info.Name == "skill_run" && (q.Script == "lceda-pro" || q.Script == "easyeda-pro" || q.Script == "scripts/detect-easyeda-cli.ps1") && (t.cliGate.explicit || externalagents.CurrentCLI(ctx).Official(t.ids)) {
		return nil, fmt.Errorf("本任务的 CLI 操作只能通过已授权的 EasyEDA CLI 工具执行，请使用 cli_detect 或相应的 cli_* 工具")
	}
	return externalagents.SkillAction(ctx, uid, space, t.info.Name, externalagents.SkillRequest{
		Skill: externalagents.Skill{ID: t.ids[i-1]}, Remote: t.remote, Query: q.Query, Offset: q.Offset, Scripts: q.Scripts, Path: q.Path, Run: q.SkillCommand,
	})
}
