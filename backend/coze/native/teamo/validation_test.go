package modelbuilder

import (
	"context"
	"strings"
	"testing"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
)

func TestTeamoOptions(t *testing.T) {
	for _, tc := range []struct{ name, raw string }{
		{teamoGPT, `{"model":"gpt-6.3-astra","max_tokens":15}`},
		{teamoGPT, `{"model":"gpt-6.3-astra","effort":"none"}`},
		{teamoGPT, `{"model":"gpt-6.3-astra","detail":"wrong"}`},
		{teamoGPT, `{"model":"gpt-6.3-astra","cache":true}`},
		{teamoGPT, `{"model":"gpt-6.3-astra","fast":true} {}`},
		{teamoGPT, `{"model":"gpt-6.3-astra","base_url":"https://example.org"}`},
		{teamoClaude, `{"model":"claude-opus-5-6","max_tokens":128001}`},
		{teamoClaude, `{"model":"claude-opus-5-6","fast":true}`},
		{teamoClaude, `{"model":"claude-opus-5-6","detail":"low"}`},
		{"gpt-4.1", `{"model":"gpt-4.1","fast":true}`},
	} {
		_, err := (&teamoBuilder{name: tc.name, limit: 128000}).Build(context.Background(), &LLMParams{TeamoOptions: tc.raw})
		if err == nil {
			t.Errorf("accepted %s", tc.raw)
		}
	}
	m := teamoFixture(t, teamoClaude, `{"model":"gpt-6.3-astra","fast":true,"effort":"max","max_tokens":52000}`, "")
	if m.cfg.Fast || m.cfg.Effort != "" || m.cfg.MaxTokens != 4096 {
		t.Fatal("stale options carried over")
	}
	m = teamoFixture(t, teamoClaude, `{"model":"claude-opus-5-6","serial":true}`, "")
	r := teamoRequest{teamoModel: m, names: map[string]string{}}
	q, err := r.payload(context.Background(), teamoInput(), false, &model.Options{Tools: teamoTools()})
	if err != nil || teamoMap(q, "tool_choice")["disable_parallel_tool_use"] != true || q["output_config"] != nil {
		t.Fatal("Claude tool policy or default effort incorrect")
	}
	m = teamoFixture(t, teamoGPT, "", "")
	forbidden := schema.ToolChoiceForbidden
	disabled, err := (&teamoRequest{teamoModel: m}).payload(context.Background(), teamoInput(), false, &model.Options{Tools: teamoTools(), ToolChoice: &forbidden})
	if err != nil || disabled["tools"] != nil {
		t.Fatal("forbidden tools were exposed")
	}
	q, err = (&teamoRequest{teamoModel: m}).payload(context.Background(), teamoInput(), false, &model.Options{})
	if err != nil || q["service_tier"] != nil || q["tools"] != nil || q["text"] != nil || q["reasoning"] != nil {
		t.Fatal("non-default feature enabled implicitly")
	}
	if _, err = m.Generate(context.Background(), teamoInput(), model.WithMaxTokens(200000)); err == nil {
		t.Fatal("accepted invalid runtime token limit")
	}
}

func TestTeamoRejectsUnsafeOrIncompleteResults(t *testing.T) {
	for _, tc := range []struct{ name, body string }{
		{teamoGPT, `data: {"type":"response.output_text.delta","delta":"hello"}`},
		{teamoGPT, `{"status":"incomplete","output":[]}`},
		{teamoGPT, `{"status":"completed","output":[{"type":"function_call","call_id":"1","name":"shell","arguments":"{}"}]}`},
		{teamoGPT, `{"status":"completed","output":[{"type":"function_call","call_id":"1","name":"coze_tool_0","arguments":"null"}]}`},
		{teamoGPT, `{"status":"completed","output":[{"type":"message","content":[{"type":"refusal","refusal":"fixture"}]}]}`},
		{teamoClaude, `{"stop_reason":"max_tokens","content":[{"type":"text","text":"partial"}]}`},
		{teamoClaude, `{"stop_reason":"tool_use","content":[{"type":"tool_use","id":"x","name":"coze_tool_0","input":{}},{"type":"tool_use","id":"x","name":"coze_tool_0","input":{}}]}`},
		{teamoClaude, `data: {"type":"message_start","message":{}}
data: {"type":"content_block_start","index":0,"content_block":{"type":"tool_use","name":"coze_tool_0","id":"t1"}}
data: {"type":"message_stop"}`},
	} {
		m := teamoFixture(t, tc.name, "", "")
		teamoWire(t, m, 200, tc.body)
		if msg, err := m.Generate(context.Background(), teamoInput(), model.WithTools(teamoTools())); err == nil || msg != nil {
			t.Errorf("accepted incomplete or malformed response: %s", tc.body)
		}
	}
	m := teamoFixture(t, teamoGPT, "", "")
	teamoWire(t, m, 401, `{"error":"never echo this credential"}`)
	if _, err := m.Generate(context.Background(), teamoInput()); err == nil || !strings.Contains(err.Error(), "401") || strings.Contains(err.Error(), "credential") {
		t.Fatal("sensitive error detail returned")
	}
}
func TestTeamoSchemaValidation(t *testing.T) {
	for _, bad := range []string{`{}`, `{"type":"object"}`, `{"type":"object","properties":{"x":{"type":"array"}}}`, `{"type":"object","properties":{"x":null}}`} {
		if _, err := teamoSchema(bad); err == nil {
			t.Fatal("malformed schema passed")
		}
	}
	m := teamoFixture(t, teamoGPT, "", teamoFixtureShape)
	for _, bad := range []string{`{"label":"C1"}`, `{"label":0,"results":[]}`, `{"label":"C1","results":[{"qty":1.5}]}`, `{"label":"C1","results":[{"qty":1,"extra":2}]}`, "null", "invalid"} {
		if _, err := m.checkOutput(bad); err == nil {
			t.Fatal("invalid structured output accepted")
		}
	}
}
func TestTeamoPlainStreaming(t *testing.T) {
	gpt := teamoFixture(t, teamoGPT, "", "")
	teamoWire(t, gpt, 200, `data: {"type":"response.created"}
data: {"type":"response.output_text.delta","delta":"hel"}
data: {"type":"response.output_text.delta","delta":"lo"}
data: {"type":"response.completed","response":{"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"hello!"}]}]}}
`)
	if msg := teamoStreamed(t, gpt, teamoInput()); msg.Content != "hello!" {
		t.Fatal("duplicate GPT output")
	}
	claude := teamoFixture(t, teamoClaude, "", "")
	teamoWire(t, claude, 200, `data: {"type":"message_start","message":{}}
data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"hello"}}
data: {"type":"content_block_stop","index":0}
data: {"type":"message_delta","delta":{"stop_reason":"end_turn"}}
data: {"type":"message_stop"}
`)
	if msg := teamoStreamed(t, claude, teamoInput()); msg.Content != "hello" {
		t.Fatal("duplicate Claude output")
	}
}
