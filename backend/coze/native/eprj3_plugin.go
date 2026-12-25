package tool

import (
	"context"
	_ "embed"
	"encoding/json"
	"fmt"
	"strconv"

	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
)

//go:embed eprj3_manifest.json
var eprj3Manifest []byte

type eprj3Tool struct {
	ID   int64
	Name string
}

func init() {
	var tools []eprj3Tool
	if err := json.Unmarshal(eprj3Manifest, &tools); err != nil {
		panic(err)
	}
	for _, t := range tools {
		if err := RegisterCustomTool(strconv.FormatInt(t.ID, 10), t); err != nil {
			panic(err)
		}
	}
}

func (t eprj3Tool) Do(ctx context.Context, a *InvocationArgs) (string, string, error) {
	if a == nil || a.Tool == nil || a.Tool.PluginID != 987 || a.Tool.ID != t.ID || a.Tool.GetName() != t.Name {
		return "", "", fmt.Errorf("invalid EPRJ3 plugin binding")
	}
	result, err := externalagents.InvokeEPRJ3(ctx, a.UserID, t.Name, a.Body)
	return fmt.Sprintf("{\"operation\":%q}", t.Name), result, err
}
