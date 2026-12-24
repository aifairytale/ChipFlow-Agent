package modelbuilder

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
)

// Nil means inherit the provider or workflow setting.
type flashOptions struct {
	Temperature *float64 `json:"temperature"`
	MaxTokens   *int     `json:"max_tokens"`
	TopP        *float64 `json:"top_p"`
	Thinking    *bool    `json:"thinking"`
	Effort      string   `json:"reasoning_effort"`
	Format      string   `json:"response_format"`
	Search      bool     `json:"deepseek_web_search"`
	Read        bool     `json:"deepseek_read_url"`
	Safety      string   `json:"safety_check"`
	Title       bool     `json:"title"`
	Stop        []string `json:"stop"`
}

func parseFlashOptions(raw string) (flashOptions, error) {
	var o flashOptions
	if err := json.Unmarshal([]byte(raw), &o); err != nil {
		return o, err
	}
	if o.Temperature != nil && (*o.Temperature < 0 || *o.Temperature > 2) ||
		o.TopP != nil && (*o.TopP < .95 || *o.TopP > 1) ||
		o.MaxTokens != nil && (*o.MaxTokens < 1 || *o.MaxTokens > 393216) ||
		o.Effort != "" && o.Effort != "low" && o.Effort != "high" && o.Effort != "max" ||
		o.Format != "" && o.Format != "json_object" && o.Format != "text" ||
		o.Safety != "" && o.Safety != "high" && o.Safety != "low" {
		return o, errors.New("DeepSeek Flash 参数超出支持范围")
	}
	if len(o.Stop) > 16 {
		return o, errors.New("最多可设置 16 个停止序列")
	}
	for _, v := range o.Stop {
		if len(v) == 0 || len(v) > 512 {
			return o, errors.New("停止序列长度应为 1 至 512 字节")
		}
	}
	return o, nil
}

// Apply after the SDK serializes its tools so provider tools do not replace user functions.
func (o flashOptions) apply(body map[string]any) error {
	for _, k := range []string{"temperature", "top_p", "max_tokens", "max_completion_tokens", "thinking", "reasoning_effort", "stop"} {
		delete(body, k)
	}
	format, _ := body["response_format"].(map[string]any)
	if o.Format != "" {
		if o.Format == "text" && format["type"] == "json_object" {
			return errors.New("结构化输出需要 JSON 回复格式")
		}
		format = map[string]any{"type": o.Format}
		body["response_format"] = format
	}
	if (o.Search || o.Read) && format["type"] == "json_object" {
		return errors.New("联网搜索和阅读链接需要文本回复格式")
	}
	tools, _ := body["tools"].([]any)
	force := len(tools) > 0 && (o.Search || o.Read || o.Title || o.Safety == "high")
	if o.Search {
		tools = append(tools, map[string]string{"type": "deepseek_web_search"})
	}
	if o.Read {
		tools = append(tools, map[string]string{"type": "deepseek_read_url"})
	}
	if len(tools) > 0 {
		body["tools"] = tools
	}
	if o.Safety == "high" {
		body["safety_check"] = map[string]string{"level": "high"}
	}
	if o.Title {
		body["title"] = map[string]bool{"enabled": true}
	}
	if len(o.Stop) > 0 {
		body["stop"] = o.Stop
	}
	if o.MaxTokens != nil {
		body["max_tokens"] = *o.MaxTokens
	}
	if !force && o.Thinking != nil && !*o.Thinking {
		body["thinking"] = map[string]string{"type": "disabled"}
		if o.Temperature != nil {
			body["temperature"] = *o.Temperature
		}
	} else {
		if force || o.Thinking != nil {
			body["thinking"] = map[string]string{"type": "enabled"}
		}
		if o.Effort != "" {
			body["reasoning_effort"] = o.Effort
		}
		if o.TopP != nil {
			body["top_p"] = *o.TopP
		}
	}
	return nil
}

func (o flashOptions) RoundTrip(req *http.Request) (*http.Response, error) {
	if req.Method != "POST" || req.Body == nil {
		return http.DefaultTransport.RoundTrip(req)
	}
	defer req.Body.Close()
	var body map[string]any
	dec := json.NewDecoder(req.Body)
	dec.UseNumber()
	if err := dec.Decode(&body); err != nil || body == nil {
		return nil, fmt.Errorf("invalid DeepSeek request")
	}
	if err := o.apply(body); err != nil {
		return nil, err
	}
	data, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	clone := req.Clone(req.Context())
	clone.ContentLength = int64(len(data))
	clone.GetBody = func() (io.ReadCloser, error) { return io.NopCloser(bytes.NewReader(data)), nil }
	clone.Body, _ = clone.GetBody()
	return http.DefaultTransport.RoundTrip(clone)
}
