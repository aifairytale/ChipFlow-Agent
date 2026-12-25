package externalagents

import (
	"context"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestEPRJ3ScopeAndSnapshots(t *testing.T) {
	dir, req := desktopFixture(t)
	stored, e := ManageSkills(10, 20, "skill_save", req)
	if e != nil {
		t.Fatal(e)
	}
	s := stored.(Skill)
	ctx := WithEPRJ3Scope(context.Background(), 10, 20)
	if _, e = InvokeEPRJ3(ctx, "10", "project_init", nil); e == nil {
		t.Fatal("ordinary script approval is insufficient")
	}
	cfg := desktopConfig{User: "10", Space: "20", Rules: map[string]localRule{s.Digest: {Name: "easyeda-eprj3", EPRJ3: true}}}
	raw, _ := json.Marshal(cfg)
	if e = os.WriteFile(filepath.Join(dir, ".desktop.json"), raw, 0600); e != nil {
		t.Fatal(e)
	}
	for _, c := range []context.Context{context.Background(), WithEPRJ3Scope(ctx, 10, 21), WithEPRJ3Scope(ctx, 11, 20)} {
		if _, e := InvokeEPRJ3(c, "10", "project_init", nil); e == nil {
			t.Fatal("wrong execution scope")
		}
	}
	old := SkillStorage
	SkillStorage = &fakeSkillsStore{files: map[string][]byte{}}
	defer func() { SkillStorage = old }()
	textReport := strings.Repeat("原理图", 1000)
	l, e := net.Listen("unix", filepath.Join(dir, ".skills.sock"))
	if e != nil {
		t.Fatal(e)
	}
	defer l.Close()
	go func() {
		for _, name := range []string{"project_init", "project_validate"} {
			c, e := l.Accept()
			if e != nil {
				return
			}
			var packet struct {
				Operation, User, Space, Tool, Root string
				Snapshot                           []byte
			}
			e = json.NewDecoder(c).Decode(&packet)
			if e != nil || packet.Operation != "eprj3" || packet.User != "10" || packet.Space != "20" || packet.Tool != name || packet.Root != "demo/" {
				t.Error("bad dispatcher request", packet, e)
				c.Close()
				return
			}
			result := map[string]any{"exit_code": 0, "status": "ok"}
			if name == "project_init" {
				result["files"] = []skillBlob{{Name: "project.zip", Data: []byte("PK-project")}, {Name: "report.json", Data: []byte(textReport)}}
			} else {
				if string(packet.Snapshot) != "PK-project" {
					t.Error("snapshot not restored")
				}
				result["status"] = "failed_check"
				result["exit_code"] = 1
			}
			json.NewEncoder(c).Encode(result)
			c.Close()
		}
	}()
	call := func(name, project string) map[string]any {
		out, e := InvokeEPRJ3(ctx, "10", name, map[string]any{"project": project})
		if e != nil {
			t.Fatal(e)
		}
		var reply map[string]any
		if e = json.Unmarshal([]byte(out), &reply); e != nil {
			t.Fatal(e)
		}
		return reply
	}
	created := call("project_init", "")
	id := created["project"].(string)
	if !validID.MatchString(id) || created["ok"] != true {
		t.Fatal(created)
	}
	if _, e := InvokeEPRJ3(ctx, "10", "project_validate", map[string]any{"project": "../x"}); e == nil {
		t.Fatal("invalid snapshot")
	}
	req.Skill.Name = "easyeda-eprj3-copy"
	if _, err := ManageSkills(10, 20, "skill_save", req); err != nil {
		t.Fatal(err)
	}
	owner, err := eprj3Skill(directory(10, 20), map[string]any{"project": id})
	if err != nil || owner.ID != s.ID {
		t.Fatal("lost snapshot owner", err)
	}
	var joined strings.Builder
	for offset := 0; ; {
		reply, err := InvokeEPRJ3(ctx, "10", "artifact_read", map[string]any{"file": "report.json", "run": id, "offset": offset})
		if err != nil {
			t.Fatal(err)
		}
		var page struct {
			Next   int
			Result string
			OK     bool
		}
		if json.Unmarshal([]byte(reply), &page) != nil || !page.OK || len(page.Result) > 8192 {
			t.Fatal("invalid artifact page")
		}
		joined.WriteString(page.Result)
		if page.Next == 0 {
			break
		}
		if page.Next <= offset || page.Next != joined.Len() {
			t.Fatal("invalid next", page.Next)
		}
		offset = page.Next
	}
	if joined.String() != textReport {
		t.Fatal("report text lost between pages")
	}
	for _, bad := range []map[string]any{
		{"file": "../report.json", "run": id}, {"file": "project.zip", "run": id}, {"file": "report.json", "run": id, "offset": 1},
		{"file": "report.json", "run": id, "offset": -1}, {"file": "report.json", "run": id, "offset": 1.5}, {"file": "design.json", "run": id},
	} {
		if _, e := InvokeEPRJ3(ctx, "10", "artifact_read", bad); e == nil {
			t.Fatal("unsafe or missing text file", bad)
		}
	}
	checked := call("project_validate", id)
	if checked["project"] != id || checked["status"] != "failed_check" || checked["ok"] != false {
		t.Fatal(checked)
	}
	if _, _, e := DownloadSkill(ctx, 10, 21, s.ID, id, "project.zip"); e == nil {
		t.Fatal("foreign space download")
	}
}
