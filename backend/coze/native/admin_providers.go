package modelmgr

import (
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"html"
	"strings"

	"github.com/coze-dev/coze-studio/backend/api/model/admin/config"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr/internal/model"
)

//go:embed compatible-providers.json
var compatibleData []byte

type compatibleProvider struct{ ID, Name, Endpoint string }

var compatibleProviders []compatibleProvider
var compatible = make(map[string]string)

func init() {
	if err := json.Unmarshal(compatibleData, &compatibleProviders); err != nil {
		panic(err)
	}
	for _, v := range compatibleProviders {
		compatible[v.Endpoint] = v.ID
	}
}

// The saved group identifies the supplier even when its active credential uses a proxy.
func providerGroup(m *model.ModelInstance) string {
	var ext struct{ Provider providerState }
	if json.Unmarshal([]byte(m.Extra), &ext) == nil && ext.Provider.Group != nil {
		return *ext.Provider.Group
	}
	if m.Connection != nil && m.Connection.BaseConnInfo != nil {
		return m.Connection.BaseConnInfo.BaseURL
	}
	return ""
}

// OpenAI-compatible suppliers share the GPT driver. Keep their workflow
// avatars consistent with the supplier picker even when using a custom gateway.
func workflowProviderIcon(m *model.ModelInstance) string {
	if m.Provider.ModelClass.String() == "GPT" {
		id := compatible[strings.TrimRight(providerGroup(m), "/")]
		for _, supplier := range compatibleProviders {
			if id != "" && supplier.ID == id && supplier.Name != "" {
				initial := html.EscapeString(string([]rune(supplier.Name)[0]))
				svg := `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="9" fill="#5854ea"/><text x="16" y="22" fill="white" text-anchor="middle" font-size="18">` + initial + `</text></svg>`
				return "data:image/svg+xml;base64," + base64.StdEncoding.EncodeToString([]byte(svg))
			}
		}
	}
	return m.Provider.IconURL
}

// Split the existing, redacted admin response. Never serialize raw model rows here.
func groupAdminModels(groups []*config.ProviderModelList, rows []*model.ModelInstance) []*config.ProviderModelList {
	byID := make(map[int64]*model.ModelInstance, len(rows))
	for _, row := range rows {
		byID[row.ID] = row
	}
	var result []*config.ProviderModelList
	for _, group := range groups {
		result = append(result, group)
		for _, entry := range group.ModelList {
			if row := byID[entry.ID]; row != nil && providerDisabled(row) {
				entry.Status = config.ModelStatus_StatusDefault
			}
		}
		if group.Provider.ModelClass.String() != "GPT" {
			continue
		}
		suppliers := make(map[string]*config.ProviderModelList)
		for _, v := range compatibleProviders {
			p := &config.ModelProvider{
				ModelClass:  group.Provider.ModelClass,
				Name:        &config.I18nText{ZhCn: v.Name, EnUs: v.Name},
				Description: &config.I18nText{ZhCn: v.Name + " 模型家族", EnUs: v.Name + " models"},
			}
			extra := &config.ProviderModelList{Provider: p, ModelList: []*config.Model{}}
			suppliers[v.ID] = extra
			result = append(result, extra)
		}
		original := group.ModelList
		group.ModelList = nil
		for _, entry := range original {
			target := group
			if row := byID[entry.ID]; row != nil {
				if extra := suppliers[compatible[strings.TrimRight(providerGroup(row), "/")]]; extra != nil {
					target = extra
				}
			}
			target.ModelList = append(target.ModelList, entry)
		}
	}
	return result
}
