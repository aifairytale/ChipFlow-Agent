package externalagent

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestTask(t *testing.T) {
	r := &Runner{dir: t.TempDir(), timeout: 4 * time.Second}
	go func() {
		for i := 0; i < 80; i++ {
			files, _ := filepath.Glob(filepath.Join(r.dir, "*.task"))
			if len(files) > 0 {
				path := strings.TrimSuffix(files[0], ".task")
				data, _ := json.Marshal(envelope{Version: 1, ID: filepath.Base(path), Status: "completed", Artifact: "{}"})
				os.WriteFile(path+".result", data, 0600)
				return
			}
			time.Sleep(25 * time.Millisecond)
		}
	}()
	out, err := r.Invoke(context.Background(), map[string]any{"input": "test"})
	if err != nil || out["state"] != "completed" {
		t.Fatal(out, err)
	}
}
func TestTimeout(t *testing.T) {
	r := &Runner{dir: t.TempDir(), timeout: 20 * time.Millisecond}
	_, err := r.Invoke(context.Background(), nil)
	files, _ := filepath.Glob(filepath.Join(r.dir, "*.cancel"))
	if !errors.Is(err, context.DeadlineExceeded) || len(files) != 1 {
		t.Fatal(err, files)
	}
}
