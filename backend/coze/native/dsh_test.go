package externalagents

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
)

func TestDSHProfileSelection(t *testing.T) {
	var submitted atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/.well-known/agent-card.json" {
			fmt.Fprintf(w, `{"name":"DSH","supportedInterfaces":[{"protocolBinding":"HTTP+JSON","protocolVersion":"1.0","url":"http://%s"}],"capabilities":{"extensions":[{"uri":"%s","params":{"profiles":[{"id":"coze-read","name":"Read"},{"id":"../personal","name":"Bad"},{"id":"coze-read","name":"Duplicate"},{"id":"coze-edit","name":"Edit"}],"defaultProfile":"coze-read"}}]}}`, r.Host, OptionsURI)
			return
		}
		submitted.Add(1)
		var data struct {
			Message struct{ Metadata map[string]ModelOptions }
		}
		if json.NewDecoder(r.Body).Decode(&data) != nil || data.Message.Metadata[OptionsURI].Profile != "coze-edit" {
			t.Error("selected profile did not reach A2A")
		}
		fmt.Fprint(w, `{"message":{"parts":[{"text":"done"}]}}`)
	}))
	defer server.Close()
	t.Setenv("CHIPFLOW_A2A_ORIGINS", server.URL)
	r := Record{Asset: Asset{Endpoint: server.URL}}
	ctx := context.Background()
	a, e := verify(ctx, r)
	if e != nil || len(a.Options.Profiles) != 2 || a.Options.DefaultProfile != "coze-read" {
		t.Fatal(e, a)
	}
	for _, invalid := range []ModelOptions{{Profile: "../personal"}, {Profile: "unknown"}, {Profile: "coze-read", Effort: "high"}} {
		if _, e := RunWithOptions(ctx, r, invalid, "task"); e == nil {
			t.Fatal("invalid option accepted")
		}
	}
	if _, e := RunWithOptions(ctx, r, ModelOptions{Profile: "coze-edit"}, "task"); e != nil || submitted.Load() != 1 {
		t.Fatal(e)
	}
}

func TestDSHBridge(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	var calls atomic.Int32
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Api-Key") != "private-provider-key" || r.Header.Get("Cookie") != "" || r.Header.Get("Authorization") != "" {
			t.Error("credential handling")
		}
		if calls.Add(1) > 1 {
			http.Error(w, "private-provider-key", 401)
			return
		}
		fmt.Fprint(w, "stream data")
	}))
	defer provider.Close()
	job := DesktopJob{Space: "2", User: "1", Model: "flash", connection: &dshConnection{model: "flash", endpoint: provider.URL, key: "private-provider-key"}}
	id, cleanup, e := job.ticket()
	if e != nil {
		t.Fatal(e)
	}
	defer cleanup()
	stem := filepath.Join(dir, ".dsh-jobs", id)
	raw, e := os.ReadFile(stem + ".json")
	if e != nil || strings.Contains(string(raw), "private-provider-key") {
		t.Fatal("secret in ticket")
	}
	client := &http.Client{Transport: &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
		return net.Dial("unix", stem+".sock")
	}}}
	for _, tc := range []struct {
		token, model, path string
		status             int
	}{
		{"bad", "flash", "messages", 403}, {id, "flash", "files", 403}, {id, "wrong", "messages", 400},
		{id, "flash", "messages", 200}, {id, "flash", "messages", 401},
	} {
		req, _ := http.NewRequest("POST", "http://coze/v1/"+tc.path, strings.NewReader(`{"model":"`+tc.model+`"}`))
		req.Header.Set("X-Api-Key", tc.token)
		req.Header.Set("Cookie", "private")
		res, e := client.Do(req)
		if e != nil {
			t.Fatal(e)
		}
		b, _ := io.ReadAll(res.Body)
		res.Body.Close()
		if res.StatusCode != tc.status || strings.Contains(string(b), "private-provider-key") || tc.status == 200 && string(b) != "stream data" {
			t.Fatal("bad response", res.StatusCode)
		}
	}
	if calls.Load() != 2 {
		t.Fatal("unexpected upstream calls")
	}
	cleanup()
	for _, ext := range []string{".json", ".sock"} {
		if _, e := os.Stat(stem + ext); !os.IsNotExist(e) {
			t.Fatal("job not cleaned up")
		}
	}
}

func TestDSHOriginAndScope(t *testing.T) {
	for _, s := range []string{"", "https://api.deepseek.com", "https://api.deepseek.com/v1/", "https://api.deepseek.com/anthropic"} {
		if url, e := dshEndpoint(s); e != nil || url != "https://api.deepseek.com/anthropic/v1/messages" {
			t.Fatal(s, url, e)
		}
	}
	if _, e := dshEndpoint("http://localhost"); e == nil {
		t.Fatal("plaintext origin allowed")
	}
	dir := t.TempDir()
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	r := Record{Asset: Asset{Runtime: "dsh", Endpoint: "http://172.18.0.1:19095"}, Token: "local"}
	if _, e := PrepareDesktop(context.Background(), r, 1, 2, nil); e == nil {
		t.Fatal("no marker")
	}
	os.WriteFile(filepath.Join(dir, ".dsh-local.json"), []byte(`{"user":"1","space":"2","origin":"http://172.18.0.1:19095"}`), 0600)
	if _, e := PrepareDesktop(context.Background(), r, 2, 2, nil); e == nil || !strings.Contains(e.Error(), "授权") {
		t.Fatal("foreign scope", e)
	}
}

