package modelbuilder

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strings"

	"github.com/cloudwego/eino/schema"
)

func teamoString(o teamoObject, k string) string   { s, _ := o[k].(string); return s }
func teamoMap(o teamoObject, k string) teamoObject { v, _ := o[k].(teamoObject); return v }
func teamoArray(o teamoObject, k string) []any     { a, _ := o[k].([]any); return a }
func teamoInt(o teamoObject, k string) int {
	n, _ := o[k].(json.Number)
	v, _ := n.Int64()
	return int(v)
}
func decodeTeamo(data []byte) (teamoObject, error) {
	var o teamoObject
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	if d.Decode(&o) != nil || o == nil || d.Decode(new(any)) != io.EOF {
		return nil, errors.New("TeamoRouter 响应格式错误")
	}
	return o, nil
}
func (r *teamoRequest) read(emit func(string) error) (*schema.Message, error) {
	input := io.LimitReader(r.resp.Body, 64<<20)
	if strings.HasPrefix(r.resp.Header.Get("Content-Type"), "text/event-stream") {
		return r.readEvents(input, emit)
	}
	raw, err := io.ReadAll(input)
	if err != nil {
		return nil, err
	}
	obj, err := decodeTeamo(raw)
	if err != nil {
		return nil, err
	}
	return r.result(obj)
}

func (r *teamoRequest) result(obj teamoObject) (*schema.Message, error) {
	finish := teamoString(obj, "status")
	blocks := teamoArray(obj, "output")
	if r.claude {
		finish = teamoString(obj, "stop_reason")
		blocks = teamoArray(obj, "content")
	}
	switch finish {
	case "completed", "end_turn", "tool_use", "stop_sequence":
	case "incomplete", "max_tokens":
		return nil, errors.New("模型回复未完成，请检查回复上限、上下文或安全限制")
	case "refusal":
		return nil, errors.New("模型拒绝了该请求")
	default:
		return nil, errors.New("TeamoRouter 没有返回完成状态")
	}
	msg := schema.AssistantMessage("", nil)
	var text strings.Builder
	var opaque []teamoObject
	ids := map[string]bool{}
	for _, b := range blocks {
		block, _ := b.(teamoObject)
		switch teamoString(block, "type") {
		case "message":
			for _, v := range teamoArray(block, "content") {
				part, _ := v.(teamoObject)
				switch teamoString(part, "type") {
				case "output_text":
					text.WriteString(teamoString(part, "text"))
				case "refusal":
					return nil, errors.New("模型拒绝了该请求")
				}
			}
		case "text":
			text.WriteString(teamoString(block, "text"))
		case "thinking", "redacted_thinking":
			opaque = append(opaque, block)
		case "reasoning":
			if teamoString(block, "encrypted_content") != "" {
				opaque = append(opaque, block)
			}
		case "tool_use", "function_call":
			id := teamoString(block, "call_id")
			args := teamoString(block, "arguments")
			if r.claude {
				id = teamoString(block, "id")
				raw, err := json.Marshal(block["input"])
				if err != nil {
					return nil, err
				}
				args = string(raw)
			}
			name, ok := r.names[teamoString(block, "name")]
			if !ok || id == "" || ids[id] {
				return nil, errors.New("模型返回了未绑定的工具或无效的调用 ID")
			}
			if _, err := decodeTeamo([]byte(args)); err != nil {
				return nil, fmt.Errorf("工具 %s 的参数不是有效 JSON 对象", name)
			}
			ids[id] = true
			index := len(msg.ToolCalls)
			msg.ToolCalls = append(msg.ToolCalls, schema.ToolCall{Index: &index, ID: id, Type: "function", Function: schema.FunctionCall{Name: name, Arguments: args}})
		}
	}
	msg.Content = text.String()
	msg.Extra = map[string]any{}
	if len(msg.ToolCalls) > 0 {
		if len(opaque) > 0 {
			raw, err := json.Marshal(opaque)
			if err != nil {
				return nil, err
			}
			msg.Extra[teamoContinuation] = string(raw)
		}
		finish = "tool_calls"
	} else {
		if finish == "tool_use" || msg.Content == "" {
			return nil, errors.New("模型没有返回可用内容")
		}
		out, err := r.checkOutput(msg.Content)
		if err != nil {
			return nil, err
		}
		msg.Content = out
		finish = "stop"
	}
	u := teamoMap(obj, "usage")
	input, output := teamoInt(u, "input_tokens"), teamoInt(u, "output_tokens")
	cached := teamoInt(teamoMap(u, "input_tokens_details"), "cached_tokens")
	if r.claude {
		cached = teamoInt(u, "cache_read_input_tokens")
		written := teamoInt(u, "cache_creation_input_tokens")
		input += cached + written
		msg.Extra["cache_creation_input_tokens"] = written
	} else {
		msg.Extra["reasoning_tokens"] = teamoInt(teamoMap(u, "output_tokens_details"), "reasoning_tokens")
		if tier := teamoString(obj, "service_tier"); tier != "" {
			msg.Extra["service_tier"] = tier
		}
	}
	msg.ResponseMeta = &schema.ResponseMeta{FinishReason: finish, Usage: &schema.TokenUsage{
		PromptTokens: input, CompletionTokens: output, TotalTokens: input + output,
		PromptTokenDetails: schema.PromptTokenDetails{CachedTokens: cached}}}
	return msg, nil
}

