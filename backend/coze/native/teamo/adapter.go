package modelbuilder

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/api/model/app/bot_common"
)

const teamoAPI = "https://api.teamorouter.com/v1/"

type teamoObject = map[string]any

type teamoBuilder struct {
	name, key string
	limit     int
}

type teamoOptions struct {
	Model     string `json:"model"`
	Effort    string `json:"effort,omitempty"`
	MaxTokens int    `json:"max_tokens,omitempty"`
	Fast      bool   `json:"fast,omitempty"`
	Cache     bool   `json:"cache,omitempty"`
	Detail    string `json:"detail,omitempty"`
	Serial    bool   `json:"serial,omitempty"`
}

type teamoModel struct {
	teamoBuilder
	claude bool
	cfg    teamoOptions
	output *teamoField
	unwrap string
	tools  []*schema.ToolInfo
	client *http.Client
}

func newTeamoModel(m *config.Model, id string, limit int) *teamoBuilder {
	return &teamoBuilder{name: id, key: m.Connection.BaseConnInfo.APIKey, limit: limit}
}

func (b *teamoBuilder) Build(_ context.Context, p *LLMParams) (ToolCallingChatModel, error) {
	m := &teamoModel{teamoBuilder: *b, claude: strings.HasPrefix(b.name, "claude-"),
		client: &http.Client{Timeout: 20 * time.Minute, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	if p == nil {
		p = &LLMParams{}
	}
	if raw := p.TeamoOptions; raw != "" {
		d := json.NewDecoder(strings.NewReader(raw))
		d.DisallowUnknownFields()
		if len(raw) > 4096 || d.Decode(&m.cfg) != nil || d.Decode(new(any)) != io.EOF || m.cfg.Model == "" {
			return nil, errors.New("TeamoRouter 参数无效，请恢复模型默认值")
		}
		// A model switch must not carry a paid tier or another model's controls.
		if m.cfg.Model != b.name {
			m.cfg = teamoOptions{}
		}
	}
	o := &m.cfg
	if o.MaxTokens == 0 {
		o.MaxTokens = p.MaxTokens
	}
	if o.MaxTokens == 0 {
		o.MaxTokens = 4096
	}
	if err := m.checkLimit(o.MaxTokens); err != nil {
		return nil, err
	}
	switch o.Effort {
	case "", "low", "medium", "high", "xhigh", "max":
	default:
		return nil, errors.New("不支持的思考强度")
	}
	switch o.Detail {
	case "", "auto", "low", "high":
	default:
		return nil, errors.New("不支持的图片精度")
	}
	if m.claude && (o.Fast || o.Detail != "") || !m.claude && o.Cache || strings.HasPrefix(m.name, "gpt-4") && (o.Effort != "" || o.Fast) {
		return nil, errors.New("该模型不支持所选参数，请检查快速模式、缓存、图片精度和思考强度")
	}
	if p.TeamoSchema != nil {
		raw, err := p.TeamoSchema()
		if err != nil {
			return nil, err
		}
		m.output, err = teamoSchema(raw)
		if err != nil {
			return nil, err
		}
		// Coze maps a lone string field to its plain-text converter. Keep the wire
		// schema strict, then pass only that field's value to the converter.
		if len(m.output.Properties) == 1 {
			for key, field := range m.output.Properties {
				if field.Type == "string" {
					m.unwrap = key
				}
			}
		}
	} else if p.ResponseFormat == bot_common.ModelResponseFormat_JSON && !m.claude {
		m.output = &teamoField{Type: "json_object"}
	}
	return m, nil
}

func (m *teamoModel) checkLimit(n int) error {
	min := 16
	if m.claude {
		min = 1
	}
	if n < min || n > m.limit {
		return fmt.Errorf("%s 回复上限需在 %d 到 %d 之间", m.name, min, m.limit)
	}
	return nil
}

func (m *teamoModel) WithTools(t []*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	cloned := *m
	cloned.tools = append([]*schema.ToolInfo(nil), t...)
	return &cloned, nil
}

func (m *teamoModel) Generate(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.Message, error) {
	// Long Messages requests use SSE even when a caller wants one result.
	r, err := m.call(ctx, in, m.claude && m.cfg.MaxTokens >= 16384, opts)
	if err != nil {
		return nil, err
	}
	defer r.resp.Body.Close()
	return r.read(nil)
}

func (m *teamoModel) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	r, err := m.call(ctx, in, true, opts)
	if err != nil {
		return nil, err
	}
	reader, writer := schema.Pipe[*schema.Message](8)
	go func() {
		defer writer.Close()
		defer r.resp.Body.Close()
		// Eino branches on the first non-empty chunk. Do not release a preamble
		// before we know whether the same turn contains one or more tool calls.
		var emit func(string) error
		if !r.hasTools && m.output == nil {
			emit = func(s string) error {
				if writer.Send(schema.AssistantMessage(s, nil), nil) {
					return io.ErrClosedPipe
				}
				return nil
			}
		}
		msg, err := r.read(emit)
		if err != io.ErrClosedPipe {
			writer.Send(msg, err)
		}
	}()
	return reader, nil
}

type teamoRequest struct {
	*teamoModel
	resp     *http.Response
	hasTools bool
	names    map[string]string
}

func (m *teamoModel) call(ctx context.Context, in []*schema.Message, stream bool, opts []model.Option) (*teamoRequest, error) {
	r := &teamoRequest{teamoModel: m, names: map[string]string{}}
	common := model.GetCommonOptions(&model.Options{Tools: m.tools}, opts...)
	body, err := r.payload(ctx, in, stream, common)
	if err != nil {
		return nil, err
	}
	raw, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	endpoint := "responses"
	if m.claude {
		endpoint = "messages"
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, teamoAPI+endpoint, bytes.NewReader(raw))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	if stream {
		req.Header.Set("Accept", "text/event-stream")
	}
	if m.claude {
		req.Header.Set("x-api-key", m.key)
		req.Header.Set("anthropic-version", "2023-06-01")
	} else {
		req.Header.Set("Authorization", "Bearer "+m.key)
	}
	r.resp, err = m.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("TeamoRouter %s 连接失败: %w", endpoint, err)
	}
	if r.resp.StatusCode != http.StatusOK {
		defer r.resp.Body.Close()
		hint := map[int]string{400: "请检查模型参数、工具和输出结构", 401: "密钥无效", 402: "余额不足", 403: "密钥没有该模型权限", 404: "请核对模型 ID 及权限", 413: "请求过大，请缩短上下文或减少图片", 429: "请求受限，请稍后再试"}[r.resp.StatusCode]
		if hint == "" {
			hint = "请检查代理和上游服务"
		}
		return nil, fmt.Errorf("TeamoRouter %s HTTP %d，%s", m.name, r.resp.StatusCode, hint)
	}
	return r, nil
}
