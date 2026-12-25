package modelmgr

import (
	"strings"

	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/api/model/app/developer_api"
)

// The active credential, not the display name or saved supplier group, selects
// the transport. Never redirect an official API key to a third-party endpoint.
func TeamoProfile(m *config.Model) (name string, limit int) {
	if m == nil || m.Provider == nil || m.Connection == nil || m.Connection.BaseConnInfo == nil {
		return "", 0
	}
	b := m.Connection.BaseConnInfo
	switch strings.TrimRight(b.BaseURL, "/") {
	case "https://api.teamorouter.com", "https://api.teamorouter.com/v1":
	default:
		return "", 0
	}
	id := strings.TrimSuffix(b.Model, "[1M]")
	vendorName := ""
	switch m.Provider.ModelClass {
	case developer_api.ModelClass_GPT:
		if !strings.HasPrefix(id, "gpt-") {
			return "", 0
		}
		vendorName = "openai"
	case developer_api.ModelClass_Claude:
		if id != "claude-opus-5-6" {
			return "", 0
		}
		vendorName = "anthropic"
	default:
		return "", 0
	}
	if spec, ok := specs[vendorName][id]; ok && spec.Output > 0 {
		return b.Model, int(spec.Output)
	}
	return "", 0
}

// EndpointName is public model metadata. Do not expose the URL or key.
func TeamoEndpoint(m *config.Model) *string {
	id, _ := TeamoProfile(m)
	if id == "" {
		return nil
	}
	label := "teamorouter/" + id
	return &label
}

// Refresh capabilities at read time for existing installations. Never rewrite
// credentials, model enablement or the persisted workflow to update the UI.
func applyTeamoProfile(m *config.Model) {
	id, limit := TeamoProfile(m)
	if id == "" {
		return
	}
	yes, no := true, false
	capability := developer_api.ModelAbility{}
	if m.Capability != nil {
		capability = *m.Capability
	}
	capability.ImageUnderstanding = &yes
	capability.SupportMultiModal = &yes
	capability.FunctionCall = &yes
	capability.AudioUnderstanding = &no
	capability.VideoUnderstanding = &no
	capability.CotDisplay = &no
	m.Capability = &capability
	m.EnableBase64URL = false // The adapter resolves signed images via ImagePart.
	if m.DisplayInfo != nil {
		display := *m.DisplayInfo
		spec := specs[vendor(m.Provider.ModelClass.String(), "")][strings.TrimSuffix(id, "[1M]")]
		display.MaxTokens = spec.Context
		display.OutputTokens = int64(limit)
		m.DisplayInfo = &display
	}
}
