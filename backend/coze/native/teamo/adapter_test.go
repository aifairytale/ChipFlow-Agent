package modelbuilder

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"testing"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
)

const teamoGPT = "gpt-6.3-astra"
const teamoClaude = "claude-opus-5-6"
const teamoFixtureImage = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
const teamoFixtureShape = `{"type":"object","properties":{"label":{"type":"string"},"results":{"type":"array","items":{"type":"object","properties":{"qty":{"type":"integer"}}}}}}`

type teamoRT func(*http.Request) (*http.Response, error)

func (f teamoRT) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func teamoFixture(t *testing.T, name, option, shape string) *teamoModel {
	t.Helper()
	p := &LLMParams{TeamoOptions: option}
	if shape != "" {
		p.TeamoSchema = func() (string, error) { return shape, nil }
	}
	m, err := (&teamoBuilder{name: name, limit: 128000, key: "fixture"}).Build(context.Background(), p)
	if err != nil {
		t.Fatal(err)
	}
	return m.(*teamoModel)
}
func teamoWire(t *testing.T, m *teamoModel, status int, answer string) *teamoObject {
	t.Helper()
	var body teamoObject
	m.client.Transport = teamoRT(func(r *http.Request) (*http.Response, error) {
		if r.Method != "POST" || r.Header.Get("Content-Type") != "application/json" {
			t.Fatal("invalid transport")
		}
		if m.claude {
			if r.URL.String() != teamoAPI+"messages" || r.Header.Get("x-api-key") != "fixture" || r.Header.Get("anthropic-version") != "2023-06-01" || r.Header.Get("Authorization") != "" {
				t.Fatal("Messages headers")
			}
		} else if r.URL.String() != teamoAPI+"responses" || r.Header.Get("Authorization") != "Bearer fixture" || r.Header.Get("x-api-key") != "" {
			t.Fatal("Responses headers")
		}
		defer r.Body.Close()
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Fatal(err)
		}
		typ := "application/json"
		if strings.HasPrefix(answer, "data:") {
			typ = "text/event-stream; charset=utf-8"
		}
		return &http.Response{StatusCode: status, Header: http.Header{"Content-Type": {typ}}, Body: io.NopCloser(strings.NewReader(answer))}, nil
	})
	return &body
}
func teamoInput() []*schema.Message {
	return []*schema.Message{schema.SystemMessage("stable"), schema.SystemMessage("instructions"), {Role: schema.User, MultiContent: []schema.ChatMessagePart{
		{Type: schema.ChatMessagePartTypeText, Text: "Look up this part"},
		{Type: schema.ChatMessagePartTypeImageURL, ImageURL: &schema.ChatMessageImageURL{URL: teamoFixtureImage}},
	}}}
}
func teamoTools() []*schema.ToolInfo {
	return []*schema.ToolInfo{{Name: "parts.lookup", Desc: "Look up a component", ParamsOneOf: schema.NewParamsOneOfByParams(map[string]*schema.ParameterInfo{
		"part": {Type: schema.String, Required: true}, "optional": {Type: schema.Boolean},
	})}}
}
func teamoBodyItem(o teamoObject, k string, i int) teamoObject { return o[k].([]any)[i].(teamoObject) }
func teamoStreamed(t *testing.T, m model.ToolCallingChatModel, in []*schema.Message) *schema.Message {
	t.Helper()
	s, err := m.Stream(context.Background(), in)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	var messages []*schema.Message
	for {
		msg, err := s.Recv()
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
		messages = append(messages, msg)
	}
	out, err := schema.ConcatMessages(messages)
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func TestTeamoResponses(t *testing.T) {
	m := teamoFixture(t, teamoGPT, `{"model":"gpt-6.3-astra","effort":"xhigh","serial":true,"detail":"low","fast":true,"max_tokens":1024}`, teamoFixtureShape)
	bound, err := m.WithTools(teamoTools())
	if err != nil || len(m.tools) != 0 {
		t.Fatal("tools not isolated")
	}
	in := teamoInput()
	captured := teamoWire(t, m, 200, `data: {"type":"response.output_text.delta","delta":"Looking"}
data: {"type":"response.completed","response":{"status":"completed","output":[{"type":"reasoning","encrypted_content":"opaque","summary":[]},{"type":"message","content":[{"type":"output_text","text":"Looking"}]},{"type":"function_call","call_id":"fc1","name":"coze_tool_0","arguments":"{\"part\":\"C1\"}"}],"usage":{"input_tokens":66,"output_tokens":21,"input_tokens_details":{"cached_tokens":32},"output_tokens_details":{"reasoning_tokens":8}}}}
`)
	reply := teamoStreamed(t, bound, in)
	q := *captured
	tool := teamoBodyItem(q, "tools", 0)
	img := teamoBodyItem(teamoBodyItem(q, "input", 0), "content", 1)
	format := teamoMap(teamoMap(q, "text"), "format")
	shape := teamoMap(format, "schema")
	child := teamoMap(teamoMap(teamoMap(shape, "properties"), "results"), "items")
	if q["temperature"] != nil || q["instructions"] != "stable\ninstructions" || q["store"] != false || q["stream"] != true || q["service_tier"] != "fast" || q["parallel_tool_calls"] != false || q["max_output_tokens"] != 1024.0 || teamoMap(q, "reasoning")["effort"] != "xhigh" || img["type"] != "input_image" || img["detail"] != "low" || img["image_url"] != teamoFixtureImage {
		t.Fatal("invalid Responses parameters")
	}
	if tool["type"] != "function" || tool["strict"] != false || len(teamoArray(teamoMap(tool, "parameters"), "required")) != 1 || format["strict"] != true || shape["additionalProperties"] != false || child["additionalProperties"] != false || len(teamoArray(child, "required")) != 1 || len(teamoArray(shape, "required")) != 2 {
		t.Fatal("invalid schema or optional tool arguments")
	}
	if reply.Content != "Looking" || len(reply.ToolCalls) != 1 || reply.ToolCalls[0].Function.Name != "parts.lookup" || reply.ResponseMeta.Usage.TotalTokens != 87 || reply.ResponseMeta.Usage.PromptTokenDetails.CachedTokens != 32 || reply.Extra["reasoning_tokens"] != 8 {
		t.Fatal("wrong tool response or token accounting")
	}
	captured = teamoWire(t, m, 200, `{"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"{\"label\":\"C1\",\"results\":[{\"qty\":2}]}"}]}]}`)
	out, err := bound.Generate(context.Background(), append(in, reply, schema.ToolMessage("2", "fc1")))
	if err != nil || !strings.Contains(out.Content, "C1") {
		t.Fatalf("structured result: %v", err)
	}
	q = *captured
	if teamoBodyItem(q, "input", 1)["encrypted_content"] != "opaque" || teamoBodyItem(q, "input", 3)["name"] != "coze_tool_0" || teamoBodyItem(q, "input", 4)["call_id"] != "fc1" || teamoBodyItem(q, "input", 4)["output"] != "2" {
		t.Fatal("missing function call history")
	}
}

func TestTeamoMessages(t *testing.T) {
	m := teamoFixture(t, teamoClaude, `{"model":"claude-opus-5-6","effort":"max","cache":true}`, `{"type":"object","properties":{"answer":{"type":"string"}}}`)
	bound, err := m.WithTools(teamoTools())
	if err != nil {
		t.Fatal(err)
	}
	in := teamoInput()
	captured := teamoWire(t, m, 200, `data: {"type":"message_start","message":{"usage":{"input_tokens":10,"cache_read_input_tokens":300,"cache_creation_input_tokens":22}}}
data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":""}}
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"hidden"}}
data: {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"signed"}}
data: {"type":"content_block_stop","index":0}
data: {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","id":"t1","name":"coze_tool_0","input":{}}}
data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{\"part\":"}}
data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"\"A\"}"}}
data: {"type":"content_block_stop","index":1}
data: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"t2","name":"coze_tool_0","input":{"part":"B"}}}
data: {"type":"content_block_stop","index":2}
data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":12}}
data: {"type":"message_stop"}
`)
	reply := teamoStreamed(t, bound, in)
	q := *captured
	cfg := teamoMap(q, "output_config")
	img := teamoMap(teamoBodyItem(teamoBodyItem(q, "messages", 0), "content", 1), "source")
	if q["max_tokens"] != 4096.0 || q["thinking"] != nil || q["temperature"] != nil || q["service_tier"] != nil || cfg["effort"] != "max" || teamoMap(cfg, "format")["type"] != "json_schema" || img["type"] != "base64" || img["media_type"] != "image/png" || teamoBodyItem(q, "tools", 0)["input_schema"] == nil || teamoBodyItem(q, "system", 0)["cache_control"] != nil || teamoMap(teamoBodyItem(q, "system", 1), "cache_control")["type"] != "ephemeral" {
		t.Fatal("invalid Messages request")
	}
	if reply.Content != "" || reply.ReasoningContent != "" || len(reply.ToolCalls) != 2 || reply.ToolCalls[0].Function.Arguments != `{"part":"A"}` || reply.ResponseMeta.Usage.TotalTokens != 344 || reply.ResponseMeta.Usage.PromptTokenDetails.CachedTokens != 300 {
		t.Fatal("invalid streamed Claude response")
	}
	captured = teamoWire(t, m, 200, `{"content":[{"type":"text","text":"{\"answer\":\"done\"}"}],"stop_reason":"end_turn"}`)
	out, err := bound.Generate(context.Background(), append(in, reply, schema.ToolMessage("A", "t1"), schema.ToolMessage("B", "t2")))
	if err != nil || out.Content != "done" {
		t.Fatalf("single-field JSON: %v", err)
	}
	q = *captured
	assistant := teamoBodyItem(q, "messages", 1)
	results := teamoBodyItem(q, "messages", 2)
	if len(teamoArray(q, "messages")) != 3 || teamoBodyItem(assistant, "content", 0)["signature"] != "signed" || teamoBodyItem(assistant, "content", 1)["id"] != "t1" || results["role"] != "user" || teamoBodyItem(results, "content", 1)["tool_use_id"] != "t2" {
		t.Fatal("Claude parallel tool results and signed continuation must survive one turn")
	}
}
