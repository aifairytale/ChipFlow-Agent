package modelmgr

import (
	"testing"

	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/api/model/app/developer_api"
)

func TestProviderTeamoSelection(t *testing.T) {
	const gateway = "https://api.teamorouter.com"
	for _, tc := range []struct {
		class   developer_api.ModelClass
		id, url string
		context int64
	}{
		{developer_api.ModelClass_GPT, "gpt-6.3-astra", gateway + "/v1/", 1050000},
		{developer_api.ModelClass_Claude, "claude-opus-5-6", gateway, 1000000},
		{developer_api.ModelClass_Claude, "claude-opus-5-6", gateway + "/v1", 1000000},
		{developer_api.ModelClass_GPT, "gpt-6.3-astra", "https://api.openai.com/v1", 0},
		{developer_api.ModelClass_GPT, "gpt-6.3-astra", "https://api.teamorouter.com.invalid/v1", 0},
		{developer_api.ModelClass_GPT, "gpt-6.3-astra", "http://api.teamorouter.com", 0},
		{developer_api.ModelClass_GPT, "gpt-6.3-astra", gateway + "/v1/chat/completions", 0},
		{developer_api.ModelClass_GPT, "claude-opus-5-6", gateway, 0},
		{developer_api.ModelClass_Claude, "claude-opus-4-6", gateway, 0},
		{developer_api.ModelClass_Claude, "claude-opus-5-6", "https://api.anthropic.com", 0},
		{developer_api.ModelClass_GPT, "gpt-custom", gateway, 0},
	} {
		m := &config.Model{Provider: &config.ModelProvider{ModelClass: tc.class},
			Connection:  &config.Connection{BaseConnInfo: &config.BaseConnectionInfo{Model: tc.id, BaseURL: tc.url, APIKey: "test-only"}},
			DisplayInfo: &config.DisplayInfo{}, Capability: &developer_api.ModelAbility{}, EnableBase64URL: true}
		old, display := m.Capability, m.DisplayInfo
		applyTeamoProfile(m)
		id, limit := TeamoProfile(m)
		tag := TeamoEndpoint(m)
		if tc.context == 0 {
			if tag != nil || id != "" || limit != 0 || m.Capability != old || m.DisplayInfo != display || !m.EnableBase64URL {
				t.Errorf("unexpected change for %s %s", tc.url, tc.id)
			}
			continue
		}
		if id != tc.id || limit != 128000 || tag == nil || *tag != "teamorouter/"+tc.id || m.DisplayInfo.MaxTokens != tc.context || m.DisplayInfo.OutputTokens != int64(limit) {
			t.Errorf("incorrect profile for %s", tc.id)
		}
		if m.EnableBase64URL || !m.Capability.GetFunctionCall() || !m.Capability.GetImageUnderstanding() || m.Capability.GetAudioUnderstanding() || m.Capability.GetVideoUnderstanding() || old.FunctionCall != nil || display.MaxTokens != 0 {
			t.Errorf("incorrect capability update for %s", tc.id)
		}
	}
	if TeamoEndpoint(nil) != nil {
		t.Fatal("empty profile should stay unmarked")
	}
}
