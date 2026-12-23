// Package externalagent implements a local task/artifact agent for Coze Studio.
package externalagent

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/canvas/convert"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/nodes"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/schema"
)

// Studio 0.5.1 web only knows a fixed set of form types. Recognize this
// explicit header at graph compilation; the Python fallback never calls an agent.
const Header = "# chipflow.external-agent/v1"

func IsAgent(n *vo.Node) bool {
	return n.Data != nil && n.Data.Inputs != nil && n.Data.Inputs.CodeRunner != nil &&
		strings.TrimSpace(strings.SplitN(n.Data.Inputs.Code, "\n", 2)[0]) == Header
}

type Config struct{}

func (c *Config) Adapt(_ context.Context, n *vo.Node, _ ...nodes.AdaptOption) (*schema.NodeSchema, error) {
	ns := &schema.NodeSchema{Key: vo.NodeKey(n.ID), Type: entity.NodeTypeExternalAgent, Name: n.Data.Meta.Title, Configs: c}
	if err := convert.SetInputsForNodeSchema(n, ns); err != nil {
		return nil, err
	}
	if err := convert.SetOutputTypesForNodeSchema(n, ns); err != nil {
		return nil, err
	}
	return ns, nil
}
func (*Config) Build(_ context.Context, _ *schema.NodeSchema, _ ...schema.BuildOption) (any, error) {
	return &Runner{dir: os.Getenv("CHIPFLOW_TASK_DIR"), timeout: 1200 * time.Second, requireBridge: true}, nil
}

type Runner struct {
	dir           string
	timeout       time.Duration
	requireBridge bool
}
type envelope struct {
	Version  int            `json:"version"`
	ID       string         `json:"id"`
	Input    map[string]any `json:"input,omitempty"`
	Expires  int64          `json:"expires_at,omitempty"`
	Status   string         `json:"status,omitempty"`
	Artifact string         `json:"artifact,omitempty"`
}

func (r *Runner) Invoke(ctx context.Context, in map[string]any) (map[string]any, error) {
	if r.dir == "" {
		return nil, errors.New("CHIPFLOW_TASK_DIR missing")
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if r.requireBridge {
		info, err := os.Stat(filepath.Join(r.dir, "bridge.ready"))
		if err != nil || time.Since(info.ModTime()) > time.Minute {
			return nil, errors.New("ChipFlow bridge offline: start backend/start-bridge.ps1")
		}
	}
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		return nil, err
	}
	id := hex.EncodeToString(b)
	base := filepath.Join(r.dir, id)
	msg, err := json.Marshal(envelope{Version: 1, ID: id, Expires: time.Now().Add(r.timeout).Unix(), Input: in})
	if err != nil || len(msg) > 128*1024 {
		return nil, errors.New("invalid or oversized agent input")
	}
	if err = os.WriteFile(base+".tmp", msg, 0600); err != nil {
		return nil, err
	}
	if err = os.Rename(base+".tmp", base+".task"); err != nil {
		os.Remove(base + ".tmp")
		return nil, err
	}
	wait, cancel := context.WithTimeout(ctx, r.timeout)
	defer cancel()
	tick := time.NewTicker(450 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case <-wait.Done():
			_ = os.WriteFile(base+".cancel", nil, 0600)
			return nil, fmt.Errorf("agent task %s: %w", id, wait.Err())
		case <-tick.C:
			f, err := os.Open(base + ".result")
			if errors.Is(err, os.ErrNotExist) {
				continue
			}
			if err != nil {
				return nil, err
			}
			data, err := io.ReadAll(io.LimitReader(f, 512*1024+1))
			f.Close()
			var result envelope
			if err != nil || len(data) > 512*1024 || json.Unmarshal(data, &result) != nil || result.Version != 1 || result.ID != id || !json.Valid([]byte(result.Artifact)) {
				return nil, errors.New("invalid agent response")
			}
			switch result.Status {
			case "completed", "failed", "input-required":
			default:
				return nil, errors.New("unknown agent state")
			}
			_ = os.Remove(base + ".result")
			return map[string]any{"task_id": id, "state": result.Status, "artifact": result.Artifact}, nil
		}
	}
}
