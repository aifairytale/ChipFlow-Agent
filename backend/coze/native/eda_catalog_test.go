package llm

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/cloudwego/eino/components/tool"
	plugin "github.com/coze-dev/coze-studio/backend/crossdomain/plugin"
	"github.com/coze-dev/coze-studio/backend/crossdomain/plugin/model"
	wf "github.com/coze-dev/coze-studio/backend/crossdomain/workflow/model"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	catalog "github.com/coze-dev/coze-studio/backend/domain/plugin/conf"
	"github.com/coze-dev/coze-studio/backend/domain/plugin/entity"
	call "github.com/coze-dev/coze-studio/backend/domain/plugin/service/tool"
	workflow "github.com/coze-dev/coze-studio/backend/domain/workflow/entity"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/execute"
	pluginNode "github.com/coze-dev/coze-studio/backend/domain/workflow/internal/nodes/plugin"
)

// Load Studio's real product catalog and custom tool registry, substituting only
// the application's DB-backed RPC facade. No tests register fake product IDs.
type cliCatalog struct{ plugin.PluginService }

func (cliCatalog) MGetOnlinePlugins(ctx context.Context, ids []int64) ([]*model.PluginInfo, error) {
	list := []*model.PluginInfo{}
	for _, id := range ids {
		p, ok := catalog.GetPluginProduct(id)
		if !ok {
			return nil, fmt.Errorf("plugin %d missing", id)
		}
		list = append(list, p.Info)
	}
	return list, nil
}
func (cliCatalog) MGetOnlineTools(ctx context.Context, ids []int64) ([]*model.ToolInfo, error) {
	list := []*model.ToolInfo{}
	for _, id := range ids {
		t, ok := catalog.GetToolProduct(id)
		if !ok {
			return nil, fmt.Errorf("tool %d missing", id)
		}
		list = append(list, t.Info)
	}
	return list, nil
}
func (cliCatalog) ExecuteTool(ctx context.Context, req *model.ExecuteToolRequest, opts ...model.ExecuteToolOpt) (*model.ExecuteToolResponse, error) {
	args, err := productArgs(ctx, req.UserID, req.ToolID, req.ArgumentsInJson)
	if err != nil {
		return nil, err
	}
	_, out, err := call.NewCustomCallImpl().Do(ctx, args)
	return &model.ExecuteToolResponse{TrimmedResp: out, RawResp: out, Tool: args.Tool}, err
}

func productArgs(ctx context.Context, user string, id int64, body string) (*call.InvocationArgs, error) {
	p, _ := catalog.GetPluginProduct(986)
	info, ok := catalog.GetToolProduct(id)
	if !ok || info.Info.PluginID != 986 {
		return nil, fmt.Errorf("unknown tool id %d", id)
	}
	return call.NewInvocationArgs(ctx, &call.InvocationArgsBuilder{
		ArgsInJson: body, UserID: user, Tool: info.Info, Plugin: entity.NewPluginInfo(p.Info),
		AuthInfo: &call.AuthInfo{}, PluginManifest: p.Info.Manifest, ServerURL: *p.Info.ServerURL})
}

