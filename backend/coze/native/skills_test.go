package externalagents

import (
	"archive/zip"
	"bytes"
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestSkillLifecycle(t *testing.T) {
	t.Setenv("CHIPFLOW_AGENT_DIR", t.TempDir())
	key := filepath.Join(t.TempDir(), "key")
	os.WriteFile(key, make([]byte, 32), 0600)
	t.Setenv("CHIPFLOW_AGENT_KEY_FILE", key)
	for _, name := range []string{"demo/SKILL.md", "../SKILL.md"} {
		var b bytes.Buffer
		w := zip.NewWriter(&b)
		f, _ := w.Create(name)
		f.Write([]byte("---\nname: demo\ndescription: test\n---\nmarker"))
		w.Close()
		s, e := inspectSkill(base64.StdEncoding.EncodeToString(b.Bytes()))
		if name[0] == '.' {
			if e == nil {
				t.Fatal("traversal")
			}
			continue
		}
		if e != nil {
			t.Fatal(e)
		}
		req := SkillRequest{Skill: s, Project: "123"}
		for _, op := range []string{"skill_save", "skill_detach", "skill_attach", "skill_get", "skill_delete"} {
			v, e := ManageSkills(1, 2, op, req)
			if e != nil {
				t.Fatal(e)
			}
			if op == "skill_delete" {
				break
			}
			req.Skill = v.(Skill)
			ids := []string{req.Skill.ID}
			if (len(req.Skill.Projects) == 0) != (op == "skill_detach") {
				t.Fatal(op)
			}
			if p, e := SkillPrompt(1, 2, ids); e != nil || !strings.Contains(p, "marker") {
				t.Fatal(p, e)
			}
			if _, e := SkillPrompt(2, 2, ids); e == nil {
				t.Fatal("owner")
			}
		}
	}
}
