package externalagents

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/coze-dev/coze-studio/backend/infra/storage"
)

//go:embed eda_manifest.json
var edaManifest []byte

type CLITool struct {
	ID                            int64
	Name, Cmd, Level, Description string
	Schema                        json.RawMessage
}

var CLIRegistry = func() []CLITool {
	var rows []CLITool
	if json.Unmarshal(edaManifest, &rows) != nil || len(rows) != 18 {
		panic("invalid CLI manifest")
	}
	return rows
}()

type CLIScope struct {
	User, Space, Task int64
	Mark              func()
}

// The workflow package owns its internal context. Never accept these fields from tool JSON.
var CLIWorkflowScope func(context.Context) CLIScope

func CurrentCLI(ctx context.Context) CLIScope {
	if CLIWorkflowScope != nil {
		return CLIWorkflowScope(ctx)
	}
	return CLIScope{}
}
func (s CLIScope) packet(name string) map[string]any {
	return map[string]any{"user": fmt.Sprint(s.User), "space": fmt.Sprint(s.Space), "task": fmt.Sprint(s.Task), "operation": name}
}
func (s CLIScope) valid() bool {
	return s.User > 0 && s.Space > 0 && s.Task > 0 && os.Getenv("CHIPFLOW_AGENT_DIR") != ""
}
func (s CLIScope) config() (desktopConfig, bool) {
	var cfg desktopConfig
	if !s.valid() {
		return cfg, false
	}
	data, err := os.ReadFile(filepath.Join(os.Getenv("CHIPFLOW_AGENT_DIR"), ".desktop.json"))
	if err != nil || json.Unmarshal(data, &cfg) != nil {
		return cfg, false
	}
	return cfg, cfg.User == fmt.Sprint(s.User) && cfg.Space == fmt.Sprint(s.Space)
}
func (s CLIScope) Allowed() []string {
	cfg, ok := s.config()
	if !ok {
		return nil
	}
	return cfg.CLI
}
func (s CLIScope) Official(ids []string) bool {
	cfg, ok := s.config()
	if !ok || len(cfg.CLI) == 0 {
		return false
	}
	dir := directory(s.User, s.Space)
	for _, id := range ids {
		sk, err := readSkill(dir, id)
		if err != nil || !sk.NativeRun || sk.Name != "easyeda-cli" || sk.BundleID == "" {
			continue
		}
		rule, ok := cfg.Rules[sk.Digest]
		if !ok || rule.Name != "easyeda-cli" || !rule.EDA || !slices.Contains(rule.Scripts, "scripts/detect-easyeda-cli.ps1") {
			continue
		}
		b, err := readBundle(dir, sk)
		if err == nil && fmt.Sprintf("%x", sha256.Sum256(b.data)) == sk.Digest {
			return true
		}
	}
	return false
}

var cliSaveName = regexp.MustCompile(`(?i)^[a-z0-9_-][a-z0-9_.-]{0,96}\.(js|esch2|epcb2|epan2|txt)$`)
var cliRef = regexp.MustCompile("^cf_([0-9a-f]{32})_([0-9a-f]{32})_([0-9]{1,2})$")

func ref(id, run string, index int) string { return fmt.Sprintf("cf_%s_%s_%d", id, run, index) }
func (s CLIScope) input(ctx context.Context, value string) (map[string]any, error) {
	m := cliRef.FindStringSubmatch(value)
	if m == nil {
		return nil, errors.New("请使用本工作流文件的 artifact_id，不能传本机路径")
	}
	dir := directory(s.User, s.Space)
	index, _ := strconv.Atoi(m[3])
	r, err := readReport(dir, m[1], m[2])
	if err != nil || r.ID != m[2] || r.Task != s.Task || index >= len(r.Files) || r.Files[index].Artifact != value {
		return nil, errors.New("产物未授权、已过期或不属于本任务")
	}
	file := r.Files[index]
	data, err := readArtifact(ctx, dir, m[1], m[2], file.Name)
	if err != nil || len(data) > maxZip || file.SHA256 != fmt.Sprintf("%x", sha256.Sum256(data)) {
		return nil, errors.New("产物不可用或版本已变更")
	}
	return map[string]any{"name": file.Name, "data": data, "sha256": file.SHA256}, nil
}

