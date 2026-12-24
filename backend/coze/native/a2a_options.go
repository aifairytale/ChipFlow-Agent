package externalagents

import (
	"context"
	"errors"
	"regexp"
	"slices"
	"strings"
)

// Optional Agent Card extension. Generic A2A agents get the unchanged message.
// Only send explicitly selected options when the service advertises them.
const OptionsURI = "https://chipflow.local/a2a/model-options/v1"

type ModelSpec struct {
	ID      string   `json:"id"`
	Efforts []string `json:"efforts"`
}
type ProfileSpec struct {
	ID          string `json:"id"`
	Name        string `json:"name"`
	Description string `json:"description"`
}

type DSHPermissions struct {
	Sandbox  string `json:"sandbox,omitempty"`
	Approval string `json:"approval,omitempty"`

	// A nil allow list preserves older graphs. An explicit list controls the
	// DSH native tool registry. MCP tools are selected separately by server.
	Allow                     *[]string           `json:"allow,omitempty"`
	DisableTools              bool                `json:"disableTools,omitempty"`
	AdditionalWritableRoots   []string            `json:"additionalWritableRoots,omitempty"`
	SkillScripts              bool                `json:"skillScripts,omitempty"`
	NativeRun                 bool                `json:"nativeRun,omitempty"`
	MCP                       map[string][]string `json:"mcp,omitempty"`
	EnableRunInBackground     bool                `json:"enableRunInBackground,omitempty"`
	PromoteOnTimeout          bool                `json:"promoteOnTimeout,omitempty"`
	MaxActiveSubagents        int                 `json:"maxActiveSubagents,omitempty"`
	MaxDepth                  int                 `json:"maxDepth,omitempty"`
	MaxConcurrentJobsPerOwner int                 `json:"maxConcurrentJobsPerOwner,omitempty"`

	// Only old graphs carry these flags. Keep explicit denials when replaying them.
	LegacyWrite    *bool `json:"write,omitempty"`
	LegacyTerminal *bool `json:"terminal,omitempty"`
	LegacyEDA      *bool `json:"eda,omitempty"`
}

type ModelOptions struct {
	AllowWeb     bool            `json:"allowWeb,omitempty"`
	SystemPrompt string          `json:"systemPrompt,omitempty"`
	Permissions  *DSHPermissions `json:"permissions,omitempty"`
	Profile      string          `json:"profile,omitempty"`
	Model        string          `json:"model,omitempty"`
	Effort       string          `json:"effort,omitempty"`
}
type DSHServer struct {
	ID    string   `json:"id"`
	Tools []string `json:"tools"`
}

type Capabilities struct {
	DSHMCP         []DSHServer   `json:"dshMcp,omitempty"`
	DSHEfforts     []string      `json:"dshEfforts,omitempty"`
	Profiles       []ProfileSpec `json:"profiles,omitempty"`
	DefaultProfile string        `json:"defaultProfile,omitempty"`
	Models         []ModelSpec   `json:"models"`
	Preferred      string        `json:"preferred,omitempty"`
}

var modelPattern = regexp.MustCompile("^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,95}$")

var profilePattern = regexp.MustCompile("^[a-z][a-z0-9-]{0,47}$")

