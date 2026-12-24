package externalagent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strconv"
	"strings"

	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/execute"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/schema"
)

const historyOutput = "session_history"

type topology struct {
	before map[string]map[string]bool
	loop   map[string]bool
}

// Use the graph, never wall time, to decide which branch writes are visible.
// Connections include control edges without data references.
func newTopology(ws *schema.WorkflowSchema) *topology {
	t := &topology{before: map[string]map[string]bool{}, loop: map[string]bool{}}
	if ws == nil {
		return t
	}
	deps := map[string][]string{}
	for _, n := range ws.Nodes {
		if n.Type == entity.NodeTypeLoop {
			t.loop[string(n.Key)] = true
		}
	}
	for _, e := range ws.Connections {
		a, b := string(e.FromNode), string(e.ToNode)
		if a != "" && b != "" && a != b {
			deps[b] = append(deps[b], a)
		}
	}
	var visit func(string) map[string]bool
	visit = func(k string) map[string]bool {
		if v, ok := t.before[k]; ok {
			return v
		}
		v := map[string]bool{}
		t.before[k] = v
		for _, p := range deps[k] {
			v[p] = true
			for a := range visit(p) {
				v[a] = true
			}
		}
		return v
	}
	for k := range deps {
		visit(k)
	}
	return t
}
func pathIndex(k string) (int, bool) {
	s, ok := strings.CutPrefix(k, execute.InterruptEventIndexPrefix)
	if !ok {
		return 0, false
	}
	i, e := strconv.Atoi(s)
	return i, e == nil
}
func (t *topology) order(path []string) string {
	var order strings.Builder
	for _, k := range path {
		if i, ok := pathIndex(k); ok {
			fmt.Fprintf(&order, "#%012d/", i)
		} else {
			fmt.Fprintf(&order, "%08d:%q/", len(t.before[k]), k)
		}
	}
	return order.String()
}
func (t *topology) visible(prev, path []string) bool {
	for i := 0; i < len(path) && i < len(prev); i++ {
		if path[i] == prev[i] {
			continue
		}
		if ix, ok := pathIndex(path[i]); ok {
			j, other := pathIndex(prev[i])
			return other && i > 0 && t.loop[path[i-1]] && j < ix
		}
		return t.before[path[i]][prev[i]]
	}
	return false
}
func (r *Runner) configure(c *Config, ns *schema.NodeSchema, ws *schema.WorkflowSchema) error {
	if c.Settings == nil {
		return nil
	}
	s := *c.Settings
	switch s.Mode {
	case "", "independent":
		if s.ExportHistory {
			return errors.New("独立会话不提供历史变量")
		}
	case "workflow", "persistent":
		if s.History == 0 {
			s.History = 10
		}
		if s.History < 1 || s.History > externalagents.MaxSessionTurns {
			return errors.New("历史轮数应为 1 到 40")
		}
		if s.GroupInput != "" && s.Group != "" {
			return errors.New("会话标识只能使用固定值或输入变量之一")
		}
		if s.ExportHistory {
			if h := ns.OutputTypes[historyOutput]; h == nil || h.Type != vo.DataTypeString {
				return errors.New("会话历史输出需要 String 类型的 session_history 变量")
			}
			r.fields = make(map[string]*vo.TypeInfo)
			for k, v := range ns.OutputTypes {
				if k != historyOutput {
					r.fields[k] = v
				}
			}
		}
		r.topology = newTopology(ws)
	default:
		return errors.New("请选择一种有效会话模式")
	}
	if s.ToolLimit != nil && (*s.ToolLimit < 0 || *s.ToolLimit > 12) {
		return errors.New("工具调用上限应为 0 到 12")
	}
	if s.Effort != "" && s.Model == "" && s.Profile == "" {
		return errors.New("指定思考强度前请选择模型")
	}
	r.settings = s
	return nil
}

func (r *Runner) openSession(x *execute.Context, in map[string]any) (*externalagents.SessionSnapshot, error) {
	s := r.settings
	if s.Mode == "" || s.Mode == "independent" {
		return nil, nil
	}
	if x.AppVarStore == nil || x.NodeCtx == nil || len(x.NodePath) == 0 {
		return nil, errors.New("缺少工作流会话上下文")
	}
	group := strings.TrimSpace(s.Group)
	if s.GroupInput != "" {
		if slices.Contains(r.images, s.GroupInput) {
			return nil, errors.New("会话标识不能使用图片输入")
		}
		switch v := in[s.GroupInput].(type) {
		case string, int, int64, float64, json.Number:
			group = strings.TrimSpace(fmt.Sprint(v))
		default:
			return nil, errors.New("会话标识需要字符串或数字输入变量")
		}
		if group == "" {
			return nil, errors.New("会话标识变量不能为空")
		}
	}
	scope := externalagents.SessionScope{Owner: x.ExeCfg.Operator, Space: x.RootWorkflowBasic.SpaceID,
		Workflow: x.RootWorkflowBasic.ID, Connector: x.ExeCfg.ConnectorID, EndUser: x.ExeCfg.ConnectorUID,
		Agent: r.resource, Mode: s.Mode, Group: group}
	if x.ExeCfg.ConversationID != nil {
		scope.Conversation = *x.ExeCfg.ConversationID
	}
	if x.ExeCfg.SectionID != nil {
		scope.Section = *x.ExeCfg.SectionID
	}
	return x.AppVarStore.AgentSessions.Open(scope, s.History, func(other []string) bool { return r.topology.visible(other, x.NodePath) })
}

func (r *Runner) finish(ctx context.Context, x *execute.Context, s *externalagents.SessionSnapshot, user string, result map[string]any) (map[string]any, error) {
	out, e := r.output(result)
	if e != nil || s == nil {
		return out, e
	}
	history, e := s.Record(ctx, x.NodePath, r.topology.order(x.NodePath), x.NodeName, user, out)
	if e != nil {
		return nil, e
	}
	if r.settings.ExportHistory {
		out[historyOutput] = history
	}
	return out, nil
}