// Stage generated UTF-8 text without running a package or writing to its source tree.
// This extends skill_files only for a trusted local CLI skill in a Studio workflow.
func (s CLIScope) StageCLIFile(ctx context.Context, id, name, content string) (SkillResultFile, error) {
	var f SkillResultFile
	if !s.Official([]string{id}) || !cliSaveName.MatchString(name) || len(content) == 0 || len(content) > 512<<10 || strings.ContainsRune(content, 0) {
		return f, errors.New("请选择获准的 easyeda-cli 技能，并提供不超过 512 KiB 的 JS 或设计源码文件")
	}
	want := "cli_format_validate"
	if strings.EqualFold(filepath.Ext(name), ".js") {
		want = "cli_invoke"
	}
	if !slices.Contains(s.Allowed(), want) {
		return f, errors.New("未授权对应 CLI 工具")
	}
	return s.saveFile(ctx, id, ID(), name, "skill_files", "text/plain; charset=utf-8", []byte(content))
}

func (s CLIScope) saveCopy(ctx context.Context, id, run string, data []byte) (SkillResultFile, error) {
	return s.saveFile(ctx, id, run, "project.zip", "cli_invoke", "application/zip", data)
}
func (s CLIScope) saveFile(ctx context.Context, id, run, name, operation, mime string, data []byte) (SkillResultFile, error) {
	var f SkillResultFile
	if SkillStorage == nil || len(data) > maxZip || len(data) == 0 || !validID.MatchString(run) || !validID.MatchString(id) {
		return f, errors.New("无法保存工程产物")
	}
	dir := directory(s.User, s.Space)
	if _, err := readSkill(dir, id); err != nil {
		return f, err
	}
	dest := logDir(dir, id)
	if previous, err := readReport(dir, id, run); err == nil && previous.Task == s.Task && len(previous.Files) == 1 {
		return previous.Files[0], nil
	}
	key := artifactKey(dir, id, run, name)
	if err := SkillStorage.PutObject(ctx, key, data, storage.WithContentType(mime), storage.WithContentDisposition("attachment")); err != nil {
		return f, err
	}
	f = SkillResultFile{Name: name, Size: len(data), Artifact: ref(id, run, 0), SHA256: fmt.Sprintf("%x", sha256.Sum256(data)),
		Download: fmt.Sprintf("/api/chipflow/skill_download?space=%d&id=%s&run=%s&file=%s", s.Space, id, run, name)}
	raw, _ := json.Marshal(SkillResult{Runtime: "cli", ID: run, Task: s.Task, Started: time.Now().UnixMilli(), Script: operation, Files: []SkillResultFile{f}})
	mu.Lock()
	defer mu.Unlock()
	if _, err := readSkill(dir, id); err != nil {
		_ = SkillStorage.DeleteObject(ctx, key)
		return SkillResultFile{}, err
	}
	if err := sealFile(dest, run+".json.enc", dest+"/"+run, raw); err != nil {
		_ = SkillStorage.DeleteObject(ctx, key)
		return SkillResultFile{}, err
	}
	if history, err := skillHistory(dir, id); err == nil && len(history) > 30 {
		removeReports(ctx, dir, id, history[30:])
	}
	return f, nil
}

type cliAck struct {
	RequestID string          `json:"request_id"`
	Reply     json.RawMessage `json:"reply"`
}

