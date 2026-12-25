"""Install one EPRJ3 product in the pinned Studio source without mixing it into EasyEDA CLI."""
from pathlib import Path

import eprj3_plugin


def install(base, replace_once):
    here = Path(__file__).resolve().parent
    domain = base.parent / "externalagents"
    plugin = base.parent / "plugin"
    tool_dir = plugin / "service/tool"
    conf = plugin / "conf"
    eprj3_plugin.install(conf, tool_dir)
    for folder, name in [(domain, "eprj3.go"), (domain, "eprj3_test.go"),
                         (base / "internal/nodes/externalagent", "eprj3_binding_test.go"),
                         (tool_dir, "eprj3_plugin.go"), (conf, "eprj3_test.go")]:
        source = "eprj3_catalog_test.go" if folder == conf else name
        (folder / name).write_bytes((here / source).read_bytes())

    load = conf / "load_plugin.go"
    src = load.read_text()
    if "chipflowEPRJ3Meta" not in src:
        src = replace_once(src, "type pluginProductMeta struct {", """//go:embed eprj3_meta.json
var chipflowEPRJ3Meta []byte
//go:embed eprj3_api.json
var chipflowEPRJ3API []byte

type pluginProductMeta struct {""")
        src = replace_once(src, "pluginProducts = make(map[int64]*PluginInfo, len(pluginsMeta))", """var eprj3 []*pluginProductMeta
    if err = yaml.Unmarshal(chipflowEPRJ3Meta,&eprj3); err!=nil {return err}
    reservedEPRJ3:=make(map[int64]bool)
    for _,t:=range eprj3[0].Tools{reservedEPRJ3[t.ToolID]=true}
    for _,item:=range pluginsMeta{
        if item.PluginID==987{return fmt.Errorf("reserved EPRJ3 plugin id 987 is already used")}
        for _,t:=range item.Tools{if reservedEPRJ3[t.ToolID]{return fmt.Errorf("reserved EPRJ3 tool id %d is already used", t.ToolID)}}
    }
    pluginsMeta=append(pluginsMeta,eprj3...)
    pluginProducts = make(map[int64]*PluginInfo, len(pluginsMeta))""")
        src = replace_once(src, "_doc, err = loader.LoadFromFile(docPath)" if "_doc, err = loader.LoadFromFile(docPath)" in src
                           else "_doc,err=loader.LoadFromFile(docPath)",
                           "if m.PluginID==987{_doc,err=loader.LoadFromData(chipflowEPRJ3API)}else{_doc,err=loader.LoadFromFile(docPath)}")
        load.write_text(src)

    # The plugin service cannot import workflow/internal. Capture the actual running
    # node's identity at the two shared call sites (including resumed executions).
    scope = base / "internal/execute/context.go"
    if "func WithEPRJ3Scope(" not in scope.read_text():
        scope.write_text(scope.read_text() + """
func WithEPRJ3Scope(ctx context.Context) context.Context {
    if c:=GetExeCtx(ctx); c!=nil && c.RootWorkflowBasic!=nil {
        return externalagents.WithEPRJ3Scope(ctx,c.ExeCfg.Operator,c.RootWorkflowBasic.SpaceID)
    }
    return ctx
}
""")
    for target, marker in (("llm/plugin.go", "return p.pluginInvokableTool.PluginInvoke(ctx,"),
                           ("plugin/plugin.go", "result, err := ExecutePlugin(ctx,")):
        path = base / "internal/nodes" / target
        text = path.read_text()
        if "execute.WithEPRJ3Scope(" not in text:
            path.write_text(replace_once(text, marker, marker.replace("(ctx,", "(execute.WithEPRJ3Scope(ctx),")))

    # v0.5.1's MGetVersionTools only searches the custom plugin DB. Built-in
    # products live in the online catalog, even when a picker serialized a version.
    lookup = base / "plugin/plugin.go"
    src = lookup.read_text()
    if "pluginID == 987" not in src:
        src = replace_once(src, "pluginID := pluginEntity.PluginID", """pluginID := pluginEntity.PluginID
    if pluginID == 987 {
        copy := *pluginEntity
        copy.PluginVersion = nil
        pluginEntity = &copy
    }""")
    # A published product has no draft table, including when a canvas uses "0"
    # to mean latest. Match both the tool details query and the invocation path.
    draft = 'req.IsDraft || (req.PluginEntity.PluginVersion != nil && *req.PluginEntity.PluginVersion == "0")'
    published = 'req.PluginEntity.PluginID != 987 && (' + draft + ')'
    if published not in src:
        if src.count("isDraft := " + draft) != 2:
            raise ValueError("Unexpected workflow plugin lookup")
        src = src.replace("isDraft := " + draft, "isDraft := " + published)
    lookup.write_text(src)
