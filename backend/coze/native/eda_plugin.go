package tool

import (
	"context"
	"fmt"
	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	"strconv"
)

// Coze's custom invocation path is used for both the workflow plugin node and tool calls.
type localEDA string

func init() {
	for id, name := range map[int]string{9860001: "eda_status", 9860002: "eda_docs", 9860003: "eda_validate"} {
		if e := RegisterCustomTool(strconv.Itoa(id), localEDA(name)); e != nil {
			panic(e)
		}
	}
}
func (t localEDA) Do(ctx context.Context, a *InvocationArgs) (string, string, error) {
	if a.Tool == nil || a.Tool.PluginID != 986 || a.UserID == "" {
		return "", "", fmt.Errorf("invalid EDA plugin binding")
	}
	data, e := externalagents.Dispatch(ctx, map[string]any{"user": a.UserID, "operation": string(t), "body": a.Body})
	if e != nil {
		return "", "", e
	}
	return "{\"operation\":\"" + string(t) + "\"}", string(data), nil
}