func catalogSetup(t *testing.T) context.Context {
	t.Helper()
	root, err := filepath.Abs("../../../../..")
	if err != nil {
		t.Fatal(err)
	}
	dir := t.TempDir()
	if err = os.Mkdir(filepath.Join(dir, "resources"), 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.Symlink(filepath.Join(root, "conf"), filepath.Join(dir, "resources/conf")); err != nil {
		t.Fatal(err)
	}
	t.Chdir(dir)
	ctx := context.Background()
	if err = catalog.InitConfig(ctx); err != nil {
		t.Fatal(err)
	}
	old := plugin.DefaultSVC()
	plugin.SetDefaultSVC(cliCatalog{})
	t.Cleanup(func() { plugin.SetDefaultSVC(old) })
	return ctx
}

func manuallyBound(t *testing.T, ctx context.Context, ids ...int64) []tool.BaseTool {
	t.Helper()
	rows := []string{}
	for _, id := range ids {
		rows = append(rows, fmt.Sprintf(`{"plugin_id":"986","api_id":"%d","plugin_version":"v1.0.0"}`, id))
	}
	var cfg vo.FCParam
	if err := json.Unmarshal([]byte(`{"pluginFCParam":{"pluginList":[`+strings.Join(rows, ",")+`]}}`), &cfg); err != nil {
		t.Fatal(err)
	}
	list, _, err := BoundTools(ctx, &cfg)
	if err != nil {
		t.Fatal(err)
	}
	return list
}

func TestCLIBuiltinCatalog(t *testing.T) {
	ctx := catalogSetup(t)
	p, ok := catalog.GetPluginProduct(986)
	if !ok || len(p.ToolIDs) != 21 {
		t.Fatalf("CLI catalog: %v", p)
	}
	names := []string{"eda_status", "eda_docs", "eda_validate"}
	for _, r := range externalagents.CLIRegistry {
		names = append(names, r.Name)
	}
	for i, want := range names {
		id := int64(9860001 + i)
		info, ok := catalog.GetToolProduct(id)
		if !ok || info.Info.GetName() != want || info.Info.GetDesc() == "" {
			t.Fatalf("bad metadata for %s", want)
		}
		if _, err := info.Info.Operation.ToEinoSchemaParameterInfo(ctx); err != nil {
			t.Fatal(want, err)
		}
	}
	a, err := productArgs(ctx, "10", 9860016, `{"session":"S1","fn":"run","args":{"boardName":"PCB1"},"timeout":120000}`)
	if err != nil || fmt.Sprint(a.Body["timeout"]) != "120000" || !strings.Contains(fmt.Sprint(a.Body["args"]), "PCB1") {
		t.Fatal("Coze body filtering", err, a)
	}
	if _, err := productArgs(ctx, "10", 9860016, `{"session":"S1","fn":"run","args":[]}`); err == nil {
		t.Fatal("array args accepted")
	}
	if _, _, err := call.NewCustomCallImpl().Do(ctx, a); err == nil {
		t.Fatal("unscoped dispatch")
	}
	subset := manuallyBound(t, ctx, 9860004, 9860004, 9860018)
	list, gate, err := bindCLI(ctx, []string{"also-bound"}, subset)
	if err != nil || len(list) != 2 || gate == nil || !gate.explicit || len(gate.gated) != 2 {
		t.Fatal("manual subset", err)
	}
	all := manuallyBound(t, ctx, p.ToolIDs...)
	list, gate, err = bindCLI(ctx, []string{"also-bound"}, all)
	if err != nil || len(list) != 18 || gate == nil {
		t.Fatal("mixed legacy", err, len(list))
	}
	if len(ExternalTools(list)) != 0 {
		t.Fatal("desktop plugin forwarded to A2A")
	}
	onlyOld := manuallyBound(t, ctx, 9860001, 9860002, 9860003)
	list, gate, err = bindCLI(ctx, []string{"also-bound"}, onlyOld)
	if err != nil || len(list) != 3 || gate != nil {
		t.Fatal("legacy-only binding changed")
	}
}

// Opt in to safe reads against a running Windows worker from its trusted WSL host.
func TestCLIWindowsPlugin(t *testing.T) {
	dir := os.Getenv("CHIPFLOW_CLI_SMOKE_DIR")
	if dir == "" {
		t.Skip("requires WSL worker")
	}
	ctx := catalogSetup(t)
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	var cfg struct{ User, Space string }
	raw, err := os.ReadFile(filepath.Join(dir, ".desktop.json"))
	if err != nil || json.Unmarshal(raw, &cfg) != nil {
		t.Fatal("missing desktop")
	}
	user, _ := strconv.ParseInt(cfg.User, 10, 64)
	space, _ := strconv.ParseInt(cfg.Space, 10, 64)
	execCfg := wf.ExecuteConfig{Operator: user}
	h := execute.NewRootWorkflowHandler(&workflow.WorkflowBasic{ID: 1, SpaceID: space}, time.Now().UnixNano(), false, make(chan *execute.Event, 8), nil, execCfg, 1)
	ctx, err = execute.PrepareRootExeCtx(ctx, h.(*execute.WorkflowHandler))
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if err := externalagents.CurrentCLI(ctx).Finish(); err != nil {
			t.Error(err)
		}
	}()
	for _, test := range []struct {
		id   int64
		args map[string]any
		key  string
	}{
		{9860001, map[string]any{}, "version"},
		{9860002, map[string]any{"scope": "api", "keyword": "SourcePrimitiveWire"}, "result"},
		{9860003, map[string]any{"source": "intentionally invalid"}, "ok"},
		{9860004, map[string]any{"doctor": true}, "result"},
		{9860018, map[string]any{"search": "SourcePrimitiveWire"}, "result"},
	} {
		// Exercise the pinned 0.5.1 canvas shape, including previously saved versions.
		canvas := fmt.Sprintf(`{"id":"100002","type":"4","data":{"nodeMeta":{"title":"EasyEDA CLI"},"inputs":{"apiParam":[
            {"name":"pluginID","input":{"type":"string","value":{"type":"literal","content":"986"}}},
            {"name":"apiID","input":{"type":"string","value":{"type":"literal","content":"%d"}}},
            {"name":"pluginVersion","input":{"type":"string","value":{"type":"literal","content":"v1.0.0"}}}
        ]},"outputs":[]}}`, test.id)
		var node vo.Node
		if err := json.Unmarshal([]byte(canvas), &node); err != nil {
			t.Fatal(err)
		}
		cfg := pluginNode.Config{}
		ns, e := cfg.Adapt(ctx, &node)
		if e != nil || cfg.PluginID != 986 || cfg.ToolID != test.id {
			t.Fatalf("draft adaptation %d: %v", test.id, e)
		}
		impl, e := cfg.Build(ctx, ns)
		if e != nil {
			t.Fatal(e)
		}
		out, e := impl.(*pluginNode.Plugin).Invoke(ctx, test.args)
		if e != nil || out[test.key] == nil {
			t.Fatalf("plugin node %d %v", test.id, e)
		}
		if test.id == 9860003 && out["ok"] != false || test.id != 9860003 && out["ok"] != true {
			t.Fatalf("unexpected native status %d", test.id)
		}
		t.Logf("plugin node %d key=%s ok=%v", test.id, test.key, out["ok"])
	}
	cl := manuallyBound(t, ctx, 9860007)[0]
	reply, err := cl.(tool.InvokableTool).InvokableRun(ctx, "{}", execute.WithExecuteConfig(execCfg))
	if err != nil || !strings.Contains(reply, "connected") {
		t.Fatal("manual LLM binding", err)
	}
	t.Log("manual LLM binding cli_doctor returned connected field")
}
