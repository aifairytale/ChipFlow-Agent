package externalagents

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strconv"
	"strings"
	"unicode/utf8"
)

// The workflow owns the scope. Model arguments and remote A2A responses cannot select an account or space.
type eprj3Key struct{}
type eprj3Scope struct{ uid, space int64 }

func WithEPRJ3Scope(ctx context.Context, uid, space int64) context.Context {
	return context.WithValue(ctx, eprj3Key{}, eprj3Scope{uid, space})
}

func eprj3Allowed(dir string, s Skill) bool {
	if !s.NativeRun || s.BundleID == "" {
		return false
	}
	rule, ok := desktopRule(dir, s.Digest)
	return ok && rule.EPRJ3 && rule.Name == "easyeda-eprj3"
}

func eprj3Skill(dir string, body map[string]any) (Skill, error) {
	// Keep a chain on the resource that produced its snapshot, even if a second
	// authorized copy was imported more recently.
	var ref string
	for _, key := range []string{"project", "run", "design", "geometry", "report"} {
		if id, ok := body[key].(string); ok && validID.MatchString(id) {
			ref = id
			break
		}
	}
	entries, err := os.ReadDir(dir)
	if err != nil && !os.IsNotExist(err) {
		return Skill{}, err
	}
	var selected Skill
	for _, entry := range entries {
		id, ok := strings.CutSuffix(entry.Name(), ".skill")
		if !ok || !validID.MatchString(id) {
			continue
		}
		s, err := readSkill(dir, id)
		if err != nil || !eprj3Allowed(dir, s) {
			continue
		}
		if ref != "" {
			if record, e := readReport(dir, s.ID, ref); e == nil && record.Runtime == "eprj3" {
				return s, nil
			}
		}
		if selected.ID == "" || s.EditTime > selected.EditTime {
			selected = s
		}
	}
	if selected.ID == "" {
		return Skill{}, errors.New("请启动本机运行环境，并在当前空间导入已授权的 easyeda-eprj3 技能包并启用 Windows 本机运行")
	}
	return selected, nil
}

// A snapshot is an immutable output of this plugin. Never accept local paths or arbitrary Skill ZIPs.
func eprj3Input(ctx context.Context, dir string, s Skill, id, file string) ([]byte, error) {
	record, err := readReport(dir, s.ID, id)
	if err != nil || record.Runtime != "eprj3" {
		return nil, errors.New("EPRJ3 文件引用无效或已过期")
	}
	data, err := readArtifact(ctx, dir, s.ID, id, file)
	if err != nil || len(data) == 0 || len(data) > maxZip {
		return nil, fmt.Errorf("无法读取 EPRJ3 文件 %s", file)
	}
	return data, nil
}

// Only text artifacts explicitly returned by the plugin may enter model context.
// File offsets are UTF-8 byte positions and never split a multibyte character.
func readEPRJ3Text(ctx context.Context, dir string, skill Skill, body map[string]any) (string, error) {
	var req struct {
		Run    string
		File   string
		Offset int
	}
	raw, err := json.Marshal(body)
	if err != nil || len(raw) > 1024 || json.Unmarshal(raw, &req) != nil || !validID.MatchString(req.Run) {
		return "", errors.New("需要有效的 run、file 和整数 offset")
	}
	switch req.File {
	case "design.json", "geometry.json", "report.json", "audit.json", "build.json", "netlist.json", "project-report.md", "result.json", "result.txt":
	default:
		return "", errors.New("只能读取 EPRJ3 生成的文本文件")
	}
	data, err := eprj3Input(ctx, dir, skill, req.Run, req.File)
	if err != nil {
		return "", err
	}
	start := req.Offset
	if !utf8.Valid(data) || start < 0 || start > len(data) || (start < len(data) && !utf8.RuneStart(data[start])) {
		return "", errors.New("无效的文本或字节偏移，请传入上次返回的 next")
	}
	end := min(start+8192, len(data))
	for end < len(data) && !utf8.RuneStart(data[end]) {
		end--
	}
	next := end
	if end == len(data) {
		next = 0
	}
	reply, err := json.Marshal(map[string]any{
		"ok": true, "status": "ok", "run": req.Run, "result": string(data[start:end]), "next": next,
		"message": "", "files": "[]", "project": "", "design": "", "report": "", "geometry": "",
	})
	return string(reply), err
}

func InvokeEPRJ3(ctx context.Context, user, name string, body map[string]any) (string, error) {
	scope, ok := ctx.Value(eprj3Key{}).(eprj3Scope)
	if !ok || scope.uid <= 0 || scope.space <= 0 || user != strconv.FormatInt(scope.uid, 10) || os.Getenv("CHIPFLOW_AGENT_DIR") == "" {
		return "", errors.New("EPRJ3 需要已授权的工作流用户和空间")
	}
	dir := directory(scope.uid, scope.space)
	s, err := eprj3Skill(dir, body)
	if err != nil {
		return "", err
	}
	if name == "artifact_read" {
		return readEPRJ3Text(ctx, dir, s, body)
	}
	b, err := readBundle(dir, s)
	if err != nil {
		return "", err
	}
	args := make(map[string]any, len(body))
	for k, v := range body {
		args[k] = v
	}
	req := map[string]any{"operation": "eprj3", "user": user, "space": fmt.Sprint(scope.space), "tool": name,
		"body": args, "archive": b.data, "root": b.root}
	project, _ := args["project"].(string)
	if project != "" {
		snapshot, err := eprj3Input(ctx, dir, s, project, "project.zip")
		if err != nil {
			return "", err
		}
		req["snapshot"] = snapshot
	}
	for _, key := range []string{"design", "report", "geometry"} {
		if id, ok := args[key].(string); ok && validID.MatchString(id) {
			data, err := eprj3Input(ctx, dir, s, id, key+".json")
			if err != nil {
				return "", err
			}
			args[key] = string(data)
		}
	}
	if data, e := json.Marshal(args); e != nil || len(data) > 3<<20 {
		return "", errors.New("EPRJ3 输入过大或格式无效")
	}
	r, err := dispatchSkill(ctx, scope.space, dir, s, name, req)
	if err != nil {
		return "", err
	}
	if r.Status == "" {
		return "", errors.New("EPRJ3 执行器未返回状态，请检查版本或本机运行环境")
	}
	refs := map[string]string{"project": project}
	for _, f := range r.Files {
		switch f.Name {
		case "project.zip":
			refs["project"] = r.ID
		case "design.json", "geometry.json", "report.json":
			refs[strings.TrimSuffix(f.Name, ".json")] = r.ID
		}
	}
	files, err := json.Marshal(r.Files)
	if err != nil {
		return "", err
	}
	response := map[string]any{"ok": r.Status == "ok", "status": r.Status, "run": r.ID,
		"project": refs["project"], "design": refs["design"], "geometry": refs["geometry"], "report": refs["report"],
		"result": r.Out, "message": r.Err, "files": string(files), "next": 0}
	data, err := json.Marshal(response)
	return string(data), err
}
