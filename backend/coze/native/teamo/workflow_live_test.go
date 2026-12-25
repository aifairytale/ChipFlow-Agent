//go:build cliacceptance

package llm

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"image"
	"image/color"
	"image/draw"
	"image/png"
	"io"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/cloudwego/eino/schema"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config"
	"github.com/coze-dev/coze-studio/backend/bizpkg/config/modelmgr"
	"github.com/coze-dev/coze-studio/backend/bizpkg/llm/modelbuilder"
	wf "github.com/coze-dev/coze-studio/backend/crossdomain/workflow/model"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/entity/vo"
	"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/execute"
	wfSchema "github.com/coze-dev/coze-studio/backend/domain/workflow/internal/schema"
	"github.com/coze-dev/coze-studio/backend/infra/orm/impl/mysql"
	"github.com/coze-dev/coze-studio/backend/pkg/ctxcache"
)

// Opt in explicitly. Only synthetic inputs are sent. No workflow is saved,
// the database is read-only and the tool only returns a constant in memory.
func TestTeamoLive(t *testing.T) {
	if os.Getenv("CHIPFLOW_TEAMO_LIVE") == "" {
		t.Skip("requires an enabled TeamoRouter model ID")
	}
	id, err := strconv.ParseInt(os.Getenv("CHIPFLOW_TEAMO_LIVE"), 10, 64)
	if err != nil || id <= 0 {
		t.Fatal("invalid model ID")
	}
	ctx, cancel := context.WithTimeout(ctxcache.Init(context.Background()), 3*time.Minute)
	defer cancel()
	db, err := mysql.New()
	if err != nil {
		t.Fatal("Studio database unavailable")
	}
	tx := db.Begin(&sql.TxOptions{ReadOnly: true})
	if tx.Error != nil {
		t.Fatal("read-only transaction unavailable")
	}
	defer tx.Rollback()
	if config.Init(ctx, tx, &cliMemory{files: map[string][]byte{}}) != nil {
		t.Fatal("model configuration unavailable")
	}
	m, err := config.ModelConf().GetModelByID(ctx, id)
	if err != nil {
		t.Fatal("model not found")
	}
	name, _ := modelmgr.TeamoProfile(m.Model)
	if (name != "gpt-6.3-astra" && name != "claude-opus-5-6") || !m.Capability.GetFunctionCall() || !m.Capability.GetImageUnderstanding() {
		t.Fatal("unexpected model or capability flags")
	}
	options := `{"model":"` + name + `","effort":"low","max_tokens":512,"serial":true}`
	t.Run("workflow_vision_json", func(t *testing.T) {
		h := execute.NewRootWorkflowHandler(&entity.WorkflowBasic{ID: 1, SpaceID: 20}, 7010, false, make(chan *execute.Event, 10), nil, wf.ExecuteConfig{Operator: 10}, 1)
		ctx, err := execute.PrepareRootExeCtx(ctx, h.(*execute.WorkflowHandler))
		if err != nil {
			t.Fatal("workflow context initialization failed")
		}
		execute.GetExeCtx(ctx).NodeCtx = &execute.NodeCtx{NodeKey: "test"}
		ctxcache.Store(ctx, "sources_test", map[string]*wfSchema.SourceInfo{})
		patch := image.NewRGBA(image.Rect(0, 0, 128, 128))
		draw.Draw(patch, patch.Bounds(), image.NewUniform(color.RGBA{0, 0, 255, 255}), image.Point{}, draw.Src)
		var buf bytes.Buffer
		if err := png.Encode(&buf, patch); err != nil {
			t.Fatal(err)
		}
		kind := vo.FileTypeImage
		cfg := Config{SystemPrompt: "Answer with the dominant color in lowercase English.", UserPrompt: "What color is this swatch? {{swatch}}", OutputFormat: FormatJSON,
			LLMParams: &vo.LLMParams{ModelType: id, TeamoOptions: options, ResponseFormat: vo.ResponseFormatJSON}}
		built, err := cfg.Build(ctx, &wfSchema.NodeSchema{Key: "test",
			InputTypes: map[string]*vo.TypeInfo{"swatch": {Type: vo.DataTypeFile, FileType: &kind}}, OutputTypes: map[string]*vo.TypeInfo{"color": {Type: vo.DataTypeString}}})
		if err != nil {
			t.Fatal(err)
		}
		out, err := built.(*LLM).r.Invoke(ctx, map[string]any{"swatch": "data:image/png;base64," + base64.StdEncoding.EncodeToString(buf.Bytes())})
		if err != nil {
			t.Fatal(err)
		}
		if out["color"] != "blue" {
			t.Fatal("vision result or single-field conversion invalid")
		}
		t.Log("Coze image variable and single-string JSON field verified")
	})
	t.Run("stream_tool_json", func(t *testing.T) {
		base, _, err := modelbuilder.BuildModelByID(ctx, id, &modelbuilder.LLMParams{TeamoOptions: options, TeamoSchema: func() (string, error) {
			return `{"type":"object","properties":{"code":{"type":"integer"},"label":{"type":"string"}}}`, nil
		}})
		if err != nil {
			t.Fatal(err)
		}
		llm, err := base.WithTools([]*schema.ToolInfo{{Name: "lookup", Desc: "Return the numeric code for a label", ParamsOneOf: schema.NewParamsOneOfByParams(map[string]*schema.ParameterInfo{"label": {Type: schema.String, Required: true}})}})
		if err != nil {
			t.Fatal(err)
		}
		in := []*schema.Message{schema.UserMessage("Call lookup once with label plum. Then return that label and the code from the tool.")}
		turn := func() *schema.Message {
			stream, err := llm.Stream(ctx, in)
			if err != nil {
				t.Fatal(err)
			}
			defer stream.Close()
			var msgs []*schema.Message
			for {
				part, err := stream.Recv()
				if err == io.EOF {
					break
				}
				if err != nil {
					t.Fatal(err)
				}
				msgs = append(msgs, part)
			}
			msg, err := schema.ConcatMessages(msgs)
			if err != nil {
				t.Fatal(err)
			}
			if msg.ResponseMeta == nil || msg.ResponseMeta.Usage == nil || msg.ResponseMeta.Usage.TotalTokens <= 0 {
				t.Fatal("missing token usage")
			}
			t.Logf("verified streamed turn, %d tokens", msg.ResponseMeta.Usage.TotalTokens)
			return msg
		}
		call := turn()
		if len(call.ToolCalls) != 1 || call.ToolCalls[0].Function.Name != "lookup" || !strings.Contains(call.ToolCalls[0].Function.Arguments, "plum") {
			t.Fatal("tool call mismatch")
		}
		in = append(in, call, schema.ToolMessage(`{"code":6739}`, call.ToolCalls[0].ID))
		result := turn()
		var data struct {
			Code  int
			Label string
		}
		if json.Unmarshal([]byte(result.Content), &data) != nil || data.Code != 6739 || data.Label != "plum" {
			t.Fatal("tool result or structured output mismatch")
		}
	})
}
