package externalagent

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/execute"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/schema"
)

func TestAgentTopology(t *testing.T) {
	ws := &schema.WorkflowSchema{Nodes: []*schema.NodeSchema{{Key: "loop", Type: entity.NodeTypeLoop}}, Connections: []*schema.Connection{
		{FromNode: "start", ToNode: "A"}, {FromNode: "start", ToNode: "B"}, {FromNode: "A", ToNode: "join"}, {FromNode: "B", ToNode: "join"},
	}}
	top := newTopology(ws)
	if !top.visible([]string{"start"}, []string{"join"}) || top.visible([]string{"A"}, []string{"B"}) ||
		!top.visible([]string{"B"}, []string{"join"}) || top.order([]string{"B"}) >= top.order([]string{"join"}) {
		t.Fatal("graph order")
	}
	a, b := execute.InterruptEventIndexPrefix+"0", execute.InterruptEventIndexPrefix+"1"
	if top.visible([]string{"batch", a, "A"}, []string{"batch", b, "join"}) || !top.visible([]string{"loop", a, "A"}, []string{"loop", b, "A"}) {
		t.Fatal("batch / loop visibility")
	}
	r, err := (&Config{Settings: &vo.ExternalAgentSettings{Mode: "workflow", ExportHistory: true}, Format: "text"}).Build(context.Background(), &schema.NodeSchema{OutputTypes: map[string]*vo.TypeInfo{
		"answer": {Type: vo.DataTypeString}, "session_history": {Type: vo.DataTypeString},
	}}, schema.WithWorkflowSchema(ws))
	if err != nil || r.(*Runner).key != "answer" {
		t.Fatal("history interferes with output", err)
	}
}
func TestLegacyDisabled(t *testing.T) {
	_, e := (&Runner{}).Invoke(context.Background(), nil)
	if e == nil || !strings.Contains(e.Error(), "A2A") {
		t.Fatal(e)
	}
}

func TestFormats(t *testing.T) {
	r := Runner{format: "json", fields: map[string]*vo.TypeInfo{"parts": {Type: vo.DataTypeArray, ElemTypeInfo: &vo.TypeInfo{Type: vo.DataTypeInteger}}}}
	out, e := r.output(map[string]any{"text": `{"parts":[8],"extra":0}`})
	if e != nil || out["parts"].([]any)[0] != int64(8) || len(out) != 1 {
		t.Fatal(e, out)
	}
	for _, bad := range []string{"oops", `{}`, `{"parts":["eight"]}`} {
		if _, e = r.output(map[string]any{"text": bad}); e == nil {
			t.Fatal(bad)
		}
	}
	r.format = "text"
	r.key = "answer"
	out, e = r.output(map[string]any{"text": "yes"})
	if e != nil || out["answer"] != "yes" {
		t.Fatal(out)
	}
}

func TestGuidance(t *testing.T) {
	for _, c := range []struct {
		format   string
		kind     vo.DataType
		contains string
	}{
		{"text", vo.DataTypeString, ""}, {"markdown", vo.DataTypeString, "Strictly reply in valid Markdown"}, {"json", vo.DataTypeString, ""}, {"json", vo.DataTypeInteger, "Strictly reply in valid JSON"},
	} {
		v, err := (&Config{Format: c.format}).Build(context.Background(), &schema.NodeSchema{OutputTypes: map[string]*vo.TypeInfo{"answer": {Type: c.kind}}})
		if err != nil {
			t.Fatal(err)
		}
		suffix := v.(*Runner).guidance
		if (c.contains == "" && suffix != "") || !strings.Contains(suffix, c.contains) || (c.kind == vo.DataTypeInteger && !strings.Contains(suffix, "answer")) {
			t.Fatal(suffix)
		}
	}
	prompt, images, err := renderTask(context.Background(), map[string]any{"task": "look", "pic": "url", "count": 3}, []string{"pic"}, nil)
	if err != nil || len(images) != 1 || strings.Contains(prompt, "url") || !strings.Contains(prompt, "count") {
		t.Fatal(prompt, images, err)
	}
}

func TestPromptVariables(t *testing.T) {
	tpl := "Read {{items[0].name}} from {{pic}}"
	got, images, err := renderTask(context.Background(), map[string]any{"items": []any{map[string]any{"name": "R1"}}, "pic": "url", "task": "unused"}, []string{"pic"}, &tpl)
	if err != nil || got != "Read R1 from [image 1]" || len(images) != 1 {
		t.Fatal(got, images, err)
	}
}

func TestOptionalPrompt(t *testing.T) {
	tpl := ""
	got, _, err := renderTask(context.Background(), map[string]any{"unused": "private"}, nil, &tpl)
	if err != nil || got == "" || strings.Contains(got, "private") {
		t.Fatal(got, err)
	}
}

