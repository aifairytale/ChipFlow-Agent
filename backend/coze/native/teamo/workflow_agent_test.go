package llm

import (
	"context"
	"errors"
	"io"
	"net/http"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/cloudwego/eino/components/tool"
	"github.com/cloudwego/eino/components/tool/utils"
	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/flow/agent/react"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/api/model/app/developer_api"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr"
	"github.com/coze-dev/coze-studio/backend/bizpkg/llm/modelbuilder"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
)

// Exercise the real workflow wrapper, ReAct routing, tool and final conversion.
// This transport is installed for this non-parallel test only and never dials.
type teamoAgentFixture struct{ turns atomic.Int32 }

func (f *teamoAgentFixture) RoundTrip(req *http.Request) (*http.Response, error) {
	defer req.Body.Close()
	raw, err := io.ReadAll(req.Body)
	if err != nil {
		return nil, err
	}
	body := string(raw)
	if req.URL.String() != "https://api.teamorouter.com/v1/messages" || req.Header.Get("x-api-key") != "mock-only" || !strings.Contains(body, `"stream":true`) || !strings.Contains(body, `"cache_control"`) || !strings.Contains(body, `"type":"json_schema"`) || !strings.Contains(body, `"name":"fixture_lookup"`) || !strings.Contains(body, `"effort":"high"`) {
		return nil, errors.New("workflow options not present in Messages")
	}
	events := `data: {"type":"message_start","message":{"usage":{"input_tokens":4}}}
`
	switch f.turns.Add(1) {
	case 1:
		events += `data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":"signed"}}
data: {"type":"content_block_stop","index":0}
data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":"Checking"}}
data: {"type":"content_block_stop","index":1}
data: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","name":"fixture_lookup","id":"case1","input":{"label":"P1"}}}
data: {"type":"content_block_stop","index":2}
data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":20}}
`
	case 2:
		for _, required := range []string{`"signature":"signed"`, `"type":"tool_result"`, `"tool_use_id":"case1"`, "573"} {
			if !strings.Contains(body, required) {
				return nil, errors.New("missing signed continuation or tool result")
			}
		}
		events += `data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"{\"label\":\"P1\",\"code\":573}"}}
data: {"type":"content_block_stop","index":0}
data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":10}}
`
	default:
		return nil, errors.New("unexpected additional turn")
	}
	events += "data: {\"type\":\"message_stop\"}\n"
	return &http.Response{StatusCode: 200, Header: http.Header{"Content-Type": {"text/event-stream"}}, Body: io.NopCloser(strings.NewReader(events))}, nil
}

func TestTeamoClaudeWorkflowAgent(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	fake := &teamoAgentFixture{}
	prev := http.DefaultTransport
	http.DefaultTransport = fake
	defer func() { http.DefaultTransport = prev }()
	cfg := &config.Model{Provider: &config.ModelProvider{ModelClass: developer_api.ModelClass_Claude}, Connection: &config.Connection{BaseConnInfo: &config.BaseConnectionInfo{
		Model: "claude-opus-5-6", BaseURL: "https://api.teamorouter.com", APIKey: "mock-only",
	}}}
	builder, err := modelbuilder.NewModelBuilder(cfg.Provider.ModelClass, cfg)
	if err != nil {
		t.Fatal(err)
	}
	fields := map[string]*vo.TypeInfo{"label": {Type: vo.DataTypeString}, "code": {Type: vo.DataTypeInteger}}
	params := (&vo.LLMParams{TeamoOptions: `{"model":"claude-opus-5-6","cache":true,"effort":"high"}`, ResponseFormat: vo.ResponseFormatJSON}).ToModelBuilderLLMParams()
	params.TeamoSchema = func() (string, error) { return teamoOutputSchema(fields) }
	m, err := builder.Build(ctx, params)
	if err != nil {
		t.Fatal(err)
	}
	var invoked atomic.Int32
	type query struct {
		Label string `json:"label"`
	}
	lookup, err := utils.InferTool("fixture_lookup", "Return the test code", func(ctx context.Context, q query) (string, error) {
		if q.Label != "P1" {
			return "", errors.New("unexpected label")
		}
		invoked.Add(1)
		return "573", nil
	})
	if err != nil {
		t.Fatal(err)
	}
	agent, err := react.NewAgent(ctx, &react.AgentConfig{ToolCallingModel: NewModel(m, &modelmgr.Model{Model: cfg}), ToolsConfig: compose.ToolsNodeConfig{Tools: []tool.BaseTool{lookup}}})
	if err != nil {
		t.Fatal(err)
	}
	stream, err := agent.Stream(ctx, []*schema.Message{schema.SystemMessage("fixture"), schema.UserMessage("Look up P1.")})
	if err != nil {
		t.Fatal(err)
	}
	defer stream.Close()
	var answer strings.Builder
	for {
		part, err := stream.Recv()
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
		answer.WriteString(part.Content)
	}
	out, err := jsonParse(ctx, answer.String(), fields)
	if err != nil || out["label"] != "P1" || out["code"] != int64(573) || fake.turns.Load() != 2 || invoked.Load() != 1 {
		t.Fatalf("unexpected ReAct result: %v %v", out, err)
	}
}
