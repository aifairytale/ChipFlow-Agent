package externalagents

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/coze-dev/coze-studio/backend/infra/storage"
)

// Set once during workflow application initialization.
var SkillStorage storage.Storage

type SkillInput struct {
	Name   string `json:"name"`
	Text   string `json:"text,omitempty"`
	Run    string `json:"run,omitempty"`
	File   string `json:"file,omitempty"`
	Base64 string `json:"base64,omitempty"`
	Unpack bool   `json:"unpack,omitempty"`
}
type SkillCommand struct {
	Script  string       `json:"script"`
	Args    []string     `json:"args"`
	Stdin   string       `json:"stdin"`
	Inputs  []SkillInput `json:"inputs"`
	Outputs []string     `json:"outputs"`
}
type skillBlob struct {
	Name   string `json:"name"`
	Data   []byte `json:"data"`
	Unpack bool   `json:"unpack,omitempty"`
}
type SkillResultFile struct {
	Artifact string `json:"artifact_id,omitempty"`
	SHA256   string `json:"sha256,omitempty"`
	Name     string `json:"name"`
	Size     int    `json:"size"`
	Download string `json:"download"`
}
type SkillResult struct {
	Task    int64             `json:"task_id,omitempty,string"`
	Status  string            `json:"status,omitempty"`
	Runtime string            `json:"runtime,omitempty"`
	ID      string            `json:"id"`
	Script  string            `json:"script"`
	Started int64             `json:"started"`
	Elapsed int64             `json:"elapsed_ms"`
	Exit    int               `json:"exit_code"`
	Out     string            `json:"stdout"`
	Err     string            `json:"stderr"`
	Files   []SkillResultFile `json:"files"`
}

func Dispatch(ctx context.Context, req any) (json.RawMessage, error) {
	if os.Getenv("CHIPFLOW_AGENT_DIR") == "" {
		return nil, errors.New("未配置运行目录")
	}
	timeout := 75 * time.Second
	if p, ok := req.(map[string]any); ok && (p["operation"] == "native" || p["operation"] == "eprj3") {
		timeout = 11 * time.Minute
	}
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	conn, e := (&net.Dialer{Timeout: 3 * time.Second}).DialContext(ctx, "unix", filepath.Join(os.Getenv("CHIPFLOW_AGENT_DIR"), ".skills.sock"))
	if e != nil {
		return nil, errors.New("本机 Skills 执行器未运行，请启动 start-skills.ps1")
	}
	defer conn.Close()
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	defer stop()
	if deadline, ok := ctx.Deadline(); ok {
		_ = conn.SetDeadline(deadline)
	}
	if e = json.NewEncoder(conn).Encode(req); e != nil {
		return nil, e
	}
	var raw json.RawMessage
	if e = json.NewDecoder(io.LimitReader(conn, 12<<20)).Decode(&raw); e != nil {
		return nil, errors.New("执行器繁忙、超时或输出超限")
	}
	var r struct {
		Error string `json:"error"`
	}
	if e = json.Unmarshal(raw, &r); e != nil {
		return nil, e
	}
	if r.Error != "" {
		return nil, errors.New(r.Error)
	}
	return raw, nil
}
func logDir(dir, id string) string { return filepath.Join(dir, id+".runs") }
func artifactKey(dir, id, run, name string) string {
	return path.Join("skill-artifacts", filepath.Base(dir), id, run, name)
}
func readReport(dir, id, run string) (SkillResult, error) {
	var r SkillResult
	if !validID.MatchString(id) || !validID.MatchString(run) {
		return r, errors.New("无效的运行 ID")
	}
	dest := logDir(dir, id)
	raw, e := unsealFile(dest, run+".json.enc", dest+"/"+run)
	if e != nil {
		return r, errors.New("运行记录不存在或无权访问")
	}
	e = json.Unmarshal(raw, &r)
	return r, e
}
func skillHistory(dir, id string) ([]SkillResult, error) {
	dest := logDir(dir, id)
	entries, e := os.ReadDir(dest)
	if e != nil && !os.IsNotExist(e) {
		return nil, e
	}
	rows := []SkillResult{}
	for _, f := range entries {
		if !strings.HasSuffix(f.Name(), ".json.enc") {
			continue
		}
		r, e := readReport(dir, id, strings.TrimSuffix(f.Name(), ".json.enc"))
		if e != nil {
			return nil, e
		}
		rows = append(rows, r)
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i].Started > rows[j].Started })
	return rows, nil
}
func removeReports(ctx context.Context, dir, id string, rows []SkillResult) {
	for _, r := range rows {
		if SkillStorage != nil {
			for _, f := range r.Files {
				_ = SkillStorage.DeleteObject(ctx, artifactKey(dir, id, r.ID, f.Name))
			}
		}
		_ = os.Remove(filepath.Join(logDir(dir, id), r.ID+".json.enc"))
	}
}
func removeSkillHistory(ctx context.Context, dir, id string) {
	rows, _ := skillHistory(dir, id)
	removeReports(ctx, dir, id, rows)
	_ = os.Remove(logDir(dir, id))
}
func readArtifact(ctx context.Context, dir, id, run, name string) ([]byte, error) {
	if SkillStorage == nil || !safeName(name) || path.Base(name) != name {
		return nil, errors.New("文件不可用")
	}
	r, e := readReport(dir, id, run)
	if e != nil {
		return nil, e
	}
	for _, file := range r.Files {
		if file.Name == name {
			return SkillStorage.GetObject(ctx, artifactKey(dir, id, run, name))
		}
	}
	return nil, errors.New("未找到指定输出文件")
}