func TestVariableGroupSelectsOneConversation(t *testing.T) {
	key := t.TempDir() + "/key"
	if e := os.WriteFile(key, make([]byte, 32), 0600); e != nil {
		t.Fatal(e)
	}
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", key)
	ctx := context.Background()
	x := &execute.Context{NodeCtx: &execute.NodeCtx{NodePath: []string{"one"}}, AppVarStore: execute.NewAppVariables()}
	x.RootWorkflowBasic = &entity.WorkflowBasic{}
	x.RootWorkflowBasic.ID = 1
	x.RootWorkflowBasic.SpaceID = 2
	x.ExeCfg.Operator = 3
	ws := &schema.WorkflowSchema{Connections: []*schema.Connection{{FromNode: "one", ToNode: "two"}}}
	r := Runner{settings: vo.ExternalAgentSettings{Mode: "workflow", GroupInput: "project_id", History: 10, ExportHistory: true},
		topology: newTopology(ws), resource: strings.Repeat("a", 32), key: "answer", format: "text"}
	open := func(v any) string {
		s, err := r.openSession(x, map[string]any{"project_id": v})
		if err != nil {
			t.Fatal(err)
		}
		return s.History()
	}
	for _, bad := range []any{nil, " ", []string{"42"}, map[string]any{"value": 42}, false} {
		if _, err := r.openSession(x, map[string]any{"project_id": bad}); err == nil {
			t.Fatal("invalid group accepted", bad)
		}
	}
	first, err := r.openSession(x, map[string]any{"project_id": int64(42)})
	if err != nil {
		t.Fatal(err)
	}
	out, err := r.finish(ctx, x, first, "question", map[string]any{"text": "answer_42"})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(out[historyOutput].(string), "answer_42") {
		t.Fatal("missing typed result", out)
	}
	x.NodePath = []string{"two"}
	if open("43") != "" || !strings.Contains(open(" 42 "), "answer_42") {
		t.Fatal("variable group mismatch")
	}
	r.settings.GroupInput = ""
	r.settings.Group = "42"
	if !strings.Contains(open(nil), "answer_42") {
		t.Fatal("fixed and dynamic groups did not match")
	}
	r.settings = vo.ExternalAgentSettings{Mode: "independent"}
	s, err := r.openSession(x, nil)
	if s != nil || err != nil {
		t.Fatal("independent node opened shared history", err)
	}
}

func TestDSHSettings(t *testing.T) {
	r := Runner{settings: vo.ExternalAgentSettings{
		SystemPrompt: "Role {{role}} with {{pic}}", Profile: "coze-standard", Effort: "max", AllowWeb: true,
	}, images: []string{"pic"}}
	ctx := context.Background()
	args := map[string]any{"role": "reviewer", "pic": "hidden-url"}
	opt, e := r.modelOptions(ctx, "dsh", args)
	if e != nil || opt.SystemPrompt != "Role reviewer with [image 1]" || !opt.AllowWeb || opt.Effort != "max" || args["pic"] != "hidden-url" {
		t.Fatal(e, opt)
	}
	if _, e := r.modelOptions(ctx, "", args); e == nil {
		t.Fatal("system instructions reached non-DSH runtime")
	}
	r.settings = vo.ExternalAgentSettings{}
	if opt, err := r.modelOptions(ctx, "dsh", nil); err != nil || opt.Effort != "low" || opt.AllowWeb {
		t.Fatal("unexpected DSH defaults", opt, err)
	}
	if opt, err := r.modelOptions(ctx, "codex", nil); err != nil || opt.Effort != "" {
		t.Fatal("DSH defaults leaked into Codex", opt, err)
	}
	r.settings = vo.ExternalAgentSettings{Profile: "coze-custom", Effort: "high",
		Permissions: &vo.DSHPermissions{Sandbox: "workspace-write", Approval: "ask"}}
	if opt, err := r.modelOptions(ctx, "dsh", nil); err != nil || opt.Effort != "high" ||
		opt.Permissions.Sandbox != "workspace-write" || opt.Permissions.Approval != "never" || r.settings.Permissions.Approval != "ask" {
		t.Fatal("lost explicit DSH settings", opt, err)
	}
	for _, profile := range []string{"coze-eda", "coze-edit", "coze-read", "coze-extract"} {
		r.settings = vo.ExternalAgentSettings{Profile: profile}
		o, e := r.modelOptions(ctx, "dsh", args)
		if e != nil {
			t.Fatal(e)
		}
		if profile == "coze-edit" || profile == "coze-eda" {
			if o.Profile != "coze-custom" || !*o.Permissions.LegacyWrite || o.AllowWeb || *o.Permissions.LegacyTerminal != (profile == "coze-edit") || *o.Permissions.LegacyEDA != (profile == "coze-eda") {
				t.Fatal(profile, o)
			}
		} else if o.Profile != "coze-mini" || o.Permissions != nil {
			t.Fatal(profile, o)
		}
	}
}
