"""Wire TeamoRouter into the pinned Coze 0.5.1 builders and workflow model DTO."""
from pathlib import Path

HERE = Path(__file__).with_name("teamo")


def patch(path, marker, before, after):
    text = path.read_text()
    if marker in text:
        return
    if text.count(before) != 1:
        raise ValueError(f"Unexpected Coze source at {path.name}: {before}")
    path.write_text(text.replace(before, after))


def install_teamo(backend):
    builder = backend / "bizpkg/llm/modelbuilder"
    mgr = backend / "bizpkg/config/modelmgr"
    workflow = backend / "domain/workflow"
    llm = workflow / "internal/nodes/llm/llm.go"
    for src in HERE.glob("*.go"):
        dest = mgr if src.name.startswith("profile") else llm.parent if src.name.startswith("workflow") else builder
        (dest / ("teamo_" + src.name)).write_bytes(src.read_bytes())
    patch(mgr / "model_get.go", "applyTeamoProfile(", "m.Status = ternary.IFElse(",
          "applyTeamoProfile(m.Model)\n\tm.Status = ternary.IFElse(")
    patch(backend / "application/modelmgr/modelmgr.go", "modelmgr.TeamoEndpoint(", "EndpointName:   nil,",
          "EndpointName:   modelmgr.TeamoEndpoint(model),")
    patch(builder / "model_builder.go", "newTeamoModel(", "buildFn, ok := modelClass2NewModelBuilder[modelClass]",
          """if cfg.Provider!=nil && modelClass==cfg.Provider.ModelClass {
            if id, limit := modelmgr.TeamoProfile(cfg); id!="" { return newTeamoModel(cfg,id,limit), nil }
          }
          buildFn, ok := modelClass2NewModelBuilder[modelClass]""")
    dto = workflow / "entity/vo/modelmgr.go"
    for path in (dto, builder / "llm_params.go"):
        fields = 'TeamoOptions string `json:"teamoOptions,omitempty"`\n'
        if path != dto:
            fields += 'TeamoSchema func() (string,error) `json:"-"`\n'
        patch(path, "TeamoOptions", "type LLMParams struct {", "type LLMParams struct {\n " + fields)
    patch(dto, "TeamoOptions:", "m := modelbuilder.LLMParams{", "m := modelbuilder.LLMParams{\n TeamoOptions:l.TeamoOptions,")
    patch(llm, 'case "teamoOptions":', 'case "flashOptions":', '''case "teamoOptions":
            raw,ok:=param.Input.Value.Content.(string)
            if !ok{return nil,errors.New("invalid teamoOptions")}
            p.TeamoOptions=raw
        case "flashOptions":''')
    patch(llm, "requestParams.TeamoSchema", "chatModel, info, err = modelbuilder.BuildModelByID(ctx, c.LLMParams.ModelType, requestParams)",
          """if c.OutputFormat==FormatJSON {
              requestParams.TeamoSchema=func()(string,error){return teamoOutputSchema(ns.OutputTypes)}
          }
          chatModel, info, err = modelbuilder.BuildModelByID(ctx, c.LLMParams.ModelType, requestParams)""")
    patch(llm, "backupRequest.TeamoSchema", "fallbackM, fallbackI, err = modelbuilder.BuildModelByID(ctx, backupModelParams.ModelType, backupModelParams.ToModelBuilderLLMParams())",
          """backupRequest:=backupModelParams.ToModelBuilderLLMParams()
          backupRequest.TeamoSchema=requestParams.TeamoSchema
          fallbackM, fallbackI, err = modelbuilder.BuildModelByID(ctx, backupModelParams.ModelType, backupRequest)""")
