package externalagents

import (
	"archive/zip"
	"bytes"
	"context"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"errors"
	"time"
)

//go:embed probe_environment.py
var environmentProbe []byte

// This is a fixed version and mount check. It is intentionally independent of
// the selected skill so a package cannot shadow the probe or inject a module.
func checkEnvironment(ctx context.Context) (json.RawMessage, error) {
	var archive bytes.Buffer
	w := zip.NewWriter(&archive)
	script, e := w.Create("probe.py")
	if e != nil {
		return nil, e
	}
	if _, e = script.Write(environmentProbe); e != nil {
		return nil, e
	}
	if e = w.Close(); e != nil {
		return nil, e
	}
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	raw, e := Dispatch(ctx, map[string]string{"operation": "sandbox", "archive": base64.StdEncoding.EncodeToString(archive.Bytes()), "script": "probe.py"})
	if e != nil {
		return nil, e
	}
	var result struct {
		ExitCode int `json:"exit_code"`
		Stdout   string
	}
	if json.Unmarshal(raw, &result) != nil || result.ExitCode != 0 || !json.Valid([]byte(result.Stdout)) {
		return nil, errors.New("无法确认脚本环境，请检查执行器和镜像")
	}
	return json.RawMessage(result.Stdout), nil
}
