"""Coze 0.5.1 integration points for EasyEDA. Also upgrade a previously patched checkout."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent


def install_cli(domain, llm, load, callbacks):
    for name in ("eda_cli.go", "eda_manifest.json", "eda_cli_test.go"):
        if (ROOT / name).exists():
            (domain / name).write_bytes((ROOT / name).read_bytes())
    for name in ("eda_tools.go", "eda_tools_test.go", "eda_live_test.go", "eda_catalog_test.go"):
        if (ROOT / name).exists():
            (llm.parent / name).write_bytes((ROOT / name).read_bytes())
    (callbacks.parent / "eda_scope.go").write_bytes((ROOT / "eda_scope.go").read_bytes())
    source = load.read_text()
    source = re.sub(r"(t.ToolID\s*<=\s*)9860003", r"\g<1>9860021", source)
    load.write_text(source)

    # 0.5.1 only queries user-created plugins in MGetVersionTools. The UI
    # can serialize a version even for built-in products in the online catalog.
    lookup = llm.parents[3] / "plugin/plugin.go"
    source = lookup.read_text()
    if "pluginID == 986" not in source:
        marker = "pluginID := pluginEntity.PluginID"
        if source.count(marker) != 1:
            raise ValueError("Coze plugin product lookup changed")
        source = source.replace(marker, marker + """
        if pluginID == 986 {
            product := *pluginEntity
            product.PluginVersion = nil
            pluginEntity = &product
        }""")
        lookup.write_text(source)

    # Coze recursively drops fields absent from the declared schema. The only
    # free-form object here is the editor's __CLI__.args. Preserve just that
    # object, after common/default processing and only on the exact product.
    invocation = load.parents[1] / "service/tool/invocation_args.go"
    source = invocation.read_text()
    if "builder.Tool.ID == 9860016" not in source:
        marker = "return args, nil"
        if source.count(marker) != 2:
            raise ValueError("Coze invocation argument preparation has changed")
        source = source.replace(marker, """
        if builder.Tool.PluginID == 986 && builder.Tool.ID == 9860016 {
            if value,provided:=requestArgs["args"];provided {
                params,ok:=value.(map[string]any)
                if !ok {return nil,fmt.Errorf("cli_invoke args must be a JSON object")}
                if _,declared:=args.groupedKeySchema.BodyKeys["args"]; !declared {
                    return nil,fmt.Errorf("cli_invoke args is disabled in this binding")
                }
                if args.Body==nil {args.Body=map[string]any{}}
                args.Body["args"]=params
            }
        }
        return args, nil""", 1)
        invocation.write_text(source)

    adapter = llm.with_name("plugin.go")
    text = adapter.read_text()
    if "edaID" not in text:
        text = text.replace("type pluginInvokableTool struct {", "type pluginInvokableTool struct {\n edaID int64")
        adapter.write_text(text)
    text = llm.read_text()
    if "bindCLI(ctx," not in text:
        text = text.replace("for _, t := range toolMap {", "for toolID, t := range toolMap {")
        text = text.replace("inInvokableTools = append(inInvokableTools, newInvokableTool(t))", """
            wrapped := newInvokableTool(t)
            if req.PluginEntity.PluginID==986 {wrapped.(*pluginInvokableTool).edaID=toolID}
            inInvokableTools=append(inInvokableTools,wrapped)""")
        text = text.replace("tools = append(tools, SkillTools(c.SkillIDs)...)", """
        tools, cliGate, err := bindCLI(ctx,c.SkillIDs,tools)
        if err!=nil{return nil,err}
        tools = append(tools, SkillTools(c.SkillIDs)...)""")
        text = text.replace("reactConfig := react.AgentConfig{", """
        if cliGate!=nil{cliGate.ToolCallingChatModel=m; m=cliGate}
        reactConfig := react.AgentConfig{""")
        if "edaID=toolID" not in text or "cliGate.ToolCallingChatModel" not in text or "bindCLI(ctx," not in text:
            raise ValueError("Coze tool binding has changed")
        llm.write_text(text)

    text = llm.read_text()
    if "skill.cliGate" not in text:
        marker = "tools = append(tools, SkillTools(c.SkillIDs)...)"
        if text.count(marker)!=1:
            raise ValueError("Coze Skill tool binding has changed")
        text=text.replace(marker,marker+"""
        for _,t:=range tools{
            if skill,ok:=t.(*skillTool);ok{skill.cliGate=cliGate}
        }""")
        llm.write_text(text)

    text = callbacks.read_text()
    if "w.finishCLI(ctx)" not in text:
        # Clean up the root task once. A suspended workflow still owns its sessions.
        for method in ("OnEnd(", "OnEndWithStreamOutput("):
            start = text.index("func (w *WorkflowHandler) " + method)
            pos = text.index("w.ch <- e", text.index("WorkflowSuccess,", start))
            text = text[:pos] + "w.finishCLI(ctx)\n" + text[pos:]
        start = text.index("func (w *WorkflowHandler) OnError(")
        pos = text.index("if errors.Is(err, context.Canceled)", start)
        text = text[:pos] + "w.finishCLI(ctx)\n" + text[pos:]
        callbacks.write_text(text)