func (c Capabilities) clean() *Capabilities {
	out := &Capabilities{}
	for _, server := range c.DSHMCP {
		if !mcpName.MatchString(server.ID) || len(out.DSHMCP) >= 32 ||
			slices.ContainsFunc(out.DSHMCP, func(other DSHServer) bool { return other.ID == server.ID }) {
			continue
		}
		row := DSHServer{ID: server.ID}
		for _, name := range server.Tools {
			if mcpName.MatchString(name) && len(row.Tools) < 128 && !slices.Contains(row.Tools, name) {
				row.Tools = append(row.Tools, name)
			}
		}
		if len(row.Tools) > 0 {
			out.DSHMCP = append(out.DSHMCP, row)
		}
	}
	for _, effort := range []string{"off", "low", "high", "max"} {
		if slices.Contains(c.DSHEfforts, effort) {
			out.DSHEfforts = append(out.DSHEfforts, effort)
		}
	}
	seen := map[string]bool{}
	for _, p := range c.Profiles {
		if !profilePattern.MatchString(p.ID) || seen[p.ID] || p.Name == "" || len(p.Name) > 96 || len(p.Description) > 600 || len(out.Profiles) >= 32 {
			continue
		}
		seen[p.ID] = true
		out.Profiles = append(out.Profiles, p)
		if p.ID == c.DefaultProfile {
			out.DefaultProfile = p.ID
		}
	}
	for _, m := range c.Models {
		if !modelPattern.MatchString(m.ID) || len(out.Models) >= 100 {
			continue
		}
		row := ModelSpec{ID: m.ID}
		for _, e := range m.Efforts {
			if slices.Contains([]string{"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}, e) && !slices.Contains(row.Efforts, e) {
				row.Efforts = append(row.Efforts, e)
			}
		}
		if m.ID == c.Preferred {
			out.Preferred = m.ID
		}
		out.Models = append(out.Models, row)
	}
	return out
}
func (opt ModelOptions) Check(ctx context.Context, a Record) error {
	if opt == (ModelOptions{}) {
		return nil
	}
	asset, e := verify(ctx, a)
	if e != nil {
		return e
	}
	if asset.Runtime == "dsh" {
		return opt.checkDSH(asset.Options)
	}
	if opt.SystemPrompt != "" || opt.Permissions != nil || opt.AllowWeb {
		return errors.New("仅 Coze 专属 DSH 支持系统提示词和执行权限")
	}
	if opt.Profile != "" {
		if asset.Options == nil || !slices.ContainsFunc(asset.Options.Profiles, func(p ProfileSpec) bool { return p.ID == opt.Profile }) {
			return errors.New("外部 Agent 不支持此 Profile，请重新选择或恢复默认值")
		}
		if opt.Model == "" && opt.Effort == "" {
			return nil
		}
	}
	if asset.Options != nil {
		for _, m := range asset.Options.Models {
			if m.ID == opt.Model && (opt.Effort == "" || slices.Contains(m.Efforts, opt.Effort)) {
				return nil
			}
		}
	}
	return errors.New("外部 Agent 不支持该模型或思考强度，请检查参数或恢复默认值")
}

func (opt ModelOptions) checkDSH(c *Capabilities) error {
	if c == nil || opt.Model != "" || (opt.Effort != "" && !slices.Contains(c.DSHEfforts, opt.Effort)) {
		return errors.New("DSH 思考强度无效，请检查参数或恢复默认值")
	}
	if len(opt.SystemPrompt) > 64<<10 {
		return errors.New("渲染后的 DSH 系统提示词超过 64 KB")
	}
	name := opt.Profile
	if name == "" {
		name = c.DefaultProfile
	}
	if !slices.ContainsFunc(c.Profiles, func(p ProfileSpec) bool { return p.ID == name }) {
		return errors.New("DSH 执行权限无效，请重新选择 Profile")
	}
	p := opt.Permissions
	if (name == "coze-custom") != (p != nil) || p != nil && !p.valid() {
		return errors.New("DSH 权限无效，请检查自定义工具和目录设置")
	}
	if p != nil && !p.DisableTools {
		for id, tools := range p.MCP {
			index := slices.IndexFunc(c.DSHMCP, func(v DSHServer) bool { return v.ID == id })
			if index < 0 {
				return errors.New("所选 MCP 服务不可用，请重新选择")
			}
			for _, tool := range tools {
				if !slices.Contains(c.DSHMCP[index].Tools, tool) {
					return errors.New("所选 MCP 工具不可用，请重新选择")
				}
			}
		}
	}
	return nil
}

var mcpName = regexp.MustCompile("^[A-Za-z0-9_-]{1,48}$")
var dshRoot = regexp.MustCompile(`^[A-Za-z]:\\[^<>:"|?*\x00-\x1f]+$`)

var dshTools = []string{
	"read", "read_image", "write", "edit", "apply_patch", "glob", "grep", "pwsh", "skill", "todo_write",
	"subagent", "subagent_fork", "send_message", "wait_agent", "list_agents", "interrupt_agent", "workflow",
	"team_task_create", "team_task_list", "team_task_get", "team_task_update",
	"job_list", "job_output", "job_kill",
}

func (p *DSHPermissions) LoadSkills() bool {
	return p == nil || (!p.DisableTools && (p.Allow == nil || slices.Contains(*p.Allow, "skill")))
}

func (p DSHPermissions) valid() bool {
	if p.Approval != "" && p.Approval != "never" && p.Approval != "ask" {
		return false
	}
	if p.MaxActiveSubagents < 0 || p.MaxActiveSubagents > 64 || p.MaxDepth < 0 || p.MaxDepth > 16 ||
		p.MaxConcurrentJobsPerOwner < 0 || p.MaxConcurrentJobsPerOwner > 64 || len(p.MCP) > 32 || len(p.AdditionalWritableRoots) > 16 {
		return false
	}
	if p.Allow == nil && (p.SkillScripts || p.NativeRun || len(p.MCP) > 0 || p.EnableRunInBackground || p.PromoteOnTimeout ||
		p.MaxActiveSubagents > 0 || p.MaxDepth > 0 || p.MaxConcurrentJobsPerOwner > 0 || len(p.AdditionalWritableRoots) > 0) {
		return false
	}
	if p.Allow != nil {
		if p.Sandbox == "" || len(*p.Allow) > len(dshTools) {
			return false
		}
		for _, name := range *p.Allow {
			if !slices.Contains(dshTools, name) {
				return false
			}
		}
		for id, tools := range p.MCP {
			if !mcpName.MatchString(id) || len(tools) > 128 {
				return false
			}
			for _, tool := range tools {
				if !mcpName.MatchString(tool) {
					return false
				}
			}
		}
		for _, path := range p.AdditionalWritableRoots {
			if p.Sandbox != "workspace-write" || len(path) > 2048 || !dshRoot.MatchString(path) || strings.Contains(path, "/") {
				return false
			}
			for _, part := range strings.Split(path[3:], "\\") {
				if part == "" || strings.HasSuffix(part, ".") || strings.HasSuffix(part, " ") {
					return false
				}
			}
		}
	}
	if p.Sandbox != "" {
		return slices.Contains([]string{"read-only", "workspace-write", "danger-full-access"}, p.Sandbox) &&
			p.LegacyWrite == nil && p.LegacyTerminal == nil && p.LegacyEDA == nil
	}
	// Legacy permissions are all-or-nothing. A partial or mixed payload must fail closed.
	return p.LegacyWrite != nil && p.LegacyTerminal != nil && p.LegacyEDA != nil &&
		(*p.LegacyWrite || !*p.LegacyTerminal && !*p.LegacyEDA)
}
