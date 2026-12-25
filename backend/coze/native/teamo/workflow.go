package llm

import (
	"errors"
	"maps"

	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
)

// Never ask the model to synthesize a private reasoning field.
func teamoOutputSchema(fields map[string]*vo.TypeInfo) (string, error) {
	selected := maps.Clone(fields)
	delete(selected, ReasoningOutputKey)
	if len(selected) == 0 {
		return "", errors.New("JSON 输出至少需要一个业务字段")
	}
	return vo.TypeInfoToJSONSchema(selected, nil)
}
