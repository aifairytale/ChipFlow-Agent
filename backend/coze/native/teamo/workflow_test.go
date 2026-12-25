package llm

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
)

func TestTeamoWorkflowOptions(t *testing.T) {
	entry := func(name string, v any) *vo.Param {
		return &vo.Param{Name: name, Input: &vo.BlockInput{Value: &vo.BlockInputValue{Content: v}}}
	}
	const raw = `{"model":"gpt-6.3-astra","effort":"xhigh","detail":"high","max_tokens":8000}`
	p, err := llmParamsToLLMParam(vo.LLMParam{entry("teamoOptions", raw), entry("responseFormat", "2"), entry("modelType", "25")})
	if err != nil || p.TeamoOptions != raw || p.ModelType != 25 || p.ResponseFormat != vo.ResponseFormatJSON || p.ToModelBuilderLLMParams().TeamoOptions != raw {
		t.Fatal("model parameters lost in Coze conversion")
	}
	if _, err := llmParamsToLLMParam(vo.LLMParam{entry("teamoOptions", true)}); err == nil {
		t.Fatal("accepted non-string parameters")
	}
}
func TestTeamoWorkflowOutput(t *testing.T) {
	fields := map[string]*vo.TypeInfo{ReasoningOutputKey: {Type: vo.DataTypeString}, "summary": {Type: vo.DataTypeString}, "components": {Type: vo.DataTypeArray, ElemTypeInfo: &vo.TypeInfo{Type: vo.DataTypeObject, Properties: map[string]*vo.TypeInfo{"qty": {Type: vo.DataTypeInteger}, "name": {Type: vo.DataTypeString}}}}}
	data, err := teamoOutputSchema(fields)
	if err != nil || !json.Valid([]byte(data)) || strings.Contains(data, ReasoningOutputKey) || !strings.Contains(data, "qty") || !strings.Contains(data, "summary") || fields[ReasoningOutputKey] == nil {
		t.Fatalf("invalid Coze output schema: %s %v", data, err)
	}
	if _, err := teamoOutputSchema(map[string]*vo.TypeInfo{ReasoningOutputKey: fields[ReasoningOutputKey]}); err == nil {
		t.Fatal("accepted reasoning-only schema")
	}
}
