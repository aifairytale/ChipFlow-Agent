package externalagents

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

type localRule struct {
	Name    string   `json:"name"`
	EPRJ3   bool     `json:"eprj3_plugin"`
	Scripts []string `json:"scripts"`
	EDA     bool     `json:"eda"`
}

type desktopConfig struct {
	CLI       []string             `json:"cli"`
	CLIReview bool                 `json:"cli_review"`
	User      string               `json:"user"`
	Space     string               `json:"space"`
	Rules     map[string]localRule `json:"rules"`
}

// The dispatcher publishes an index for the UI. The host independently verifies
// the caller, complete ZIP bytes and entry point on every execution.
func desktopRule(dir, digest string) (localRule, bool) {
	cfg, ok := desktopIndex(dir)
	if !ok {
		return localRule{}, false
	}
	rule, ok := cfg.Rules[digest]
	return rule, ok
}
func desktopIndex(dir string) (desktopConfig, bool) {
	var cfg desktopConfig
	data, err := os.ReadFile(filepath.Join(filepath.Dir(dir), ".desktop.json"))
	if err != nil || json.Unmarshal(data, &cfg) != nil || filepath.Base(dir) != cfg.User+"-"+cfg.Space {
		return desktopConfig{}, false
	}
	return cfg, true
}

func (s *Skill) localInfo(dir string) {
	s.NativeEntries = nil
	s.CLITools, s.CLIReview = nil, false
	if s.BundleID == "" {
		return
	}
	if s.Digest == "" {
		// Archives created before local execution had no fingerprint.
		if b, err := readBundle(dir, *s); err == nil {
			s.Digest = fmt.Sprintf("%x", sha256.Sum256(b.data))
		}
	}
	cfg, _ := desktopIndex(dir)
	if rule, ok := cfg.Rules[s.Digest]; ok {
		if s.NativeRun && s.Name == "easyeda-cli" && rule.Name == s.Name && rule.EDA && slices.Contains(rule.Scripts, "scripts/detect-easyeda-cli.ps1") {
			s.CLITools, s.CLIReview = cfg.CLI, cfg.CLIReview
		}
		s.NativeEntries = append(s.NativeEntries, rule.Scripts...)
		if rule.EDA {
			s.NativeEntries = append(s.NativeEntries, "lceda-pro")
		}
	}
}

func (s Skill) accepts(name string) bool {
	return slices.Contains(s.NativeEntries, name)
}

func localProbe(ctx context.Context, uid, space int64) (json.RawMessage, error) {
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	return Dispatch(ctx, map[string]string{"operation": "native_probe", "user": strconv.FormatInt(uid, 10), "space": strconv.FormatInt(space, 10)})
}

const LocalSkillsURI = "https://chipflow.local/a2a/platform-skills/v1"

type desktopSkill struct {
	Name        string `json:"name"`
	Body        string `json:"body"`
	Description string `json:"description"`
	Native      bool   `json:"native"`
	Archive     []byte `json:"archive,omitempty"`
	Root        string `json:"root,omitempty"`
}

type DesktopJob struct {
	User       string         `json:"user"`
	Space      string         `json:"space"`
	Skills     []desktopSkill `json:"skills"`
	Model      string         `json:"model,omitempty"`
	connection *dshConnection
}

// Each local A2A service authenticates the HTTP request, then consumes a
// one-time handle. No archive or Windows paths are sent to an A2A endpoint.
func PrepareDesktop(ctx context.Context, a Record, uid, space int64, ids []string) (*DesktopJob, error) {
	return PrepareDesktopWithPolicy(ctx, a, uid, space, ids, nil)
}

func PrepareDesktopWithPolicy(ctx context.Context, a Record, uid, space int64, ids []string, policy *DSHPermissions) (*DesktopJob, error) {
	root := os.Getenv("CHIPFLOW_AGENT_DIR")
	var config struct{ Origin, User, Space string }
	readMarker := func(name string) bool {
		data, e := os.ReadFile(filepath.Join(root, "."+name+"-local.json"))
		return e == nil && json.Unmarshal(data, &config) == nil && config.Origin != "" && config.Origin == a.Endpoint
	}
	dsh := readMarker("dsh")
	if dsh {
		if config.User != strconv.FormatInt(uid, 10) || config.Space != strconv.FormatInt(space, 10) {
			return nil, errors.New("DSH 当前未授权此用户或空间")
		}
	} else if a.Runtime == "dsh" {
		return nil, errors.New("请启动 Coze 专属 DSH 服务")
	} else if len(ids) == 0 || !readMarker("codex") {
		return nil, nil
	}
	if a.Token == "" || space <= 0 || uid <= 0 || len(ids) > 12 {
		return nil, errors.New("本机 Agent 技能授权无效")
	}
	asset, err := verify(ctx, a)
	if err != nil {
		return nil, err
	}
	if !asset.LocalSkills {
		return nil, errors.New("请先更新并启动本机 Agent 服务")
	}
	job := &DesktopJob{User: strconv.FormatInt(uid, 10), Space: strconv.FormatInt(space, 10), Skills: []desktopSkill{}}
	if dsh {
		if asset.Options == nil || len(asset.Options.Profiles) == 0 {
			return nil, errors.New("DSH 未声明可用的 Profile")
		}
		job.connection, err = activeDSHModel(ctx)
		if err != nil {
			return nil, err
		}
		job.Model = job.connection.model
	}
	total := 0
	dir := directory(uid, space)
	for _, id := range ids {
		s, err := readSkill(dir, id)
		if err != nil {
			return nil, err
		}
		item := desktopSkill{Name: s.Name, Description: s.Description, Body: s.Body, Native: s.NativeRun}
		// Documentation-only tasks do not need a Windows script grant.
		if dsh && policy != nil && policy.Allow != nil && (policy.Sandbox == "read-only" || !policy.SkillScripts && !policy.NativeRun) {
			item.Native = false
		}
		if item.Native && len(s.NativeEntries) == 0 {
			return nil, fmt.Errorf("技能 %s 的本机授权不可用", s.Name)
		}
		if s.BundleID != "" {
			b, err := readBundle(dir, s)
			if err != nil {
				return nil, err
			}
			total += len(b.data)
			if total > 40<<20 {
				return nil, errors.New("单次绑定的技能压缩包合计超过 40 MB")
			}
			item.Archive, item.Root = b.data, b.root
		}
		job.Skills = append(job.Skills, item)
	}
	return job, nil
}

func (job *DesktopJob) ticket() (string, func(), error) {
	id := ID()
	runtime := "codex"
	if job.connection != nil {
		runtime = "dsh"
	}
	dir := filepath.Join(os.Getenv("CHIPFLOW_AGENT_DIR"), "."+runtime+"-jobs")
	if err := os.MkdirAll(dir, 0700); err != nil {
		return "", nil, err
	}
	path := filepath.Join(dir, id+".json")
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return "", nil, err
	}
	cleanup := func() { _ = os.Remove(path) }
	err = json.NewEncoder(f).Encode(job)
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		cleanup()
		return "", nil, err
	}
	if job.connection != nil {
		stop, err := job.connection.serve(dir, id)
		if err != nil {
			cleanup()
			return "", nil, err
		}
		return id, func() { stop(); cleanup() }, nil
	}
	return id, cleanup, nil
}

func (s Skill) nativeDescription() string {
	if len(s.NativeEntries) == 0 {
		return "本机授权不可用"
	}
	return "Windows 本机运行，可用入口 " + strings.Join(s.NativeEntries, ", ")
}
