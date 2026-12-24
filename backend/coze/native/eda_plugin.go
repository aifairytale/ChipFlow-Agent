package tool

import (
	"context"
	"encoding/json"
	"fmt"
	"strconv"
	"strings"

	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
)

// The three legacy operation IDs keep their request and response schemas.
type localEDA string

func init() {
	names := map[int64]string{9860001: "eda_status", 9860002: "eda_docs", 9860003: "eda_validate"}
	for _, row := range externalagents.CLIRegistry {
		names[row.ID] = row.Name
	}
	for id, name := range names {
		if e := RegisterCustomTool(strconv.FormatInt(id, 10), localEDA(name)); e != nil {
			panic(e)
		}
	}
}
func (t localEDA) Do(ctx context.Context, a *InvocationArgs) (string, string, error) {
	if a.Tool == nil || a.Tool.PluginID != 986 || a.UserID == "" {
		return "", "", fmt.Errorf("invalid EDA plugin binding")
	}
	name := string(t)
	log := `{"operation":"` + name + `"}`
	if !strings.HasPrefix(name, "cli_") {
		data, err := externalagents.Dispatch(ctx, map[string]any{"user": a.UserID, "operation": name, "body": a.Body})
		return log, string(data), err
	}
	s := externalagents.CurrentCLI(ctx)
	if strconv.FormatInt(s.User, 10) != a.UserID {
		return "", "", fmt.Errorf("EasyEDA CLI requires the current workflow operator")
	}
	data, err := s.Call(ctx, name, a.Body)
	if err != nil {
		return log, "", err
	}
	// Coze's schema filter removes arbitrary keys from open objects. Use a JSON
	// text field for the native envelope and typed fields for workflow wiring.
	var fields map[string]any
	if err := json.Unmarshal(data, &fields); err != nil {
		return log, "", err
	}
	result := map[string]any{"result": string(data)}
	for _, k := range []string{"ok", "operation", "request_id", "execution_state", "artifacts", "sessionId"} {
		if v, ok := fields[k]; ok {
			result[k] = v
		}
	}
	out, err := json.Marshal(result)
	return log, string(out), err
}