func TestDSHOptions(t *testing.T) {
	c := Capabilities{DefaultProfile: "coze-mini", Profiles: []ProfileSpec{
		{ID: "coze-mini", Name: "mini"}, {ID: "coze-custom", Name: "自定义"}, {ID: "coze-full", Name: "完全权限"},
	}, DSHEfforts: []string{"off", "low", "high", "max", "invalid"}}
	clean := c.clean()
	for _, level := range []string{"off", "low", "high", "max"} {
		if err := (ModelOptions{Effort: level, SystemPrompt: "role", Profile: "coze-custom", Permissions: &DSHPermissions{Sandbox: "read-only", Approval: "never"}}).checkDSH(clean); err != nil {
			t.Fatal(err)
		}
	}
	for _, mode := range []string{"read-only", "workspace-write", "danger-full-access"} {
		for _, approval := range []string{"never", "ask"} {
			p := DSHPermissions{Sandbox: mode, Approval: approval}
			body, err := json.Marshal(p)
			if err != nil || !p.valid() || string(body) != fmt.Sprintf(`{"sandbox":"%s","approval":"%s"}`, mode, approval) {
				t.Fatal("unexpected DSH permission payload", string(body), err)
			}
		}
	}
	on, off := true, false
	for _, o := range []ModelOptions{
		{Profile: "coze-mini", Permissions: &DSHPermissions{Sandbox: "workspace-write"}}, {Profile: "coze-custom"},
		{Profile: "coze-custom", Permissions: &DSHPermissions{Sandbox: "local-eda"}},
		{Profile: "coze-custom", Permissions: &DSHPermissions{Sandbox: "read-only", Approval: "auto"}},
		{Profile: "coze-custom", Permissions: &DSHPermissions{Sandbox: "read-only", LegacyWrite: &on}},
		{Profile: "coze-custom", Permissions: &DSHPermissions{LegacyTerminal: &on}},
		{Profile: "coze-custom", Permissions: &DSHPermissions{LegacyWrite: &off, LegacyTerminal: &off, LegacyEDA: &on}},
		{Profile: "invalid"}, {Effort: "invalid"}, {Model: "forbidden"}, {SystemPrompt: strings.Repeat("x", 65537)},
	} {
		if o.checkDSH(clean) == nil {
			t.Fatal("invalid DSH settings accepted")
		}
	}
}

func TestDSHProfileTools(t *testing.T) {
	c := Capabilities{Profiles: []ProfileSpec{{ID: "coze-custom", Name: "custom"}},
		DSHMCP: []DSHServer{{ID: "studio", Tools: []string{"read", "read", "bad tool"}}, {ID: "bad id", Tools: []string{"test"}}}}
	clean := c.clean()
	if len(clean.DSHMCP) != 1 || len(clean.DSHMCP[0].Tools) != 1 {
		t.Fatal(clean.DSHMCP)
	}
	allowed := []string{"read", "skill", "pwsh"}
	p := &DSHPermissions{Sandbox: "workspace-write", Approval: "ask", Allow: &allowed, AdditionalWritableRoots: []string{"D:\\Shared Projects"}, MCP: map[string][]string{"studio": {"read"}}}
	opt := ModelOptions{Profile: "coze-custom", Permissions: p}
	if err := opt.checkDSH(clean); err != nil || !p.LoadSkills() {
		t.Fatal(err)
	}
	p.DisableTools = true
	if p.LoadSkills() {
		t.Fatal("blocked node still loads skills")
	}
	p.DisableTools = false
	allowed = []string{"read"}
	if p.LoadSkills() {
		t.Fatal("unlisted skill access")
	}
	for _, bad := range []string{"D:\\", "D:\\..\\Windows", "\\\\remote\\share", "relative", "C:\\data:stream", "C:\\path\\."} {
		p.AdditionalWritableRoots = []string{bad}
		if opt.checkDSH(clean) == nil {
			t.Fatal("accepted invalid directory", bad)
		}
	}
	p.AdditionalWritableRoots = nil
	p.MCP["studio"] = []string{"execute"}
	if opt.checkDSH(clean) == nil {
		t.Fatal("accepted unregistered MCP tool")
	}
	p.MCP = nil
	allowed = []string{"mcp__other__execute"}
	if opt.checkDSH(clean) == nil {
		t.Fatal("unsanctioned tool in native allow list")
	}
}
