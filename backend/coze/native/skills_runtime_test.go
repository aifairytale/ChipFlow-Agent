package externalagents

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/coze-dev/coze-studio/backend/infra/storage"
)

func bundled(entries ...string) string {
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for i := 0; i < len(entries); i += 2 {
		f, _ := w.Create(entries[i])
		_, _ = f.Write([]byte(entries[i+1]))
	}
	_ = w.Close()
	return base64.StdEncoding.EncodeToString(b.Bytes())
}

func TestSkillArchiveValidation(t *testing.T) {
	for _, name := range []string{"../foo", "folder/../file.js", "folder/.env", "folder/a\\b", "folder//path", "folder/SKill.MD", "top.js", "folder/../x", "folder/C:/path", "folder/.git/config"} {
		if _, err := inspectSkill(bundled("folder/SKILL.md", "hello", name, "x")); err == nil {
			t.Error(name)
		}
	}
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	f, _ := w.Create("SKILL.md")
	f.Write([]byte("OK"))
	h := &zip.FileHeader{Name: "a.py"}
	h.SetMode(os.ModeSymlink | 0777)
	f, _ = w.CreateHeader(h)
	f.Write([]byte("/etc/passwd"))
	w.Close()
	if _, err := openBundle(b.Bytes(), true); err == nil {
		t.Fatal("link")
	}
}

type fakeSkillsStore struct {
	storage.Storage
	files map[string][]byte
}

func (s *fakeSkillsStore) PutObject(_ context.Context, k string, data []byte, _ ...storage.PutOptFn) error {
	s.files[k] = data
	return nil
}
func (s *fakeSkillsStore) GetObject(_ context.Context, k string) ([]byte, error) {
	return s.files[k], nil
}
func (s *fakeSkillsStore) DeleteObject(_ context.Context, k string) error {
	delete(s.files, k)
	return nil
}

