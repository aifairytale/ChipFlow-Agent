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
	"sync"
	"testing"
)

func setupSession(t *testing.T) SessionScope {
	t.Helper()
	t.Setenv("CHIPFLOW_AGENT_DIR", t.TempDir())
	key := filepath.Join(t.TempDir(), "key")
	if e := os.WriteFile(key, make([]byte, 32), 0600); e != nil {
		t.Fatal(e)
	}
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", key)
	id := ID()
	if _, e := save(1, 2, Record{Asset: Asset{ID: id, Name: "x"}}); e != nil {
		t.Fatal(e)
	}
	return SessionScope{Owner: 1, Space: 2, Workflow: 3, Agent: id, Mode: "persistent", Group: "test"}
}
func takeSnapshot(t *testing.T, run *SessionRun, s SessionScope, parents ...string) *SessionSnapshot {
	t.Helper()
	snap, e := run.Open(s, 10, func(path []string) bool {
		for _, p := range parents {
			if path[0] == p {
				return true
			}
		}
		return false
	})
	if e != nil {
		t.Fatal(e)
	}
	return snap
}
func turn(t *testing.T, s *SessionSnapshot, id string) {
	t.Helper()
	if _, err := s.Record(context.Background(), []string{id}, id, id, "prompt_"+id, map[string]any{"n": 3, "answer": id}); err != nil {
		t.Error(err)
	}
}
func TestPersistentForkMerge(t *testing.T) {
	s := setupSession(t)
	ctx := context.Background()
	var run SessionRun
	turn(t, takeSnapshot(t, &run, s), "a")
	// Branch c finishes before b even starts. Both still see exactly a.
	c := takeSnapshot(t, &run, s, "a")
	turn(t, c, "c")
	b := takeSnapshot(t, &run, s, "a")
	if b.History() != c.History() || len(b.Turns) != 1 || b.Turns[0].Node != "a" {
		t.Fatal("sibling visible")
	}
	turn(t, b, "b")
	turn(t, b, "b") // retry is idempotent
	end := takeSnapshot(t, &run, s, "a", "b", "c")
	if len(end.Turns) != 3 || end.Turns[1].Node != "b" || end.Turns[2].Node != "c" || !strings.Contains(end.History(), `"n":3`) {
		t.Fatal(end.History())
	}
	workflow := s
	workflow.Mode = "workflow"
	if len(takeSnapshot(t, &run, workflow, "a").Turns) != 0 {
		t.Fatal("mode not isolated")
	}
	turn(t, takeSnapshot(t, &run, workflow), "unshared")
	if len(takeSnapshot(t, &SessionRun{}, s).Turns) != 0 {
		t.Fatal("committed before root success")
	}
	if err := run.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	var later SessionRun
	if len(takeSnapshot(t, &later, s).Turns) != 3 || len(takeSnapshot(t, &later, workflow).Turns) != 0 {
		t.Fatal("invalid persistence")
	}
	isolated := s
	isolated.Conversation = 101
	if len(takeSnapshot(t, &later, isolated).Turns) != 0 {
		t.Fatal("leaked across chat")
	}
	isolated = s
	isolated.EndUser = "another"
	if len(takeSnapshot(t, &later, isolated).Turns) != 0 {
		t.Fatal("leaked across end user")
	}
	q := SessionRequest{Agent: s.Agent, Workflow: "3", ID: s.id()}
	if _, err := SessionAction(2, 2, "session_read", q); err == nil {
		t.Fatal("other owner read")
	}
	rows, err := SessionAction(1, 2, "session_list", q)
	if err != nil || len(rows.([]SessionEntry)) != 1 {
		t.Fatal(err, rows)
	}
	turn(t, takeSnapshot(t, &later, s), "stale")
	if _, err = SessionAction(1, 2, "session_clear", q); err != nil {
		t.Fatal(err)
	}
	if err = later.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	if len(takeSnapshot(t, &SessionRun{}, s).Turns) != 0 {
		t.Fatal("clear was undone")
	}
}
func TestConcurrentSessionWritesAndCancel(t *testing.T) {
	s := setupSession(t)
	var run SessionRun
	var wg sync.WaitGroup
	for _, id := range []string{"X", "Y"} {
		snap := takeSnapshot(t, &run, s)
		wg.Add(1)
		go func() { defer wg.Done(); turn(t, snap, id) }()
	}
	wg.Wait()
	end := takeSnapshot(t, &run, s, "X", "Y")
	if len(end.Turns) != 2 || end.Turns[0].Node != "X" {
		t.Fatal(end.Turns)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := end.Record(ctx, []string{"end"}, "end", "", "", nil); err == nil {
		t.Fatal("accepted canceled call")
	}
	if err := run.Commit(ctx); err == nil {
		t.Fatal("accepted canceled run")
	}
	if len(takeSnapshot(t, &SessionRun{}, s).Turns) != 0 {
		t.Fatal("canceled run committed")
	}
}
func TestAgentModelExtension(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" {
			fmt.Fprintf(w, `{"name":"agent","supportedInterfaces":[{"url":"http://%s","protocolBinding":"HTTP+JSON","protocolVersion":"1.0"}],"capabilities":{"extensions":[{"uri":"%s","params":{"models":[{"id":"demo","efforts":["low","medium"]}]}}]}}`, r.Host, OptionsURI)
		} else {
			var in struct {
				Message struct{ Metadata map[string]ModelOptions }
			}
			if json.NewDecoder(r.Body).Decode(&in) != nil || in.Message.Metadata[OptionsURI].Effort != "low" || r.Header.Get("A2A-Extensions") != OptionsURI {
				t.Error("missing A2A metadata")
			}
			fmt.Fprint(w, `{"message":{"parts":[{"text":"done"}]}}`)
		}
	}))
	defer srv.Close()
	t.Setenv("CHIPFLOW_A2A_ORIGINS", srv.URL)
	a := Record{Asset: Asset{Endpoint: srv.URL}}
	if _, err := RunWithOptions(context.Background(), a, ModelOptions{Model: "demo", Effort: "low"}, "yes"); err != nil {
		t.Fatal(err)
	}
	if _, err := RunWithOptions(context.Background(), a, ModelOptions{Model: "demo", Effort: "ultra"}, "yes"); err == nil {
		t.Fatal("unsupported reasoning")
	}
}
func TestPreviewDoesNotSaveOrRun(t *testing.T) {
	t.Setenv("CHIPFLOW_AGENT_DIR", t.TempDir())
	q := SkillRequest{Package: bundled("folder/SKILL.md", "demo", "folder/scripts/build.js", "throw new Error()"), Path: "scripts/build.js"}
	meta, err := ManageSkills(1, 2, "skill_import", q)
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(meta)
	if !strings.Contains(string(raw), `"tree"`) || !strings.Contains(string(raw), q.Path) {
		t.Fatal(string(raw))
	}
	out, e := ManageSkills(1, 2, "skill_preview_read", q)
	if e != nil || out.(map[string]any)["content"] != "throw new Error()" {
		t.Fatal(e, out)
	}
	q.Path = "../secret"
	if _, e = ManageSkills(1, 2, "skill_preview_read", q); e == nil {
		t.Fatal("traversal")
	}
	if _, e = os.Stat(directory(1, 2)); !os.IsNotExist(e) {
		t.Fatal("preview persisted")
	}
}

