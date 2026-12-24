package llm

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
)

type cliCapture struct {
	model.ToolCallingChatModel
	names []string
}

func (m *cliCapture) WithTools(tools []*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	m.names = nil
	for _, t := range tools {
		m.names = append(m.names, t.Name)
	}
	return m, nil
}
func TestCLIModelScopeAndNames(t *testing.T) {
	ctx := context.Background()
	tools, gate, err := bindCLI(ctx, []string{"example"}, nil)
	if err != nil || len(tools) != 0 || gate != nil {
		t.Fatal("skill-only binding must not add any plugin", err, len(tools))
	}
	ctx = catalogSetup(t)
	for _, ids := range [][]string{nil, {"example"}} {
		tools, gate, err = bindCLI(ctx, ids, manuallyBound(t, ctx, 9860004, 9860005, 9860006, 9860018))
		if err != nil || len(tools) != 4 || gate == nil || len(gate.gated) != 4 {
			t.Fatal("manual binding", err)
		}
	}
	capture := &cliCapture{}
	gate.ToolCallingChatModel = capture
	for _, item := range tools {
		info, e := item.Info(ctx)
		if e != nil {
			t.Fatal(e)
		}
		gate.all = append(gate.all, info)
	}
	gate.all = append(gate.all, &schema.ToolInfo{Name: "skill_read"})
	dir := t.TempDir()
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	b, _ := json.Marshal(map[string]any{"user": "10", "space": "20", "cli": []string{"cli_detect", "cli_help"}})
	if err := os.WriteFile(filepath.Join(dir, ".desktop.json"), b, 0600); err != nil {
		t.Fatal(err)
	}
	old := externalagents.CLIWorkflowScope
	defer func() { externalagents.CLIWorkflowScope = old }()
	s := externalagents.CLIScope{User: 10, Space: 20, Task: 123}
	externalagents.CLIWorkflowScope = func(context.Context) externalagents.CLIScope { return s }
	input := []*schema.Message{schema.SystemMessage("base")}
	_, messages, err := gate.bind(ctx, input)
	if err != nil || len(capture.names) != 3 || !slices.Contains(capture.names, "cli_detect") || !slices.Contains(capture.names, "cli_help") || !strings.Contains(messages[0].Content, "cli_help") || input[0].Content != "base" {
		t.Fatal(err, capture.names)
	}
	b, _ = json.Marshal(map[string]any{"user": "10", "space": "20", "cli": []string{"cli_detect", "cli_search", "cli_doc_api"}})
	if err := os.WriteFile(filepath.Join(dir, ".desktop.json"), b, 0600); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		prompt string
		parts  bool
	}{
		{"在元器件库里搜索 ESP32 器件，给出料号。", true},
		{"帮我查一下电阻的料号", true},
		{"Find a component in the parts library", true},
		{"lceda-pro --search component", false},
		{"查元器件库能用哪些命令", false},
		{"在 CLI 命令名中搜索 session", false},
		{"搜一下 mode", false},
	} {
		turn := []*schema.Message{schema.SystemMessage("元件库搜索"), schema.UserMessage("上轮查找元器件"), schema.UserMessage(test.prompt), schema.ToolMessage("查询元件", "id")}
		_, got, e := gate.bind(ctx, turn)
		hasSearch := slices.Contains(capture.names, "cli_search")
		if e != nil || hasSearch == test.parts || strings.Contains(got[0].Content, "--search → cli_search") != hasSearch || !slices.Contains(capture.names, "cli_doc_api") {
			t.Fatal("component routing", test.prompt, e, capture.names)
		}
	}
	if !componentLookup([]*schema.Message{{Role: schema.User, MultiContent: []schema.ChatMessagePart{{Type: schema.ChatMessagePartTypeText, Text: "查找元件"}}}}) {
		t.Fatal("multimodal content not routed")
	}
	s.Space = 99
	_, _, err = gate.bind(ctx, input)
	if err != nil || len(capture.names) != 1 {
		t.Fatal("cached permissions leaked", err, capture.names)
	}
}
