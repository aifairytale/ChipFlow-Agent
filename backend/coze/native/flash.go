package modelbuilder

import (
	"context"
	"fmt"
	"github.com/cloudwego/eino-ext/components/model/openai"
	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	"net/http"
)

// The pinned DeepSeek client rejects multipart content. Switch transports
// for multipart requests or explicit reasoning controls, keeping the configured DeepSeek endpoint and key.
type flashModel struct{ text, vision ToolCallingChatModel }

func (d *deepseekModelBuilder) flash(ctx context.Context, params *LLMParams, text ToolCallingChatModel) (ToolCallingChatModel, error) {
	base := d.cfg.Connection.BaseConnInfo
	builder := &openaiModelBuilder{cfg: d.cfg}
	cfg := builder.getDefaultConfig()
	cfg.Model, cfg.BaseURL, cfg.APIKey = base.Model, base.BaseURL, base.APIKey
	if cfg.BaseURL == "" {
		cfg.BaseURL = "https://api.deepseek.com"
	}
	builder.applyParamsToOpenaiConfig(cfg, params)
	cfg.MaxTokens, cfg.MaxCompletionTokens = cfg.MaxCompletionTokens, nil
	if params != nil {
		cfg.TopP = params.TopP
		if params.FlashOptions != "" {
			options, err := parseFlashOptions(params.FlashOptions)
			if err != nil {
				return nil, err
			}
			cfg.HTTPClient = &http.Client{Transport: options}
		} else if params.FlashEffort != "" {
			switch params.FlashEffort {
			case "none":
				cfg.TopP = nil
				if cfg.Temperature != nil && (*cfg.Temperature < 0 || *cfg.Temperature > 2) {
					return nil, fmt.Errorf("temperature out of range")
				}
			case "low", "high", "max":
				cfg.Temperature = nil
				if cfg.TopP != nil && (*cfg.TopP < 0.95 || *cfg.TopP > 1) {
					return nil, fmt.Errorf("Flash Top P must be 0.95–1")
				}
			default:
				return nil, fmt.Errorf("invalid Flash reasoning effort")
			}
			if cfg.MaxTokens != nil && (*cfg.MaxTokens < 1 || *cfg.MaxTokens > 393216) {
				return nil, fmt.Errorf("invalid Flash max_tokens")
			}
			cfg.ExtraFields = map[string]any{"reasoning_effort": params.FlashEffort}
		}
	}
	vision, err := openai.NewChatModel(ctx, cfg)
	if err != nil {
		return nil, err
	}
	if params != nil && (params.FlashEffort != "" || params.FlashOptions != "") {
		text = vision
	}
	return &flashModel{text, vision}, nil
}

func (f *flashModel) WithTools(tools []*schema.ToolInfo) (ToolCallingChatModel, error) {
	text, err := f.text.WithTools(tools)
	if err != nil {
		return nil, err
	}
	vision, err := f.vision.WithTools(tools)
	if err != nil {
		return nil, err
	}
	return &flashModel{text, vision}, nil
}

func (f *flashModel) prepare(ctx context.Context, in []*schema.Message) (ToolCallingChatModel, []*schema.Message, error) {
	client := f.text
	out := append([]*schema.Message(nil), in...)
	for i, m := range in {
		if m == nil || len(m.MultiContent) == 0 {
			continue
		}
		client = f.vision
		copyMsg := *m
		copyMsg.MultiContent = append([]schema.ChatMessagePart(nil), m.MultiContent...)
		for j, p := range m.MultiContent {
			if p.ImageURL == nil {
				continue
			}
			image := *p.ImageURL
			part, err := externalagents.ImagePart(ctx, image.URL)
			if err != nil {
				return nil, nil, err
			}
			image.MIMEType = part["mediaType"]
			image.URL = "data:" + image.MIMEType + ";base64," + part["raw"]
			copyMsg.MultiContent[j].ImageURL = &image
		}
		out[i] = &copyMsg
	}
	return client, out, nil
}

func (f *flashModel) Generate(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.Message, error) {
	client, msgs, err := f.prepare(ctx, in)
	if err != nil {
		return nil, err
	}
	return client.Generate(ctx, msgs, opts...)
}
func (f *flashModel) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	client, msgs, err := f.prepare(ctx, in)
	if err != nil {
		return nil, err
	}
	return client.Stream(ctx, msgs, opts...)
}