func (s CLIScope) Call(ctx context.Context, name string, body map[string]any) (json.RawMessage, error) {
	if !slices.Contains(s.Allowed(), name) || !strings.HasPrefix(name, "cli_") {
		return nil, errors.New("本工作流用户或空间未获得此 EasyEDA CLI 工具授权")
	}
	packet := s.packet(name)
	if body == nil {
		body = map[string]any{}
	}
	packet["body"] = body
	for _, param := range []string{"path", "code_file", "file"} {
		if val, ok := body[param]; ok {
			artifact, err := s.input(ctx, fmt.Sprint(val))
			if err != nil {
				return nil, err
			}
			packet["artifact"] = artifact
		}
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if s.Mark != nil {
		s.Mark()
	}
	raw, err := Dispatch(ctx, packet)
	if err != nil {
		return nil, err
	}
	var ack cliAck
	if json.Unmarshal(raw, &ack) != nil || !validID.MatchString(ack.RequestID) {
		return nil, errors.New("无效的 CLI 任务编号")
	}
	poll := s.packet("cli_poll")
	poll["request_id"] = ack.RequestID
	// Stay inside the workflow's deadline. A dropped poll never resubmits the command.
	wait, cancel := context.WithTimeout(ctx, 22*time.Minute)
	defer cancel()
	delay := 100 * time.Millisecond
	pollFailures := 0
	for {
		select {
		case <-wait.Done():
			return nil, fmt.Errorf("请求 %s 等待中断，执行状态待核实，禁止自动重放", ack.RequestID)
		case <-time.After(delay):
		}
		if delay < 800*time.Millisecond {
			delay *= 2
		}
		raw, err = Dispatch(wait, poll)
		if err != nil {
			pollFailures++
			// Reconnect to the same journal entry only. Never requeue the command.
			if wait.Err() == nil && pollFailures < 4 {
				continue
			}
			return nil, fmt.Errorf("请求 %s 轮询失败，请核实状态，勿重放: %w", ack.RequestID, err)
		}
		pollFailures = 0
		var status cliAck
		if json.Unmarshal(raw, &status) != nil || status.RequestID != ack.RequestID {
			return nil, errors.New("CLI 回执不匹配")
		}
		if len(status.Reply) == 0 || string(status.Reply) == "null" {
			continue
		}
		var result map[string]json.RawMessage
		if json.Unmarshal(status.Reply, &result) != nil || result == nil {
			return nil, errors.New("CLI 未返回有效结果")
		}
		if data, ok := result["_project"]; ok {
			var blob []byte
			var project string
			if json.Unmarshal(data, &blob) != nil || json.Unmarshal(result["_source"], &project) != nil || !cliRef.MatchString(project) {
				return nil, errors.New("缺少有效工程副本或来源")
			}
			var digest string
			if json.Unmarshal(result["revision"], &digest) != nil || fmt.Sprintf("%x", sha256.Sum256(blob)) != digest {
				return nil, errors.New("工程版本摘要不匹配，已保留本机副本，禁止重放")
			}
			f, e := s.saveCopy(ctx, cliRef.FindStringSubmatch(project)[1], ack.RequestID, blob)
			if e != nil {
				return nil, fmt.Errorf("工程已留在本机，禁止重放: %w", e)
			}
			confirmation := s.packet("cli_ack")
			confirmation["request_id"], confirmation["session"] = ack.RequestID, body["session"]
			confirmation["artifact_id"], confirmation["download"], confirmation["sha256"] = f.Artifact, f.Download, f.SHA256
			if _, e = Dispatch(ctx, confirmation); e != nil {
				return nil, fmt.Errorf("产物已保存，需核实会话释放: %w", e)
			}
			delete(result, "_project")
			delete(result, "_source")
			result["artifacts"], _ = json.Marshal([]string{f.Artifact})
			result["download"], _ = json.Marshal(f.Download)
			return json.Marshal(result)
		}
		return status.Reply, nil
	}
}

func (s CLIScope) Finish() error {
	if !s.valid() {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_, err := Dispatch(ctx, s.packet("cli_finish"))
	return err
}
