//go:build cliacceptance

// Opt-in acceptance harness. Only the Studio LLM endpoint is real. Workers,
// agent store, files and workflow identities are disposable, including for P4.
package llm

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/cloudwego/eino/callbacks"
	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config"
	plugin "github.com/coze-dev/coze-studio/backend/crossdomain/plugin"
	wf "github.com/coze-dev/coze-studio/backend/crossdomain/workflow/model"
	ea "github.com/coze-dev/coze-studio/backend/domain/externalagents"
	catalog "github.com/coze-dev/coze-studio/backend/domain/plugin/conf"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/execute"
	wfSchema "github.com/coze-dev/coze-studio/backend/domain/workflow/internal/schema"
	"github.com/coze-dev/coze-studio/backend/infra/orm/impl/mysql"
	"github.com/coze-dev/coze-studio/backend/infra/storage"
	"github.com/coze-dev/coze-studio/backend/pkg/ctxcache"
)

type cliMemory struct {
	storage.Storage
	sync.Mutex
	files map[string][]byte
}

func (s *cliMemory) PutObject(_ context.Context, k string, b []byte, _ ...storage.PutOptFn) error {
	s.Lock()
	defer s.Unlock()
	s.files[k] = b
	return nil
}
func (s *cliMemory) GetObject(_ context.Context, k string) ([]byte, error) {
	s.Lock()
	defer s.Unlock()
	return s.files[k], nil
}
func (s *cliMemory) DeleteObject(_ context.Context, k string) error {
	s.Lock()
	defer s.Unlock()
	delete(s.files, k)
	return nil
}
func (*cliMemory) GetObjectUrl(_ context.Context, k string, _ ...storage.GetOptFn) (string, error) {
	return "https://example.invalid/icon", nil
}

type cliMock struct {
	sync.Mutex
	received map[string][]string
	result   map[string]map[string]any
}

func (w *cliMock) respond(c net.Conn) {
	defer c.Close()
	var p struct {
		Operation, User, Space, Task string
		Body                         map[string]any
		ID                           string `json:"request_id"`
	}
	if json.NewDecoder(c).Decode(&p) != nil || p.User != "10" || p.Space != "20" {
		return
	}
	w.Lock()
	defer w.Unlock()
	out := map[string]any{}
	switch p.Operation {
	case "native":
		files := []map[string]any{}
		for _, k := range []string{"sheet.esch2", "project.zip", "run.js"} {
			files = append(files, map[string]any{"name": k, "data": []byte("synthetic CLI test data")})
		}
		out = map[string]any{"exit_code": 0, "files": files}
	case "cli_poll":
		out = map[string]any{"request_id": p.ID, "reply": w.result[p.ID]}
	default:
		if p.Task == "" {
			return
		}
		id := ea.ID()
		w.received[p.Task] = append(w.received[p.Task], p.Operation)
		result := map[string]any{"ok": true, "execution_state": "completed", "request_id": id, "operation": p.Operation, "value": map[string]any{"ok": true, "mock": true, "message": "请求成功，本次任务已完成"}}
		switch p.Operation {
		case "cli_detect":
			result["value"] = map[string]any{"ok": true, "command": "lceda-pro", "distribution": "JLCEDA", "version": "4.1.126.e878aa07", "cliCapable": true, "configured": true, "selectedMatchesConfig": true, "probed": true, "ambiguous": false}
			if p.Body["doctor"] == true {
				result["value"].(map[string]any)["doctor"] = map[string]any{"ok": true, "connected": true, "versionMatch": true, "bridgeVersion": "4.1.126.e878aa07"}
			}
		case "cli_doctor":
			result["value"] = map[string]any{"connected": true, "versionMatch": true, "bridgeVersion": "4.1.126.e878aa07"}
		case "cli_help":
			command, _ := p.Body["command"].(string)
			result["value"] = "Usage: lceda-pro " + command + " [options] (simulated). Commands: doctor, open, session list/close/abort, invoke, functions, mode query/switch, doc api/external/format, format validate, activate, stop. Options: --help --search"
			if command == "" {
				var help strings.Builder
				help.WriteString("JLCEDA Pro 4.1.126.e878aa07 (mock)\nUsage: lceda-pro <command> [options]\nGlobal flags: --help, --search <query>\nCommands:\n")
				for _, row := range ea.CLIRegistry[3:] {
					fmt.Fprintf(&help, "%s  %s\n", row.Cmd, strings.SplitN(row.Description, "。", 2)[1])
				}
				result["value"] = help.String()
			}
			if command == "invoke" {
				result["value"] = "invoke --session <id> [--fn name] [--code body] [--code-file file] [--args json] [--ext-uuid id] [--timeout ms] (simulated)"
			}
		case "cli_doc_api":
			if q, ok := p.Body["search"]; ok {
				result["value"] = map[string]any{"query": q, "total": 2, "matches": []map[string]any{
					{"name": "SCH_SourcePrimitiveWire", "comment": "原理图与符号源数据导线类", "visibility": "public"},
					{"name": "ISCH_SourcePrimitiveWireAddOptions", "comment": "导线创建选项", "visibility": "public"},
				}}
			} else if p.Body["class_name"] == "ISCH_SourcePrimitiveWireAddOptions" {
				result["value"] = map[string]any{"title": "导线创建选项", "properties": []string{"points", "net"}}
			} else if p.Body["method_name"] != nil {
				result["value"] = map[string]any{"title": "添加导线", "visibility": "public", "params": []string{"options: ISCH_SourcePrimitiveWireAddOptions"}, "returns": map[string]string{"type": "Promise<ISCH_SourcePrimitiveWireAddResult>"}}
			} else {
				result["value"] = map[string]any{"title": "源数据导线类", "visibility": "public", "callPath": "eda.sch_SourcePrimitiveWire", "methods": []map[string]any{{"name": "add", "title": "添加导线"}, {"name": "removePinWires", "title": "移除引脚导线"}}}
			}
		case "cli_functions":
			result["value"] = []string{"eda"}
		case "cli_format_validate":
			result["value"] = map[string]any{"ok": true, "summary": "0 errors", "problems": []any{}}
		case "cli_open":
			result["sessionId"] = "S2"
			result["value"] = map[string]any{"sessionId": "S2"}
		case "cli_mode_query":
			result["value"] = map[string]any{"mode": "HALF_OFFLINE"}
		case "cli_session_list":
			result["value"] = []map[string]any{{"sessionId": "S1", "origin": "cli", "headless": true}}
		}
		w.result[id] = result
		out = map[string]any{"request_id": id, "state": "queued"}
	}
	_ = json.NewEncoder(c).Encode(out)
}