func DownloadSkill(ctx context.Context, uid, space int64, id, run, name string) ([]byte, string, error) {
	if uid <= 0 || space <= 0 || os.Getenv("CHIPFLOW_AGENT_DIR") == "" {
		return nil, "", errors.New("需要登录")
	}
	dir := directory(uid, space)
	s, e := readSkill(dir, id)
	if e != nil {
		return nil, "", e
	}
	if run == "" {
		if s.BundleID == "" {
			return []byte(s.Body), "SKILL.md", nil
		}
		b, e := readBundle(dir, s)
		if e != nil {
			return nil, "", e
		}
		return b.data, "skill-" + s.ID + ".zip", nil
	}
	data, e := readArtifact(ctx, dir, id, run, name)
	return data, name, e
}

func runSkill(ctx context.Context, uid, space int64, dir string, s Skill, c SkillCommand) (*SkillResult, error) {
	if !s.AllowRun && !s.NativeRun {
		return nil, errors.New("此技能未授权脚本执行，请在资源库确认技能运行权限")
	}
	if len(c.Args) > 64 || len(c.Inputs) > 16 || len(c.Outputs) > 16 || len(c.Stdin) > 512<<10 {
		return nil, errors.New("运行参数超出限制")
	}
	size := 0
	for _, a := range c.Args {
		size += len(a)
		if strings.IndexByte(a, 0) >= 0 || len(a) > 100000 {
			return nil, errors.New("命令参数无效")
		}
	}
	if size > 512<<10 {
		return nil, errors.New("命令参数过长")
	}
	for _, p := range c.Outputs {
		if !safeName(p) {
			return nil, errors.New("无效的输出路径")
		}
	}
	b, e := readBundle(dir, s)
	if e != nil {
		return nil, e
	}
	op := "sandbox"
	if s.NativeRun {
		if !s.accepts(c.Script) || (c.Script != "lceda-pro" && b.files[c.Script] == nil) {
			return nil, errors.New("本机未授权此技能包或脚本入口")
		}
		op = "native"
	} else if !runnable(c.Script) || b.files[c.Script] == nil {
		return nil, errors.New("只能运行已绑定包内存在的 .js、.cjs、.mjs 或 .py 文件")
	}
	var inputs []skillBlob
	size = 0
	for _, f := range c.Inputs {
		if !safeName(f.Name) {
			return nil, errors.New("无效的输入路径")
		}
		data := []byte(f.Text)
		switch {
		case f.Run != "" || f.File != "":
			if f.Run == "" || f.File == "" || f.Text != "" || f.Base64 != "" {
				return nil, errors.New("引用历史文件时，请同时指定 run、file，不要附带文本或其他文件")
			}
			data, e = readArtifact(ctx, dir, s.ID, f.Run, f.File)
			if e != nil {
				return nil, e
			}
		case f.Base64 != "":
			data, e = base64.StdEncoding.DecodeString(f.Base64)
			if e != nil || f.Text != "" {
				return nil, errors.New("输入文件编码无效")
			}
		}
		if f.Unpack && (len(data) < 4 || string(data[:2]) != "PK") {
			return nil, errors.New("只能解压 ZIP 文件")
		}
		size += len(data)
		if size > maxZip {
			return nil, errors.New("输入文件合计不超过 8 MB")
		}
		inputs = append(inputs, skillBlob{Name: f.Name, Data: data, Unpack: f.Unpack})
	}
	return dispatchSkill(ctx, space, dir, s, c.Script, map[string]any{"operation": op, "user": fmt.Sprint(uid), "space": fmt.Sprint(space), "script": c.Script, "archive": b.data,
		"root": b.root, "args": c.Args, "stdin": c.Stdin, "inputs": inputs, "outputs": c.Outputs})
}

