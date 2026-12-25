package modelbuilder

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strings"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
)

var teamoFunctionName = regexp.MustCompile("^[A-Za-z0-9_-]{1,64}$")

func (r *teamoRequest) payload(ctx context.Context, in []*schema.Message, stream bool, o *model.Options) (teamoObject, error) {
	budget := r.cfg.MaxTokens
	if o.MaxTokens != nil {
		budget = *o.MaxTokens
	}
	if err := r.checkLimit(budget); err != nil {
		return nil, err
	}
	body := teamoObject{"model": r.name, "stream": stream}
	if r.claude {
		body["max_tokens"] = budget
		config := teamoObject{}
		if r.cfg.Effort != "" {
			config["effort"] = r.cfg.Effort
		}
		if r.output != nil {
			config["format"] = teamoObject{"type": "json_schema", "schema": r.output}
		}
		if len(config) > 0 {
			body["output_config"] = config
		}
		// Opus 5.6 always uses adaptive thinking. Budget tokens, temperature and
		// disabling thinking are not part of this profile.
	} else {
		body["max_output_tokens"] = budget
		body["store"] = false
		if r.cfg.Effort != "" {
			body["reasoning"] = teamoObject{"effort": r.cfg.Effort}
		}
		if r.cfg.Fast {
			body["service_tier"] = "fast"
		}
		if r.output != nil {
			format := teamoObject{"type": "json_schema", "strict": true, "name": "workflow_output", "schema": r.output}
			if r.output.Type == "json_object" {
				format = teamoObject{"type": "json_object"}
			}
			body["text"] = teamoObject{"format": format}
		}
	}
	if err := r.addTools(body, o); err != nil {
		return nil, err
	}
	if err := r.addMessages(ctx, body, in); err != nil {
		return nil, err
	}
	return body, nil
}

func (r *teamoRequest) addTools(body teamoObject, o *model.Options) error {
	if o.ToolChoice != nil && *o.ToolChoice == schema.ToolChoiceForbidden {
		return nil
	}
	forced := o.ToolChoice != nil && *o.ToolChoice == schema.ToolChoiceForced
	if len(o.Tools) == 0 {
		if forced {
			return errors.New("强制调用工具时需要先绑定可用工具")
		}
		return nil
	}
	var tools []teamoObject
	seen := map[string]bool{}
	for i, t := range o.Tools {
		if t == nil || t.Name == "" || seen[t.Name] {
			return errors.New("工具名称为空或重复")
		}
		seen[t.Name] = true
		name := t.Name
		if !teamoFunctionName.MatchString(name) {
			name = fmt.Sprintf("coze_tool_%d", i)
		}
		if _, exists := r.names[name]; exists {
			return errors.New("工具别名冲突，请调整工具名称")
		}
		r.names[name] = t.Name
		params, err := t.ToOpenAPIV3()
		if err != nil {
			return fmt.Errorf("工具 %s 参数格式无效", name)
		}
		var spec any = teamoObject{"type": "object", "properties": teamoObject{}}
		if params != nil {
			copy := *params
			if copy.Type == "" {
				copy.Type = "object"
			}
			// Required is generated from a Go map by Eino. Sort a private slice
			// without changing an existing tool's optional parameter semantics.
			copy.Required = slices.Clone(copy.Required)
			slices.Sort(copy.Required)
			spec = &copy
		}
		tool := teamoObject{"name": name, "description": t.Desc}
		if r.claude {
			tool["input_schema"] = spec
		} else {
			tool["type"] = "function"
			tool["parameters"] = spec
			tool["strict"] = false
		}
		tools = append(tools, tool)
	}
	r.hasTools = true
	body["tools"] = tools
	if r.claude {
		if forced || r.cfg.Serial {
			choice := teamoObject{"type": "auto", "disable_parallel_tool_use": r.cfg.Serial}
			if forced {
				choice["type"] = "any"
			}
			body["tool_choice"] = choice
		}
	} else {
		if !strings.HasPrefix(r.name, "gpt-4") {
			body["include"] = []string{"reasoning.encrypted_content"}
		}
		if forced {
			body["tool_choice"] = "required"
		}
		if r.cfg.Serial {
			body["parallel_tool_calls"] = false
		}
	}
	return nil
}

func (r *teamoRequest) image(ctx context.Context, src string) (teamoObject, error) {
	part, err := externalagents.ImagePart(ctx, src)
	if err != nil {
		return nil, err
	}
	if r.claude {
		return teamoObject{"type": "image", "source": teamoObject{"type": "base64", "media_type": part["mediaType"], "data": part["raw"]}}, nil
	}
	detail := r.cfg.Detail
	if detail == "" {
		detail = "auto"
	}
	return teamoObject{"type": "input_image", "image_url": "data:" + part["mediaType"] + ";base64," + part["raw"], "detail": detail}, nil
}

