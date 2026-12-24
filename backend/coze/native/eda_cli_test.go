package externalagents

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCLIContracts(t *testing.T) {
	names := map[string]bool{}
	for i, op := range CLIRegistry {
		if op.ID != 9860004+int64(i) || names[op.Name] {
			t.Fatal(op)
		}
		names[op.Name] = true
		if op.Name != "cli_detect" && (op.Name != "cli_"+strings.ReplaceAll(strings.TrimPrefix(op.Cmd, "--"), " ", "_") || !strings.Contains(op.Description, "easyeda-pro") || !strings.Contains(op.Description, "lceda-pro")) {
			t.Fatalf("CLI mapping mismatch %s", op.Name)
		}
	}
}
func TestCLIIdentityAndArtifacts(t *testing.T) {
	dir, _ := desktopFixture(t)
	zip := bundled("SKILL.md", "official-example", "scripts/detect-easyeda-cli.ps1", "ok")
	info, _, err := parseSkill(zip)
	if err != nil {
		t.Fatal(err)
	}
	cfg := desktopConfig{User: "10", Space: "20", CLI: []string{"cli_detect"}, Rules: map[string]localRule{
		info.Digest: {Name: "easyeda-cli", EDA: true, Scripts: []string{"scripts/detect-easyeda-cli.ps1"}},
	}}
	data, _ := json.Marshal(cfg)
	if err = os.WriteFile(filepath.Join(dir, ".desktop.json"), data, 0600); err != nil {
		t.Fatal(err)
	}
	raw, err := ManageSkills(10, 20, "skill_save", SkillRequest{Skill: Skill{Name: "easyeda-cli", Body: "test", NativeRun: true}, Package: zip})
	if err != nil {
		t.Fatal(err)
	}
	id := raw.(Skill).ID
	s := CLIScope{User: 10, Space: 20, Task: 30}
	if !s.Official([]string{id}) || s.Official([]string{ID()}) {
		t.Fatal("official CLI skill recognition")
	}
	other := s
	other.Space++
	if other.Official([]string{id}) || len(other.Allowed()) != 0 {
		t.Fatal("space leak")
	}
	old := SkillStorage
	defer func() { SkillStorage = old }()
	store := &fakeSkillsStore{files: map[string][]byte{}}
	SkillStorage = store
	if _, err := s.StageCLIFile(context.Background(), id, "batch.js", "return 2"); err == nil {
		t.Fatal("unauthorized staging")
	}
	cfg.CLI = append(cfg.CLI, "cli_invoke", "cli_format_validate")
	data, _ = json.Marshal(cfg)
	if err = os.WriteFile(filepath.Join(dir, ".desktop.json"), data, 0600); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"../x.js", "C:/temp.js", "bad.exe", "file.zip"} {
		if _, err := s.StageCLIFile(context.Background(), id, name, "return 2"); err == nil {
			t.Fatalf("accepted %s", name)
		}
	}
	staged, err := s.StageCLIFile(context.Background(), id, "batch.js", "return 2")
	if err != nil {
		t.Fatal(err)
	}
	batch, e := s.input(context.Background(), staged.Artifact)
	if e != nil || string(batch["data"].([]byte)) != "return 2" {
		t.Fatal("staged script", e)
	}
	run := ID()
	file, err := s.saveCopy(context.Background(), id, run, []byte("copy"))
	if err != nil {
		t.Fatal(err)
	}
	packet, err := s.input(context.Background(), file.Artifact)
	if err != nil || packet["sha256"] != fmt.Sprintf("%x", sha256.Sum256([]byte("copy"))) {
		t.Fatal(err, packet)
	}
	next := s
	next.Task++
	if _, err := next.input(context.Background(), file.Artifact); err == nil {
		t.Fatal("task leak")
	}
	if _, err := other.input(context.Background(), file.Artifact); err == nil {
		t.Fatal("space leak")
	}
	for key := range store.files {
		store.files[key] = []byte("tamper")
	}
	if _, err := s.input(context.Background(), file.Artifact); err == nil {
		t.Fatal("stale version accepted")
	}
	if _, err := s.input(context.Background(), "C:/temp/user.js"); err == nil {
		t.Fatal("accepted absolute path")
	}
}

func TestCLIDispatchNoReplay(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	err := os.WriteFile(filepath.Join(dir, ".desktop.json"), []byte(`{"user":"1","space":"2","cli":["cli_doctor"]}`), 0600)
	if err != nil {
		t.Fatal(err)
	}
	l, err := net.Listen("unix", filepath.Join(dir, ".skills.sock"))
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	id := ID()
	done := make(chan struct{})
	go func() {
		defer close(done)
		for i, name := range []string{"cli_doctor", "cli_poll", "cli_poll", "cli_poll", "cli_finish"} {
			conn, e := l.Accept()
			if e != nil {
				return
			}
			var data map[string]any
			e = json.NewDecoder(conn).Decode(&data)
			if e != nil || data["operation"] != name || data["user"] != "1" || data["space"] != "2" || data["task"] != "3" {
				t.Errorf("bad packet %v", data)
			}
			out := map[string]any{"request_id": id}
			if i == 2 {
				conn.Close()
				continue
			}
			if i == 3 {
				out["reply"] = map[string]any{"ok": true, "value": "connected"}
			}
			_ = json.NewEncoder(conn).Encode(out)
			conn.Close()
		}
	}()
	s := CLIScope{User: 1, Space: 2, Task: 3}
	if _, err := s.Call(context.Background(), "cli_stop", nil); err == nil {
		t.Fatal("ungranted tool")
	}
	raw, err := s.Call(context.Background(), "cli_doctor", nil)
	if err != nil || !strings.Contains(string(raw), "connected") {
		t.Fatal(err, string(raw))
	}
	if err = s.Finish(); err != nil {
		t.Fatal(err)
	}
	<-done
}
