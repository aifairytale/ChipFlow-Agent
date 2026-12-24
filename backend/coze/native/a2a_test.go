package externalagents

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestLifecycle(t *testing.T) {
	var posts atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, q *http.Request) {
		if q.Header.Get("Authorization") != "Bearer example" || q.Header.Get("A2A-Version") != "1.0" {
			w.WriteHeader(401)
			return
		}
		switch q.URL.Path {
		case "/.well-known/agent-card.json":
			fmt.Fprintf(w, `{"name":"demo","supportedInterfaces":[{"url":"http://%s","protocolBinding":"HTTP+JSON","protocolVersion":"1.0"}]}`, q.Host)
		case "/message:send":
			if posts.Add(1) == 1 {
				fmt.Fprint(w, `{"message":{"parts":[{"text":"OK"}]}}`)
			} else {
				fmt.Fprint(w, `{"task":{"id":"x","status":{"state":"TASK_STATE_WORKING"}}}`)
			}
		case "/tasks/x":
			fmt.Fprint(w, `{"id":"x","status":{"state":"TASK_STATE_COMPLETED"},"artifacts":[{"parts":[{"text":"DONE"}]}]}`)
		case "/tasks/x:cancel":
			fmt.Fprint(w, `{"id":"x","status":{"state":"TASK_STATE_CANCELED"}}`)
		default:
			w.WriteHeader(404)
		}
	}))
	defer server.Close()
	t.Setenv("CHIPFLOW_AGENT_DIR", t.TempDir())
	t.Setenv("CHIPFLOW_A2A_ORIGINS", "")
	key := t.TempDir() + "/key"
	if e := os.WriteFile(key, make([]byte, 32), 0600); e != nil {
		t.Fatal(e)
	}
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", key)
	ctx := context.Background()
	r := Record{Asset: Asset{Endpoint: server.URL}, Token: "example"}
	if _, e := Manage(ctx, 1, 2, "verify", r); e == nil {
		t.Fatal("HTTP not blocked")
	}
	t.Setenv("CHIPFLOW_A2A_ORIGINS", server.URL)
	x, e := Manage(ctx, 1, 2, "create", r)
	if e != nil || posts.Load() != 0 {
		t.Fatal(e)
	}
	id := x.(Asset).ID
	list, e := Manage(ctx, 1, 2, "list", Record{})
	if e != nil || len(list.([]Asset)) != 1 || list.([]Asset)[0].EditTime <= 0 {
		t.Fatal("edit time unavailable")
	}
	b, _ := json.Marshal(list)
	if e != nil || strings.Contains(string(b), "example") || !strings.Contains(string(b), id) {
		t.Fatal("list")
	}
	if _, e := Load(1, 3, id); e == nil {
		t.Fatal("wrong space")
	}
	if _, e := Load(2, 2, id); e == nil {
		t.Fatal("wrong user")
	}
	a, e := Load(1, 2, id)
	if e != nil {
		t.Fatal(e)
	}
	for _, s := range []string{"OK", "DONE"} {
		out, e := Run(ctx, a, "test")
		if e != nil || out["text"] != s {
			t.Fatal(out, e)
		}
	}
	c, cancel := context.WithTimeout(ctx, 150*time.Millisecond)
	defer cancel()
	if _, e := Run(c, a, "test"); e != context.DeadlineExceeded || posts.Load() != 3 {
		t.Fatal(e)
	}
	if _, e := Manage(ctx, 1, 2, "delete", a); e != nil {
		t.Fatal(e)
	}
	if _, e := Load(1, 2, id); e == nil {
		t.Fatal("still available")
	}
}

func TestImageParts(t *testing.T) {
	ctx := context.Background()
	for _, v := range []string{"http://localhost/test", "https://127.0.0.1/private", "data:image/png;base64,Zm9v"} {
		if _, err := ImagePart(ctx, v); err == nil {
			t.Fatal(v)
		}
	}
	part, err := ImagePart(ctx, "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
	if err != nil || part["mediaType"] != "image/png" || part["raw"] == "" {
		t.Fatal(err)
	}
}