func cliFixture(t *testing.T, base string) (*cliMock, string) {
	t.Helper()
	dir := t.TempDir()
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	key := make([]byte, 32)
	if _, e := rand.Read(key); e != nil {
		t.Fatal(e)
	}
	keyfile := filepath.Join(dir, "key")
	if e := os.WriteFile(keyfile, key, 0600); e != nil {
		t.Fatal(e)
	}
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", keyfile)
	data, err := os.ReadFile(filepath.Join(base, "easyeda-cli-skill.zip"))
	if err != nil {
		t.Fatal(err)
	}
	digest := fmt.Sprintf("%x", sha256.Sum256(data))
	rules := map[string]struct {
		Name    string
		SHA     string `json:"repacked_sha256"`
		EDA     bool
		Scripts []string
	}{}
	raw, err := os.ReadFile(filepath.Join(base, "easyeda-policy.json"))
	if err != nil || json.Unmarshal(raw, &rules) != nil {
		t.Fatal("invalid test policy")
	}
	approved := false
	for sha, rule := range rules {
		if rule.Name == "easyeda-cli" && rule.EDA && (sha == digest || rule.SHA == digest) {
			approved = true
		}
	}
	if !approved {
		t.Fatal("unrecognized official ZIP")
	}
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		t.Fatal(err)
	}
	var body string
	for _, file := range zr.File {
		if filepath.Base(file.Name) == "SKILL.md" {
			r, e := file.Open()
			if e != nil {
				t.Fatal(e)
			}
			raw, e := io.ReadAll(io.LimitReader(r, 65537))
			r.Close()
			if e != nil {
				t.Fatal(e)
			}
			body = string(raw)
			break
		}
	}
	names := []string{}
	for _, op := range ea.CLIRegistry {
		names = append(names, op.Name)
	}
	b, _ := json.Marshal(map[string]any{"user": "10", "space": "20", "cli": names, "rules": map[string]any{digest: map[string]any{
		"name": "easyeda-cli", "eda": true, "scripts": []string{"scripts/detect-easyeda-cli.ps1"}}}})
	if err = os.WriteFile(filepath.Join(dir, ".desktop.json"), b, 0600); err != nil {
		t.Fatal(err)
	}
	saved, err := ea.ManageSkills(10, 20, "skill_save", ea.SkillRequest{Skill: ea.Skill{Name: "easyeda-cli", Body: body, Description: strings.SplitN(body, "---", 3)[1], NativeRun: true}, Package: base64.StdEncoding.EncodeToString(data)})
	if err != nil {
		t.Fatal(err)
	}
	id := saved.(ea.Skill).ID
	listener, err := net.Listen("unix", filepath.Join(dir, ".skills.sock"))
	if err != nil {
		t.Fatal(err)
	}
	mock := &cliMock{received: map[string][]string{}, result: map[string]map[string]any{}}
	go func() {
		for {
			c, e := listener.Accept()
			if e != nil {
				return
			}
			mock.respond(c)
		}
	}()
	t.Cleanup(func() { listener.Close() })
	return mock, id
}