// Two root executions may commit the same persistent conversation in either
// order. Retain each delta exactly once and keep each run's frozen base.
func TestOverlappingRootSessions(t *testing.T) {
	scope := setupSession(t)
	ctx := context.Background()
	var seed, first, second SessionRun
	turn(t, takeSnapshot(t, &seed, scope), "base")
	if err := seed.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	for i, run := range []*SessionRun{&first, &second} {
		s := takeSnapshot(t, run, scope)
		if len(s.Turns) != 1 || s.Turns[0].Node != "base" {
			t.Fatal("unexpected snapshot", s.Turns)
		}
		turn(t, s, fmt.Sprint(i))
	}
	start := make(chan struct{})
	done := make(chan error, 2)
	for _, run := range []*SessionRun{&first, &second} {
		go func() {
			<-start
			// Streaming workflows can signal the end more than once.
			err := run.Commit(ctx)
			if err == nil {
				err = run.Commit(ctx)
			}
			done <- err
		}()
	}
	close(start)
	for i := 0; i < 2; i++ {
		if err := <-done; err != nil {
			t.Fatal(err)
		}
	}
	got := takeSnapshot(t, &SessionRun{}, scope).Turns
	if len(got) != 3 || got[0].Node != "base" || got[1].Node == got[2].Node || got[1].Node == "base" || got[2].Node == "base" {
		t.Fatal("lost, duplicated or overwritten turns", got)
	}
	for _, change := range []func(*SessionScope){
		func(s *SessionScope) { s.Group = "other" },
		func(s *SessionScope) { s.Workflow++ },
		func(s *SessionScope) { s.Space++ },
		func(s *SessionScope) { s.Owner++ },
		func(s *SessionScope) { s.Agent = ID() },
		func(s *SessionScope) { s.Connector++ },
		func(s *SessionScope) { s.Section++ },
		func(s *SessionScope) { s.Mode = "workflow" },
	} {
		other := scope
		change(&other)
		if len(takeSnapshot(t, &SessionRun{}, other).Turns) > 0 {
			t.Fatal("leaked between session scopes", other)
		}
	}
}