// Consume provider SSE natively. A response.completed or message_stop event is
// mandatory: never dispatch a partially streamed tool invocation.
func (r *teamoRequest) readEvents(input io.Reader, emit func(string) error) (*schema.Message, error) {
	scan := bufio.NewScanner(input)
	scan.Buffer(make([]byte, 8192), 16<<20)
	var claude teamoObject
	var block teamoObject
	var text, signature, args strings.Builder
	var blocks []any
	var sent strings.Builder
	for scan.Scan() {
		line := scan.Bytes()
		if !bytes.HasPrefix(line, []byte("data:")) {
			continue
		}
		data := bytes.TrimSpace(line[5:])
		if len(data) == 0 {
			continue
		}
		if bytes.Equal(data, []byte("[DONE]")) {
			break
		}
		e, err := decodeTeamo(data)
		if err != nil {
			return nil, err
		}
		var done teamoObject
		var chunk string
		switch teamoString(e, "type") {
		case "response.output_text.delta":
			chunk = teamoString(e, "delta")
		case "response.completed":
			done = teamoMap(e, "response")
		case "response.failed", "error":
			return nil, errors.New("TeamoRouter 上游流式请求失败")
		case "response.incomplete":
			return nil, errors.New("模型输出不完整，请检查输出上限和内容限制")
		case "message_start":
			claude = teamoMap(e, "message")
			if claude == nil {
				return nil, errors.New("Claude 消息头无效")
			}
		case "content_block_start":
			if claude == nil || block != nil || teamoInt(e, "index") != len(blocks) {
				return nil, errors.New("Claude 内容块顺序错误")
			}
			block = teamoMap(e, "content_block")
			text.Reset()
			signature.Reset()
			args.Reset()
			if block["type"] == "text" {
				chunk = teamoString(block, "text")
				text.WriteString(chunk)
			}
		case "content_block_delta":
			if block == nil || teamoInt(e, "index") != len(blocks) {
				return nil, errors.New("Claude 增量缺少内容块")
			}
			d := teamoMap(e, "delta")
			switch teamoString(d, "type") {
			case "text_delta":
				chunk = teamoString(d, "text")
				text.WriteString(chunk)
			case "input_json_delta":
				args.WriteString(teamoString(d, "partial_json"))
			case "thinking_delta":
				text.WriteString(teamoString(d, "thinking"))
			case "signature_delta":
				signature.WriteString(teamoString(d, "signature"))
			}
		case "content_block_stop":
			if block == nil || teamoInt(e, "index") != len(blocks) {
				return nil, errors.New("Claude 内容块未完成")
			}
			switch teamoString(block, "type") {
			case "text":
				block["text"] = text.String()
			case "thinking":
				if text.Len() > 0 {
					block["thinking"] = text.String()
				}
				if signature.Len() > 0 {
					block["signature"] = signature.String()
				}
			case "tool_use":
				if args.Len() > 0 {
					block["input"], err = decodeTeamo([]byte(args.String()))
					if err != nil {
						return nil, err
					}
				}
			}
			blocks = append(blocks, block)
			block = nil
		case "message_delta":
			if claude == nil {
				return nil, errors.New("Claude 消息缺失")
			}
			claude["stop_reason"] = teamoMap(e, "delta")["stop_reason"]
			usage := teamoMap(claude, "usage")
			if usage == nil {
				usage = teamoObject{}
				claude["usage"] = usage
			}
			for k, v := range teamoMap(e, "usage") {
				usage[k] = v
			}
		case "message_stop":
			if claude == nil || block != nil {
				return nil, errors.New("Claude 消息未完成")
			}
			claude["content"] = blocks
			done = claude
		}
		if chunk != "" && emit != nil {
			if err := emit(chunk); err != nil {
				return nil, err
			}
			sent.WriteString(chunk)
		}
		if done != nil {
			msg, err := r.result(done)
			if err != nil {
				return nil, err
			}
			if !strings.HasPrefix(msg.Content, sent.String()) {
				return nil, errors.New("流式输出与最终结果不一致")
			}
			msg.Content = strings.TrimPrefix(msg.Content, sent.String())
			return msg, nil
		}
	}
	if err := scan.Err(); err != nil {
		return nil, err
	}
	return nil, errors.New("TeamoRouter 响应提前中断")
}