func TestSkillBundleLifecycle(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("CHIPFLOW_AGENT_DIR", dir)
	key := filepath.Join(dir, "key")
	if err := os.WriteFile(key, make([]byte, 32), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", key)
	uid, space := int64(100), int64(200)
	req := SkillRequest{Skill: Skill{Name: "skill1", Body: "hidden-marker", Description: "test"}, Project: "10",
		Package: bundled("bundle/SKILL.md", "hidden-marker", "bundle/a.js", "console.log('hello')", "bundle/docs/file.md", strings.Repeat("测试", 6000))}
	action := func(op string) any {
		v, e := ManageSkills(uid, space, "skill_"+op, req)
		if e != nil {
			t.Fatalf("%s: %v", op, e)
		}
		return v
	}
	req.Skill = action("save").(Skill)
	pkg := req.Skill.BundleID
	if req.Skill.FileCount != 3 || req.Skill.ScriptCount != 1 || pkg == "" {
		t.Fatal(req.Skill)
	}
	req.Package = ""
	req.Skill.BundleID = "../../invalid"
	req.Skill = action("save").(Skill)
	if req.Skill.BundleID != pkg || len(req.Skill.Projects) != 1 {
		t.Fatal("lost server data")
	}
	if prompt, e := SkillPrompt(uid, space, []string{req.Skill.ID}); e != nil || strings.Contains(prompt, "hidden-marker") || !strings.Contains(prompt, "skill=1") {
		t.Fatal(prompt, e)
	}
	if _, e := ManageSkills(uid, space+1, "skill_files", req); e == nil {
		t.Fatal("foreign space")
	}
	req.Path = "docs/file.md"
	first := action("read").(map[string]any)
	req.Offset = first["next"].(int)
	second := action("read").(map[string]any)
	if first["content"].(string)+second["content"].(string) != strings.Repeat("测试", 6000) {
		t.Fatal("UTF8 pagination")
	}
	req.Run.Script = "a.js"
	if _, e := ManageSkills(uid, space, "skill_run", req); e == nil {
		t.Fatal("allow_run was not required")
	}
	req.Skill.AllowRun = true
	req.Skill = action("save").(Skill)
	old := SkillStorage
	store := &fakeSkillsStore{files: map[string][]byte{}}
	SkillStorage = store
	defer func() { SkillStorage = old }()
	socket, e := net.Listen("unix", filepath.Join(dir, ".skills.sock"))
	if e != nil {
		t.Fatal(e)
	}
	defer socket.Close()
	go func() {
		conn, err := socket.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		var packet map[string]any
		if json.NewDecoder(conn).Decode(&packet) != nil || packet["script"] != "a.js" || packet["root"] != "bundle/" {
			return
		}
		json.NewEncoder(conn).Encode(map[string]any{"exit_code": 0, "stdout": "OK", "files": []skillBlob{{Name: "design.zip", Data: []byte("PK-binary")}}})
	}()
	r := action("run").(*SkillResult)
	if r.Exit != 0 || len(r.Files) != 1 || len(action("runs").([]SkillResult)) != 1 {
		t.Fatal(r)
	}
	ctx := context.Background()
	if _, _, e := DownloadSkill(ctx, uid+1, space, req.Skill.ID, r.ID, "design.zip"); e == nil {
		t.Fatal("foreign download")
	}
	if b, _, e := DownloadSkill(ctx, uid, space, req.Skill.ID, r.ID, "design.zip"); e != nil || string(b) != "PK-binary" {
		t.Fatal(e, string(b))
	}
	for _, invalid := range []SkillInput{
		{Name: "../x", Text: "bad"}, {Name: "x", Run: r.ID, File: "bad.zip"}, {Name: "work", Run: r.ID},
		{Name: "x", Run: r.ID, File: "design.zip", Text: "bad"}, {Name: "x", Base64: "not valid"},
		{Name: "x", Unpack: true, Text: "text"}, {Name: "x", File: "design.zip"},
	} {
		req.Run.Inputs = []SkillInput{invalid}
		if _, e := ManageSkills(uid, space, "skill_run", req); e == nil {
			t.Fatal("invalid input accepted", invalid)
		}
	}
	req.Run.Inputs = []SkillInput{
		{Name: "work", Run: r.ID, File: "design.zip", Unpack: true},
		{Name: "test.bin", Base64: "AAEC"},
	}
	go func() {
		conn, err := socket.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		var packet struct{ Inputs []skillBlob }
		if json.NewDecoder(conn).Decode(&packet) != nil || len(packet.Inputs) != 2 {
			return
		}
		first, second := packet.Inputs[0], packet.Inputs[1]
		if first.Name != "work" || !first.Unpack || string(first.Data) != "PK-binary" || !bytes.Equal(second.Data, []byte{0, 1, 2}) {
			return
		}
		json.NewEncoder(conn).Encode(map[string]any{"exit_code": 0, "stdout": "chained"})
	}()
	secondRun := action("run").(*SkillResult)
	if secondRun.Out != "chained" || len(action("runs").([]SkillResult)) != 2 {
		t.Fatal("missing artifact transfer", secondRun)
	}
	// Editing an existing skill does not implicitly authorize a replacement package.
	req.Skill = Skill{ID: req.Skill.ID, Name: "replaced", Body: "updated"}
	req.Package = bundled("SKILL.md", "updated", "new.py", "print(1)")
	req.Skill = action("save").(Skill)
	if req.Skill.AllowRun || req.Skill.BundleID == pkg || len(req.Skill.Projects) != 1 {
		t.Fatal("replacement metadata", req.Skill)
	}
	if _, e := os.Stat(filepath.Join(directory(uid, space), pkg+".skillpkg")); !os.IsNotExist(e) {
		t.Fatal("old package not removed")
	}
	pkg = req.Skill.BundleID
	action("delete")
	if len(store.files) != 0 {
		t.Fatal("orphan")
	}
	if _, e := os.Stat(filepath.Join(directory(uid, space), pkg+".skillpkg")); !os.IsNotExist(e) {
		t.Fatal("package not deleted")
	}
}
