package externalagents

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func desktopFixture(t *testing.T) (string, SkillRequest) {
	t.Helper()
	dir := t.TempDir()
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	key := filepath.Join(dir, "key")
	if err := os.WriteFile(key, make([]byte, 32), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", key)
	pkg := bundled("demo/SKILL.md", "private-document", "demo/test.js", "console.log('ok')")
	info, _, err := parseSkill(pkg)
	if err != nil || len(info.Digest) != 64 {
		t.Fatal("invalid fingerprint", err)
	}
	config := desktopConfig{User: "10", Space: "20", Rules: map[string]localRule{info.Digest: {Scripts: []string{"test.js"}, EDA: true}}}
	data, _ := json.Marshal(config)
	if err = os.WriteFile(filepath.Join(dir, ".desktop.json"), data, 0600); err != nil {
		t.Fatal(err)
	}
	return dir, SkillRequest{Skill: Skill{Name: "demo", Body: "edited-private-document", NativeRun: true, AllowRun: true}, Package: pkg}
}

func TestWindowsSkillAuthorization(t *testing.T) {
	dir, req := desktopFixture(t)
	for _, pair := range [][2]int64{{10, 21}, {11, 20}} {
		if _, err := ManageSkills(pair[0], pair[1], "skill_save", req); err == nil {
			t.Fatal("wrong space or user accepted")
		}
	}
	saved, err := ManageSkills(10, 20, "skill_save", req)
	if err != nil {
		t.Fatal(err)
	}
	s := saved.(Skill)
	if s.AllowRun || !s.NativeRun || !s.accepts("test.js") || !s.accepts("lceda-pro") || s.accepts("other.js") {
		t.Fatal("bad permissions")
	}
	forged := SkillRequest{Skill: s, Package: bundled("demo/SKILL.md", "different", "demo/test.js", "changed")}
	if _, err := ManageSkills(10, 20, "skill_save", forged); err == nil {
		t.Fatal("digest supplied by caller was trusted")
	}
	req = SkillRequest{Skill: s, Remote: true, Run: SkillCommand{Script: "test.js"}}
	if _, err := ManageSkills(10, 20, "skill_run", req); err == nil || !strings.Contains(err.Error(), "远程") {
		t.Fatal("unexpected remote authorization", err)
	}
	for _, local := range []bool{false, true} {
		text, err := Catalog(10, 20, []string{s.ID}, local)
		if err != nil || strings.Contains(text, "lceda-pro") != local {
			t.Fatal("bad skill catalog", err)
		}
	}
	if err = os.Remove(filepath.Join(dir, ".desktop.json")); err != nil {
		t.Fatal(err)
	}
	current, err := readSkill(directory(10, 20), s.ID)
	if err != nil || !current.NativeRun || len(current.NativeEntries) != 0 {
		t.Fatal("stale local grants")
	}
	if _, err = ManageSkills(10, 20, "skill_run", SkillRequest{Skill: s, Run: SkillCommand{Script: "test.js"}}); err == nil {
		t.Fatal("missing runtime should fail closed")
	}
}

func TestCodexTaskLocalPackages(t *testing.T) {
	dir, req := desktopFixture(t)
	saved, err := ManageSkills(10, 20, "skill_save", req)
	if err != nil {
		t.Fatal(err)
	}
	ids := []string{saved.(Skill).ID}
	ctx := context.Background()
	received := make(chan string, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/.well-known/agent-card.json" {
			fmt.Fprintf(w, `{"name":"demo","supportedInterfaces":[{"url":"http://%s","protocolBinding":"HTTP+JSON","protocolVersion":"1.0"}],"capabilities":{"extensions":[{"uri":"%s"}]}}`, r.Host, LocalSkillsURI)
			return
		}
		var payload struct {
			Message struct{ Metadata map[string]map[string]string }
		}
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			t.Error(err)
			http.Error(w, "error", 400)
			return
		}
		m := payload.Message.Metadata[LocalSkillsURI]
		if len(m) != 1 || !validID.MatchString(m["ticket"]) {
			t.Error("only an opaque ticket may be transmitted")
			http.Error(w, "error", 400)
			return
		}
		path := filepath.Join(dir, ".codex-jobs", m["ticket"]+".json")
		raw, err := os.ReadFile(path)
		var job DesktopJob
		if err != nil || json.Unmarshal(raw, &job) != nil || job.Space != "20" || job.User != "10" || len(job.Skills) != 1 ||
			job.Skills[0].Body != req.Skill.Body || len(job.Skills[0].Archive) == 0 || !job.Skills[0].Native {
			t.Error("invalid job")
		}
		received <- path
		fmt.Fprint(w, `{"message":{"parts":[{"text":"OK"}]}}`)
	}))
	defer server.Close()
	t.Setenv("CHIPFLOW_A2A_ORIGINS", server.URL)
	record := Record{Asset: Asset{Endpoint: server.URL}, Token: "test"}
	if j, err := PrepareDesktop(ctx, record, 10, 20, ids); j != nil || err != nil {
		t.Fatal("no local marker")
	}
	marker, _ := json.Marshal(map[string]string{"origin": server.URL})
	if err := os.WriteFile(filepath.Join(dir, ".codex-local.json"), marker, 0600); err != nil {
		t.Fatal(err)
	}
	other := Record{Asset: Asset{Endpoint: server.URL + ".other"}, Token: "test"}
	if j, err := PrepareDesktop(ctx, other, 10, 20, ids); j != nil || err != nil {
		t.Fatal("wrong origin")
	}
	if j, err := PrepareDesktop(ctx, record, 11, 20, ids); j != nil || err == nil {
		t.Fatal("wrong user")
	}
	job, err := PrepareDesktop(ctx, record, 10, 20, ids)
	if err != nil || job == nil {
		t.Fatal(err)
	}
	if _, err = RunWithJob(ctx, record, ModelOptions{}, job, "test"); err != nil {
		t.Fatal(err)
	}
	select {
	case path := <-received:
		if _, err = os.Stat(path); !os.IsNotExist(err) {
			t.Fatal("ticket was retained")
		}
	default:
		t.Fatal("no request")
	}
}