func dispatchSkill(ctx context.Context, space int64, dir string, s Skill, script string, req map[string]any) (*SkillResult, error) {
	start := time.Now()
	op := req["operation"].(string)
	result := &SkillResult{ID: ID(), Runtime: op, Script: script, Started: start.UnixMilli(), Exit: -1, Files: []SkillResultFile{}}
	// Keep artifact references scoped to the initiating workflow, including plugin snapshots.
	scope := CurrentCLI(ctx)
	if scope.valid() && req["user"] == fmt.Sprint(scope.User) && scope.Space == space {
		result.Task = scope.Task
	}
	raw, e := Dispatch(ctx, req)
	result.Elapsed = time.Since(start).Milliseconds()
	var resp struct {
		Status string
		Code   *int        `json:"exit_code"`
		Out    string      `json:"stdout"`
		Err    string      `json:"stderr"`
		Files  []skillBlob `json:"files"`
	}
	if e != nil {
		if op == "eprj3" {
			return nil, e
		}
		result.Err = e.Error()
	} else if json.Unmarshal(raw, &resp) != nil || resp.Code == nil || len(resp.Files) > 16 || len(resp.Out)+len(resp.Err) > 80000 {
		return nil, errors.New("执行器结果无效")
	} else {
		result.Status = resp.Status
		result.Exit, result.Out, result.Err = *resp.Code, resp.Out, resp.Err
	}
	used := map[string]bool{}
	size := 0
	for _, file := range resp.Files {
		size += len(file.Data)
		if size > maxZip || used[file.Name] || !safeName(file.Name) || path.Base(file.Name) != file.Name || len(file.Name) > 200 {
			return nil, errors.New("输出文件超限或文件名冲突")
		}
		used[file.Name] = true
	}
	if len(resp.Files) > 0 && SkillStorage == nil {
		return nil, errors.New("未配置 Coze 文件存储")
	}
	committed := false
	defer func() {
		if !committed && len(result.Files) > 0 {
			cleanup, cancel := context.WithTimeout(context.Background(), 15*time.Second)
			defer cancel()
			removeReports(cleanup, dir, s.ID, []SkillResult{*result})
		}
	}()
	for _, file := range resp.Files {
		key := artifactKey(dir, s.ID, result.ID, file.Name)
		if e = SkillStorage.PutObject(ctx, key, file.Data, storage.WithContentType("application/octet-stream"), storage.WithContentDisposition("attachment")); e != nil {
			return nil, errors.New("写入 Coze 文件存储失败")
		}
		link := fmt.Sprintf("/api/chipflow/skill_download?space=%d&id=%s&run=%s&file=%s", space, s.ID, result.ID, url.QueryEscape(file.Name))
		f := SkillResultFile{Name: file.Name, Size: len(file.Data), Download: link}
		if result.Task != 0 {
			f.Artifact = ref(s.ID, result.ID, len(result.Files))
			f.SHA256 = fmt.Sprintf("%x", sha256.Sum256(file.Data))
		}
		result.Files = append(result.Files, f)
	}
	mu.Lock()
	defer mu.Unlock()
	latest, e := readSkill(dir, s.ID)
	if e != nil || latest.BundleID != s.BundleID || latest.NativeRun != s.NativeRun || latest.AllowRun != s.AllowRun || (op == "native" && !latest.accepts(script)) || (op == "eprj3" && !eprj3Allowed(dir, latest)) {
		return nil, errors.New("技能已变更或授权已撤销")
	}
	dest := logDir(dir, s.ID)
	report, _ := json.Marshal(result)
	if e = sealFile(dest, result.ID+".json.enc", dest+"/"+result.ID, report); e != nil {
		return nil, e
	}
	committed = true
	if history, e := skillHistory(dir, s.ID); e == nil && len(history) > 30 {
		// Plugin calls must not evict existing Skill runs. Read-only calls must not evict projects.
		var same []SkillResult
		for _, r := range history {
			if (r.Runtime == "eprj3") != (op == "eprj3") {
				continue
			}
			if op == "eprj3" && (len(r.Files) == 0) != (len(result.Files) == 0) {
				continue
			}
			same = append(same, r)
		}
		if len(same) > 30 {
			removeReports(ctx, dir, s.ID, same[30:])
		}
	}
	return result, nil
}
