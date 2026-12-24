package execute

import (
	"context"

	"github.com/coze-dev/coze-studio/backend/domain/externalagents"
	"github.com/coze-dev/coze-studio/backend/pkg/logs"
)

const cliUsedKey = "__chipflow_cli_used"

func init() {
	externalagents.CLIWorkflowScope = func(ctx context.Context) externalagents.CLIScope {
		c := GetExeCtx(ctx)
		if c == nil || c.RootWorkflowBasic == nil || c.AppVarStore == nil {
			return externalagents.CLIScope{}
		}
		return externalagents.CLIScope{User: c.ExeCfg.Operator, Space: c.RootWorkflowBasic.SpaceID, Task: c.RootExecuteID,
			Mark: func() { c.AppVarStore.Set(cliUsedKey, true) }}
	}
}
func (w *WorkflowHandler) finishCLI(ctx context.Context) {
	if w.subWorkflowBasic != nil {
		return
	}
	s := GetAppVarStore(ctx)
	if s == nil {
		return
	}
	if used, _ := s.Get(cliUsedKey); used == true {
		if err := externalagents.CurrentCLI(ctx).Finish(); err != nil {
			logs.CtxErrorf(ctx, "CLI cleanup failed: %v", err)
		}
	}
}
