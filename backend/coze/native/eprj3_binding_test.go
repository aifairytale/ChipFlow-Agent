package externalagent

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/cloudwego/eino/compose"
	eino "github.com/cloudwego/eino/schema"
	crossplugin "github.com/coze-dev/coze-studio/backend/crossdomain/plugin"
	"github.com/coze-dev/coze-studio/backend/crossdomain/plugin/impl"
	workflow "github.com/coze-dev/coze-studio/backend/crossdomain/workflow/model"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	"github.com/coze-dev/coze-studio/backend/domain/plugin/conf"
	"github.com/coze-dev/coze-studio/backend/domain/plugin/dto"
	"github.com/coze-dev/coze-studio/backend/domain/plugin/repository"
	"github.com/coze-dev/coze-studio/backend/domain/plugin/service"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/execute"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/nodes/llm"
	"github.com/coze-dev/coze-studio/backend/infra/storage"
	"gorm.io/gorm"
)

// The service normally starts a token cleanup loop. This fixture has no OAuth tokens.
type noTokens struct{ repository.OAuthRepository }

func (noTokens) DeleteExpiredAuthorizationCodeTokens(context.Context, int64, int) error  { return nil }
func (noTokens) DeleteInactiveAuthorizationCodeTokens(context.Context, int64, int) error { return nil }
func (noTokens) GetAuthorizationCodeRefreshTokens(context.Context, int64, int) ([]*dto.AuthorizationCodeInfo, error) {
	return nil, nil
}

type eprj3Store struct {
	storage.Storage
	files map[string][]byte
}

func (s *eprj3Store) PutObject(_ context.Context, key string, b []byte, _ ...storage.PutOptFn) error {
	s.files[key] = b
	return nil
}
func (s *eprj3Store) GetObject(_ context.Context, key string) ([]byte, error) {
	return s.files[key], nil
}
func (s *eprj3Store) DeleteObject(_ context.Context, key string) error {
	delete(s.files, key)
	return nil
}