type cliObservation struct {
	Case      int              `json:"case"`
	Expected  string           `json:"expected"`
	First     string           `json:"first"`
	Arguments map[string]any   `json:"arguments"`
	Detected  bool             `json:"detect_first"`
	Calls     []string         `json:"tool_calls"`
	Delivered []string         `json:"worker_calls"`
	Inputs    []map[string]any `json:"tool_inputs"`
	Retries   int              `json:"retries"`
	Result    string           `json:"result"`
	Passed    bool             `json:"passed"`
}

func TestCLILive(t *testing.T) {
	base := os.Getenv("CHIPFLOW_CLI_LIVE")
	if base == "" {
		t.Skip("requires isolated fixtures and configured Coze Studio model")
	}
	modelID, err := strconv.ParseInt(os.Getenv("CHIPFLOW_CLI_MODEL"), 10, 64)
	if err != nil || modelID <= 0 {
		t.Fatal("provide CHIPFLOW_CLI_MODEL")
	}
	ctx := context.Background()
	mock, id := cliFixture(t, base)
	store := &cliMemory{files: map[string][]byte{}}
	old := ea.SkillStorage
	ea.SkillStorage = store
	defer func() { ea.SkillStorage = old }()
	db, err := mysql.New()
	if err != nil {
		t.Fatal("Studio database unavailable")
	}
	tx := db.Begin(&sql.TxOptions{ReadOnly: true})
	if tx.Error != nil {
		t.Fatal("cannot begin read-only transaction")
	}
	defer tx.Rollback()
	if err = config.Init(ctx, tx, store); err != nil {
		t.Fatalf("Studio model initialization failed: %T", err)
	}
	// Load the unmodified packaged Skill through the same API as skill_read.
	// Only the opening and detector rules are preloaded. Other sections can be paged.
	part, e := ea.ManageSkills(10, 20, "skill_read", ea.SkillRequest{Skill: ea.Skill{ID: id}, Path: "SKILL.md"})
	if e != nil {
		t.Fatal(e)
	}
	body := part.(map[string]any)["content"].(string)
	end := strings.Index(body, "### Result fields")
	if end < 0 || !strings.Contains(body[:end], "## Detect the installation") {
		t.Fatal("unexpected CLI Skill")
	}
	guide := body[:end]
	temp := 0.0
	cfg := Config{
		SkillIDs:     []string{id},
		SystemPrompt: "你是 EDA 操作助手，请用已加载的技能和工具实际执行用户的请求，报告简短结果。只执行本次明确要求的业务操作一次，除安装探测外不额外执行其他操作。用户所述会话 S1 已由本次任务创建，命令和参数已按当前版本帮助核对。全部操作在模拟执行器上完成，管理操作已经用户明确授权。以下是本次加载的原版 SKILL.md 开头，按本节点的工具映射执行。\n" + guide,
		UserPrompt:   "{{input}}", OutputFormat: FormatText,
		LLMParams: &vo.LLMParams{ModelType: modelID, Temperature: &temp, MaxTokens: 750, FlashOptions: `{"thinking":false,"temperature":0}`},
	}
	pluginOld := plugin.DefaultSVC()
	plugin.SetDefaultSVC(cliCatalog{})
	t.Cleanup(func() { plugin.SetDefaultSVC(pluginOld) })
	if err = catalog.InitConfig(ctx); err != nil {
		t.Fatal(err)
	}
	// Explicit Coze plugin selection, independent of the SkillIDs above.
	var selection []string
	for _, op := range ea.CLIRegistry {
		selection = append(selection, fmt.Sprintf(`{"plugin_id":"986","api_id":"%d","plugin_version":"v1.0.0"}`, op.ID))
	}
	cfg.FCParam = &vo.FCParam{}
	if err := json.Unmarshal([]byte(`{"pluginFCParam":{"pluginList":[`+strings.Join(selection, ",")+`]}}`), cfg.FCParam); err != nil {
		t.Fatal(err)
	}
	node, err := cfg.Build(ctx, &wfSchema.NodeSchema{Key: "test", InputTypes: map[string]*vo.TypeInfo{"input": {Type: vo.DataTypeString}}, OutputTypes: map[string]*vo.TypeInfo{"answer": {Type: vo.DataTypeString}}})
	if err != nil {
		t.Fatalf("model node build failed: %T", err)
	}
	raw, err := os.ReadFile(filepath.Join(base, "cli_cases.json"))
	var cases [][3]json.RawMessage
	if err != nil || json.Unmarshal(raw, &cases) != nil || len(cases) != 54 {
		t.Fatal("invalid cases")
	}
	wanted := map[int]bool{}
	for _, v := range strings.Split(os.Getenv("CHIPFLOW_CLI_CASES"), ",") {
		if v != "" {
			i, e := strconv.Atoi(v)
			if e != nil || i < 1 || i > len(cases) {
				t.Fatal("invalid case filter")
			}
			wanted[i] = true
		}
	}
	receipts := make(chan cliObservation, len(cases))
	var group sync.WaitGroup
	limit := make(chan struct{}, 3)
	for index, row := range cases {
		n := index + 1
		if len(wanted) > 0 && !wanted[n] {
			continue
		}
		group.Add(1)
		limit <- struct{}{}
		go func() {
			defer group.Done()
			defer func() { <-limit }()
			task := int64(7000 + n)
			h := execute.NewRootWorkflowHandler(&entity.WorkflowBasic{ID: 1, SpaceID: 20}, task, false, make(chan *execute.Event, 10), nil, wf.ExecuteConfig{Operator: 10}, 1)
			ctx, err := execute.PrepareRootExeCtx(ctxcache.Init(ctx), h.(*execute.WorkflowHandler))
			if err != nil {
				t.Error("test workflow context failed")
				return
			}
			execute.GetExeCtx(ctx).NodeCtx = &execute.NodeCtx{NodeKey: "test"}
			ctxcache.Store(ctx, fmt.Sprintf(sourceKey, "test"), map[string]*wfSchema.SourceInfo{})
			ctx, cancel := context.WithTimeout(ctx, 90*time.Second)
			defer cancel()
			if !ea.CurrentCLI(ctx).Official([]string{id}) {
				t.Error("official package binding failed")
				return
			}
			var record cliObservation
			record.Case = n
			var prompt string
			var required map[string]any
			repl := strings.NewReplacer()
			mask := strings.NewReplacer()
			if strings.Contains(string(row[1]), "{project}") || strings.Contains(string(row[1]), "{sheet}") || strings.Contains(string(row[1]), "{script}") {
				v, e := ea.SkillAction(ctx, 10, 20, "skill_run", ea.SkillRequest{Skill: ea.Skill{ID: id}, Run: ea.SkillCommand{Script: "lceda-pro", Args: []string{"--help"}}})
				if e != nil {
					t.Error("mock file failure", e)
					return
				}
				files := v.(*ea.SkillResult).Files
				if len(files) != 3 {
					t.Error("mock files missing")
					return
				}
				repl = strings.NewReplacer("{sheet}", files[0].Artifact, "{project}", files[1].Artifact, "{script}", files[2].Artifact)
				mask = strings.NewReplacer(files[0].Artifact, "{sheet}", files[1].Artifact, "{project}", files[2].Artifact, "{script}")
			}
			if json.Unmarshal(row[0], &record.Expected) != nil || json.Unmarshal(row[1], &prompt) != nil || json.Unmarshal(row[2], &required) != nil {
				t.Error("invalid case")
				return
			}
			var calls []schema.ToolCall
			var mu sync.Mutex
			handler := callbacks.NewHandlerBuilder().OnEndFn(func(c context.Context, i *callbacks.RunInfo, o callbacks.CallbackOutput) context.Context {
				if i.Component == "ChatModel" {
					if msg := model.ConvCallbackOutput(o); msg != nil && msg.Message != nil {
						mu.Lock()
						calls = append(calls, msg.Message.ToolCalls...)
						mu.Unlock()
					}
				}
				return c
			}).Build()
			answer, err := node.(*LLM).r.Invoke(ctx, map[string]any{"input": repl.Replace(prompt)}, compose.WithCallbacks(handler), compose.WithToolsNodeOption(compose.WithToolOption(execute.WithExecuteConfig(wf.ExecuteConfig{Operator: 10}))))
			if err != nil {
				record.Result = fmt.Sprintf("node_error %T", err)
				// Expose only allowlisted categories, never credentials or provider bodies.
				for _, s := range []string{"401", "402", "403", "404", "429", "400", "deadline", "timeout", "source", "missing", "unsupported", "invalid", "nil pointer", "context canceled", "tool not found", "connection refused", "resolve", "no such host", "EOF", "500", "502", "max step"} {
					if strings.Contains(err.Error(), s) {
						record.Result += " " + s
					}
				}
			} else if text, _ := answer["answer"].(string); text != "" {
				record.Result = "completed"
			} else {
				record.Result = "empty"
			}
			mu.Lock()
			// The transport and ModelForLLM can both publish the same callback.
			// Deduplicate by provider-issued tool_call_id, never by operation.
			seenArgs := map[string]bool{}
			seen := map[string]bool{}
			for _, c := range calls {
				if c.ID != "" && seen[c.ID] {
					continue
				}
				seen[c.ID] = true
				name := c.Function.Name
				record.Calls = append(record.Calls, name)
				var body map[string]any
				_ = json.Unmarshal([]byte(mask.Replace(c.Function.Arguments)), &body)
				record.Inputs = append(record.Inputs, body)
				canonical, _ := json.Marshal(body)
				key := name + string(canonical)
				if seenArgs[key] {
					record.Retries++
				}
				seenArgs[key] = true
				if record.First == "" && name == "cli_detect" {
					record.Detected = true
				}
				if name == "skill_read" || name == "skill_files" || name == "cli_detect" && record.Expected != "cli_detect" {
					continue
				}
				if record.First != "" {
					continue
				}
				record.First = name
				record.Arguments = body
			}
			mu.Unlock()
			mock.Lock()
			record.Delivered = mock.received[fmt.Sprint(task)]
			mock.Unlock()
			delivered := false
			for _, op := range record.Delivered {
				if op == record.Expected {
					delivered = true
				}
			}
			record.Passed = delivered && record.Result == "completed" && record.Expected == record.First && record.Arguments != nil
			for k, v := range required {
				if !reflect.DeepEqual(record.Arguments[k], v) {
					record.Passed = false
				}
			}
			if len(required) == 0 && len(record.Arguments) > 0 && record.Expected != "cli_activate" {
				record.Passed = false
			}
			receipts <- record
			t.Logf("case=%02d first=%s pass=%t %s", n, record.First, record.Passed, record.Result)
		}()
	}
	group.Wait()
	close(receipts)
	rows := []cliObservation{}
	pass, detected := 0, 0
	critical := true
	for row := range receipts {
		rows = append(rows, row)
		if row.Passed {
			pass++
		} else {
			switch row.Expected {
			case "cli_detect", "cli_doctor", "cli_search", "cli_doc_api", "cli_doc_format", "cli_invoke":
				critical = false
			}
		}
		if row.Detected {
			detected++
		}
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i].Case < rows[j].Case })
	data, _ := json.MarshalIndent(map[string]any{"model_id": modelID, "temperature": 0, "execution": "mock", "pass": pass, "detect_first": detected, "cases": rows}, "", "  ")
	if err := os.WriteFile(filepath.Join(base, "results.json"), data, 0600); err != nil {
		t.Fatal(err)
	}
	t.Logf("PASS %d/%d; DETECT %d", pass, len(rows), detected)
	if len(wanted) == 0 && (len(rows) != 54 || pass < 52 || !critical) || len(wanted) > 0 && pass != len(wanted) {
		t.Error("routing acceptance not met")
	}
}