func (r *teamoRequest) addMessages(ctx context.Context, body teamoObject, in []*schema.Message) error {
	var system, items []teamoObject
	// Consecutive Claude tool results must be the first blocks of one user turn.
	var results []teamoObject
	flush := func() {
		if len(results) > 0 {
			items = append(items, teamoObject{"role": "user", "content": results})
			results = nil
		}
	}
	for _, m := range in {
		if m == nil {
			continue
		}
		if m.Role == schema.Tool {
			if m.ToolCallID == "" {
				return errors.New("工具结果缺少调用 ID")
			}
			if r.claude {
				results = append(results, teamoObject{"type": "tool_result", "tool_use_id": m.ToolCallID, "content": m.Content})
			} else {
				items = append(items, teamoObject{"type": "function_call_output", "call_id": m.ToolCallID, "output": m.Content})
			}
			continue
		}
		flush()
		if m.Role == schema.Assistant {
			if err := r.history(&items, m); err != nil {
				return err
			}
			continue
		}
		if m.Role != schema.User && m.Role != schema.System {
			return errors.New("不支持的对话角色")
		}
		var parts []teamoObject
		addText := func(text string) {
			if strings.TrimSpace(text) == "" {
				return
			}
			if m.Role == schema.System {
				system = append(system, teamoObject{"type": "text", "text": text})
				return
			}
			typ := "input_text"
			if r.claude {
				typ = "text"
			}
			parts = append(parts, teamoObject{"type": typ, "text": text})
		}
		if len(m.MultiContent) == 0 {
			addText(m.Content)
		}
		for _, part := range m.MultiContent {
			switch part.Type {
			case schema.ChatMessagePartTypeText:
				addText(part.Text)
			case schema.ChatMessagePartTypeImageURL:
				if part.ImageURL == nil {
					return errors.New("图片引用为空")
				}
				img, err := r.image(ctx, part.ImageURL.URL)
				if err != nil {
					return err
				}
				parts = append(parts, img)
			default:
				return errors.New("此模型节点仅接收文本和图片")
			}
		}
		if len(parts) > 0 {
			items = append(items, teamoObject{"role": "user", "content": parts})
		}
	}
	flush()
	if len(items) == 0 {
		return errors.New("请提供用户提示词或图片")
	}
	if r.claude {
		if len(system) > 0 {
			if r.cfg.Cache {
				system[len(system)-1]["cache_control"] = teamoObject{"type": "ephemeral"}
			}
			body["system"] = system
		}
		body["messages"] = items
	} else {
		if len(system) > 0 {
			a := make([]string, len(system))
			for i, block := range system {
				a[i] = block["text"].(string)
			}
			body["instructions"] = strings.Join(a, "\n")
		}
		body["input"] = items
	}
	return nil
}

// Opaque continuation blocks stay on their assistant message, never in the
// model's visible text or in a shared per-model session.
const teamoContinuation = "teamo_continuation"

func (r *teamoRequest) history(items *[]teamoObject, m *schema.Message) error {
	var blocks []teamoObject
	if raw, ok := m.Extra[teamoContinuation].(string); ok && len(m.ToolCalls) > 0 {
		var opaque []teamoObject
		if err := json.Unmarshal([]byte(raw), &opaque); err != nil {
			return errors.New("工具回合状态无效")
		}
		for _, b := range opaque {
			if r.claude && (b["type"] == "thinking" || b["type"] == "redacted_thinking") {
				blocks = append(blocks, b)
			}
			if !r.claude && b["type"] == "reasoning" {
				*items = append(*items, b)
			}
		}
	}
	if m.Content != "" {
		if r.claude {
			blocks = append(blocks, teamoObject{"type": "text", "text": m.Content})
		} else {
			*items = append(*items, teamoObject{"role": "assistant", "content": m.Content})
		}
	}
	for _, call := range m.ToolCalls {
		name := call.Function.Name
		for wire, original := range r.names {
			if original == name {
				name = wire
				break
			}
		}
		args := call.Function.Arguments
		if args == "" {
			args = "{}"
		}
		if !json.Valid([]byte(args)) || call.ID == "" {
			return errors.New("工具调用历史格式无效")
		}
		if r.claude {
			blocks = append(blocks, teamoObject{"type": "tool_use", "id": call.ID, "name": name, "input": json.RawMessage(args)})
		} else {
			*items = append(*items, teamoObject{"type": "function_call", "call_id": call.ID, "name": name, "arguments": args})
		}
	}
	if len(blocks) > 0 {
		*items = append(*items, teamoObject{"role": "assistant", "content": blocks})
	}
	return nil
}