// Bind the exact canvas payload, including a non-empty version after a save.
// Use the actual Coze product repositories, executor and Eino tool invocations.
// Only the object store and OAuth housekeeping are local test doubles.
func TestEPRJ3WorkflowBinding(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	t.Chdir(dir)
	write := func(path, body string) {
		t.Helper()
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write("resources/conf/plugin/pluginproduct/plugin_meta.yaml", "[]")
	write("resources/conf/plugin/common/oauth_schema.json", "{}")
	if err := conf.InitConfig(ctx); err != nil {
		t.Fatal(err)
	}
	db, err := gorm.Open(nil, &gorm.Config{DisableAutomaticPing: true, DryRun: true})
	if err != nil {
		t.Fatal(err)
	}
	store := &eprj3Store{files: map[string][]byte{}}
	svc := service.NewService(&service.Components{DB: db, OSS: store, OAuthRepo: noTokens{},
		PluginRepo: repository.NewPluginRepo(&repository.PluginRepoComponents{DB: db}),
		ToolRepo:   repository.NewToolRepo(&repository.ToolRepoComponents{DB: db})})
	saved, oss := crossplugin.DefaultSVC(), externalagents.SkillStorage
	defer func() { crossplugin.SetDefaultSVC(saved); externalagents.SkillStorage = oss }()
	crossplugin.SetDefaultSVC(impl.InitDomainService(svc, store))
	externalagents.SkillStorage = store
	t.Run("ExploreBothProducts", func(t *testing.T) {
		// Match the native picker's full selection, including saved version stamps.
		var rows []map[string]any
		for _, id := range []int64{986, 987} {
			product, ok := conf.GetPluginProduct(id)
			if !ok {
				t.Fatalf("missing product %d", id)
			}
			for _, item := range product.GetPluginAllTools() {
				rows = append(rows, map[string]any{
					"plugin_id": strconv.FormatInt(id, 10), "api_id": strconv.FormatInt(item.Info.ID, 10),
					"api_name": item.Info.GetName(), "plugin_version": "1798111111", "is_draft": false, "plugin_from": 0,
				})
			}
		}
		payload, err := json.Marshal(map[string]any{"pluginFCParam": map[string]any{"pluginList": rows}})
		if err != nil {
			t.Fatal(err)
		}
		var mixed vo.FCParam
		if err := json.Unmarshal(payload, &mixed); err != nil {
			t.Fatal(err)
		}
		all, _, err := llm.BoundTools(ctx, &mixed)
		if err != nil || len(all) != 75 {
			t.Fatal("expected 21 CLI and 54 EPRJ3 bindings", len(all), err)
		}
		_, specs, err := toolset(ctx, all)
		if err != nil || !strings.Contains(specs, "cli_detect") || !strings.Contains(specs, "pcb_drc") {
			t.Fatal("missing tools in mixed workflow", err)
		}
		// A2A still excludes the interactive CLI, retaining the three read-only aliases.
		external := llm.ExternalTools(all)
		_, specs, err = toolset(ctx, external)
		if err != nil || len(external) != 57 || strings.Contains(specs, "cli_detect") || !strings.Contains(specs, "project_init") {
			t.Fatal("unexpected external agent bindings", len(external), err)
		}
	})
	var fc vo.FCParam
	if err = json.Unmarshal([]byte(`{"pluginFCParam":{"pluginList":[
        {"plugin_id":"987","api_id":"9870011","api_name":"project_init","is_draft":false,"plugin_from":0,"plugin_version":"v1.0.0"},
        {"plugin_id":"987","api_id":"9870054","api_name":"artifact_read","is_draft":false,"plugin_from":0,"plugin_version":""},
        {"plugin_id":"987","api_id":"9870006","api_name":"recipe_show","is_draft":false,"plugin_from":0,"plugin_version":""},
        {"plugin_id":"987","api_id":"9870034","api_name":"project_validate","is_draft":false,"plugin_from":0,"plugin_version":""}
    ]}}`), &fc); err != nil {
		t.Fatal(err)
	}
	tools, _, err := llm.BoundTools(ctx, &fc)
	if err != nil || len(tools) != 4 {
		t.Fatal(len(tools), err)
	}
	fc.PluginFCParam.PluginList[0].PluginVersion = "0"
	latest, _, err := llm.BoundTools(ctx, &fc)
	if err != nil || len(latest) != len(tools) {
		t.Fatal(len(latest), err)
	}
	node, specs, err := toolset(ctx, latest)
	if err != nil || !strings.Contains(specs, "project_validate") || !strings.Contains(specs, "board_w") || strings.Contains(specs, "pcb_pour") {
		t.Fatal(specs, err)
	}
	cfg := workflow.ExecuteConfig{Operator: 10}
	h := execute.NewRootWorkflowHandler(&entity.WorkflowBasic{ID: 42, SpaceID: 20}, 101, false, nil, nil, cfg, 2)
	ctx, err = execute.PrepareRootExeCtx(ctx, h.(*execute.WorkflowHandler))
	if err != nil {
		t.Fatal(err)
	}
	call := func(t *testing.T, name, args string) (map[string]any, error) {
		msg := &eino.Message{Role: eino.Assistant, ToolCalls: []eino.ToolCall{{ID: "test", Type: "function", Function: eino.FunctionCall{Name: name, Arguments: args}}}}
		responses, e := node.Invoke(ctx, msg, compose.WithToolOption(execute.WithExecuteConfig(cfg)))
		if e != nil {
			return nil, e
		}
		if len(responses) != 1 {
			t.Fatal(responses)
		}
		var out map[string]any
		if e = json.Unmarshal([]byte(responses[0].Content), &out); e != nil {
			t.Fatal(responses[0].Content, e)
		}
		return out, nil
	}
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	write("key", strings.Repeat("k", 32))
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", filepath.Join(dir, "key"))
	if output, e := call(t, "project_init", "{}"); e == nil || !strings.Contains(e.Error(), "easyeda-eprj3") {
		t.Fatal("should reach scoped plugin before authorization", output, e)
	}
	t.Run("WindowsWorker", func(t *testing.T) {
		worker := os.Getenv("EPRJ3_WORKER")
		if worker == "" {
			t.Skip("Set EPRJ3_WORKER and native tool paths for live WSL execution")
		}
		raw, e := os.ReadFile(os.Getenv("EPRJ3_PACKAGE"))
		if e != nil {
			t.Fatal(e)
		}
		cmd := exec.Command("python3", "-B", worker, dir, "--eda-user", "10", "--space", "20",
			"--native-python", os.Getenv("EPRJ3_PYTHON"), "--node", os.Getenv("EPRJ3_NODE"))
		cmd.Stderr = os.Stderr
		if err := cmd.Start(); err != nil {
			t.Fatal(err)
		}
		defer func() { _ = cmd.Process.Kill(); _ = cmd.Wait() }()
		deadline := time.Now().Add(8 * time.Second)
		for {
			if _, e = os.Stat(".desktop.json"); e == nil {
				break
			}
			if time.Now().After(deadline) {
				t.Fatal(e)
			}
			time.Sleep(30 * time.Millisecond)
		}
		_, e = externalagents.ManageSkills(10, 20, "skill_save", externalagents.SkillRequest{
			Skill: externalagents.Skill{Name: "easyeda-eprj3", NativeRun: true, Body: "EPRJ3 test"}, Package: base64.StdEncoding.EncodeToString(raw)})
		if e != nil {
			t.Fatal(e)
		}
		out, e := call(t, "project_init", `{"name":"coze-eprj3","board_w":700}`)
		if e != nil || out["ok"] != true {
			t.Fatal(out, e)
		}
		recipe, e := call(t, "recipe_show", `{"recipe":"led-indicator"}`)
		if e != nil || recipe["ok"] != true || recipe["design"] != recipe["run"] {
			t.Fatal(recipe, e)
		}
		page, e := call(t, "artifact_read", `{"file":"design.json","run":"`+recipe["run"].(string)+`","offset":0}`)
		if e != nil || page["ok"] != true || page["next"] != float64(0) || !strings.Contains(page["result"].(string), "parts") {
			t.Fatal(page, e)
		}
		id, _ := out["project"].(string)
		if len(id) != 32 {
			t.Fatal(out)
		}
		checked, e := call(t, "project_validate", `{"project":"`+id+`"}`)
		if e != nil || checked["ok"] != true || checked["project"] != id {
			t.Fatal(checked, e)
		}
	})
}
