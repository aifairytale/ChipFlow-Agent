"""Apply the node to the pinned Coze v0.5.1 source tree; never touch running binaries."""

import sys
from pathlib import Path

base = Path(sys.argv[1]) / "backend/domain/workflow"
path = base / "entity/node_meta.go"
adapter = base / "internal/canvas/adaptor/to_schema.go"
pkg = base / "internal/nodes/externalagent"
pkg.mkdir(exist_ok=True)
for name in ["agent.go", "agent_sessions.go", "agent_test.go"]:
    (pkg / name).write_bytes((Path(__file__).parent / name).read_bytes())


def replace_once(s, old, new):
    if s.count(old) != 1:
        raise ValueError("unexpected Coze revision: " + old)
    return s.replace(old, new)


s = path.read_text()
if "NodeTypeExternalAgent" not in s:
    if any(
        line.strip().startswith("ID:") and line.split(":")[1].strip() == "905,"
        for line in s.splitlines()
    ):
        raise ValueError("duplicate node ID")
    s = replace_once(
        s,
        'NodeTypeCodeRunner                 NodeType = "CodeRunner"',
        '''NodeTypeExternalAgent NodeType = "ExternalAgent"
 NodeTypeCodeRunner NodeType = "CodeRunner"''',
    )
    s = replace_once(
        s,
        "NodeTypeCodeRunner: {",
        """NodeTypeExternalAgent: {
 ID:905, Key:NodeTypeExternalAgent, DisplayKey:"ExternalAgent",
 Name:"外部 Agent", Category:"", Desc:"调用资源库中的 A2A Agent",
 Color:"#2166CF", IconURI:"default_icon/workflow_icon/icon-code.jpg",
 ExecutableMeta:ExecutableMeta{PreFillZero:true,PostFillNil:true},
 EnUSName:"External Agent", EnUSDescription:"Run an A2A agent.",
 },
 NodeTypeCodeRunner: {""",
    )
    path.write_text(s)
s = path.read_text()
if 'Name: "外部 Agent", Category: "logic"' in s:
    path.write_text(replace_once(s, 'Name: "外部 Agent", Category: "logic"', 'Name: "外部 Agent", Category: ""'))
s = adapter.read_text()
if "externalagent.IsAgent" in s:
    start = s.index("if et == entity.NodeTypeCodeRunner && externalagent.IsAgent(n)")
    s = s[:start] + s[s.index("na, ok := nodes.GetNodeAdaptor(et)",start):]
    adapter.write_text(s)
canvas = base / "entity/vo/canvas.go"
dto = canvas.read_text()
if "ExternalAgentID" not in dto:
    canvas.write_text(replace_once(dto, "type Inputs struct {", 'type Inputs struct {\n ExternalAgentID string `json:"externalAgentId,omitempty"`'))
dto = canvas.read_text()
if "ExternalAgentFormat" not in dto:
    canvas.write_text(replace_once(dto, "type Inputs struct {", 'type Inputs struct {\n ExternalAgentFormat string `json:"externalAgentFormat,omitempty"`'))
if "entity.NodeTypeExternalAgent" not in s:
    line = '"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/nodes/code"'
    s = replace_once(s, line, line + "\n" + line.replace('/code"', '/externalagent"'))
    s = replace_once(
        s,
        "nodes.RegisterNodeAdaptor(entity.NodeTypeCodeRunner,",
        """nodes.RegisterNodeAdaptor(entity.NodeTypeExternalAgent, func() nodes.NodeAdaptor {
 return &externalagent.Config{}
 })
 nodes.RegisterNodeAdaptor(entity.NodeTypeCodeRunner,""",
    )
    adapter.write_text(s)

here = Path(__file__).parent
domain = base.parent / "externalagents"
domain.mkdir(exist_ok=True)
for filename in ("a2a.go","a2a_options.go","a2a_test.go","dsh.go","dsh_test.go","sessions.go","sessions_test.go"):
    if (here / filename).exists():
        (domain / filename).write_bytes((here / filename).read_bytes())
router = base.parents[1] / "api/router"
(router / "external_agents.go").write_bytes((here / "routes.go").read_bytes())
register = router / "register.go"
src = register.read_text()
if "registerAgents(r)" not in src:
    register.write_text(replace_once(src, "coze.Register(r)", "coze.Register(r)\n registerAgents(r)"))

# Extract the pinned LLM prompt builder once so both nodes use the same code.
llm = base / "internal/nodes/llm/llm.go"
src = llm.read_text()
if "func OutputGuidance(" not in src:
    start = src.index("\tformat := c.OutputFormat\n\tif format == FormatJSON")
    end = src.index("\n\tif knowledgeRecallConfig != nil", start)
    body = src[start:end].replace("format := c.OutputFormat", "").replace("ns.OutputTypes", "fields")
    body = body.replace("userPrompt := c.UserPrompt", 'userPrompt := ""').replace("return nil, err", 'return format, "", err')
    src = src[:start] + """	format, guidance, guidanceErr := OutputGuidance(c.OutputFormat, ns.OutputTypes)
	if guidanceErr != nil { return nil, guidanceErr }
	userPrompt := c.UserPrompt + guidance
""" + src[end:]
    llm.write_text(src + """
// OutputGuidance returns the effective format and the suffix for the user message.
func OutputGuidance(format Format, fields map[string]*vo.TypeInfo) (Format, string, error) {
""" + body + """	return format, userPrompt, nil
}
""")
dto = canvas.read_text()
if "ExternalAgentImages" not in dto:
    canvas.write_text(replace_once(dto, "type Inputs struct {", 'type Inputs struct {\n ExternalAgentImages []string `json:"externalAgentImages,omitempty"`'))

builder = base.parents[1] / "bizpkg/llm/modelbuilder"
(builder / "flash.go").write_bytes((here / "flash.go").read_bytes())
deepseek = builder / "deepseek.go"
src = deepseek.read_text()
if ' || base.Model != "deepseek-flash"' in src:
    deepseek.write_text(src.replace(' || base.Model != "deepseek-flash"', ''))
if "d.flash(ctx" not in src:
    deepseek.write_text(replace_once(src, "return deepseek.NewChatModel(ctx, conf)", """text, err := deepseek.NewChatModel(ctx, conf)
    if err != nil {return text, err}
    return d.flash(ctx,params,text)"""))

dto = canvas.read_text()
if "ExternalAgentPrompt" not in dto:
    canvas.write_text(replace_once(dto, "type Inputs struct {", 'type Inputs struct {\n ExternalAgentPrompt *string `json:"externalAgentPrompt,omitempty"`'))
for file in (base / "entity/vo/modelmgr.go", builder / "llm_params.go"):
    src = file.read_text()
    if "FlashEffort" not in src:
        src = replace_once(src, "type LLMParams struct {", 'type LLMParams struct {\n FlashEffort string `json:"flashEffort,omitempty"`')
        if file.name == "modelmgr.go":
            src = replace_once(src, "m := modelbuilder.LLMParams{", "m := modelbuilder.LLMParams{\n FlashEffort:l.FlashEffort,")
        file.write_text(src)
src = llm.read_text()
if 'case "flashEffort":' not in src:
    src = replace_once(src, 'case "temperature":', """case "flashEffort":
            p.FlashEffort,_=param.Input.Value.Content.(string)
        case "temperature":""")
    # Align transport JSON mode with the single-string prompt fallback.
    src = replace_once(src, "chatModel, info, err = modelbuilder.BuildModelByID(ctx, c.LLMParams.ModelType, c.LLMParams.ToModelBuilderLLMParams())", """requestParams:=c.LLMParams.ToModelBuilderLLMParams()
    if c.OutputFormat==FormatJSON && len(ns.OutputTypes)==1 {
        for _,field:=range ns.OutputTypes {if field.Type==vo.DataTypeString {
            plain:=vo.LLMParams{ResponseFormat:vo.ResponseFormatText}
            requestParams.ResponseFormat=plain.ToModelBuilderLLMParams().ResponseFormat
        }}
    }
    chatModel, info, err = modelbuilder.BuildModelByID(ctx, c.LLMParams.ModelType, requestParams)""")
    llm.write_text(src)

for file in (base / "entity/vo/modelmgr.go", builder / "llm_params.go"):
    src = file.read_text()
    if "FlashOptions" not in src:
        src = replace_once(src, "type LLMParams struct {", 'type LLMParams struct {\n FlashOptions string `json:"flashOptions,omitempty"`')
        if file.name == "modelmgr.go":
            src = replace_once(src, "m := modelbuilder.LLMParams{", "m := modelbuilder.LLMParams{\n FlashOptions:l.FlashOptions,")
        file.write_text(src)
src=llm.read_text()
if 'case "flashOptions":' not in src:
    llm.write_text(replace_once(src, 'case "flashEffort":', """case "flashOptions":
            p.FlashOptions,_=param.Input.Value.Content.(string)
        case "flashEffort":"""))
for name in ("flash_options.go","flash_options_test.go"):
    (builder / name).write_bytes((here / name).read_bytes())

for name in ("skills.go","skills_test.go"):
    (domain/name).write_bytes((here/name).read_bytes())
dto=canvas.read_text()
if "SkillIDs" not in dto:
    canvas.write_text(replace_once(dto,"type Inputs struct {",'type Inputs struct {\n SkillIDs []string `json:"skillIds,omitempty"`'))
src=llm.read_text()
if "func BoundTools(" not in src:
    start=src.index("\t\tif fcParams.WorkflowFCParam != nil {")
    end=src.index("\t\tif fcParams.KnowledgeFCParam != nil",start)
    block=src[start:end]
    src=src[:start]+"""        tools,toolsReturnDirectly,err=BoundTools(ctx,fcParams)
        if err!=nil{return nil,err}
""" +src[end:]+"""
func BoundTools(ctx context.Context,fcParams *vo.FCParam)([]tool.BaseTool,map[string]bool,error){
 var tools []tool.BaseTool
 var toolsReturnDirectly map[string]bool
"""+block.replace("return nil,","return nil,nil,")+"""
 return tools,toolsReturnDirectly,nil
}
"""
    src=replace_once(src,"type Config struct {","type Config struct {\n SkillIDs []string")
    src=replace_once(src,"param := n.Data.Inputs.LLMParam","c.SkillIDs=n.Data.Inputs.SkillIDs\n param := n.Data.Inputs.LLMParam")
    if src.count("template := newPrompts(sp, up, modelWithInfo)")!=2:raise ValueError("LLM templates changed")
    src=src.replace("template := newPrompts(sp, up, modelWithInfo)","template := newPrompts(sp, up, modelWithInfo)\n template.skills=c.SkillIDs")
    llm.write_text(src)
prompt=llm.with_name("prompt.go")
src=prompt.read_text()
if "externalagents.SkillPrompt" not in src:
    src=replace_once(src,"import (",'import (\n "github.com/coze-dev/coze-studio/backend/domain/externalagents"')
    src=replace_once(src,"type prompts struct {","type prompts struct {\n skills []string")
    src=replace_once(src,"if systemMsg == nil {", """if len(p.skills)>0{
        if exeCtx==nil||exeCtx.RootWorkflowBasic==nil{return nil,fmt.Errorf("missing skill execution scope")}
        instructions,e:=externalagents.SkillPrompt(exeCtx.ExeCfg.Operator,exeCtx.RootWorkflowBasic.SpaceID,p.skills)
        if e!=nil{return nil,e}
        if systemMsg==nil{systemMsg=schema.SystemMessage("")}
        if len(systemMsg.MultiContent)>0{
            systemMsg.MultiContent=append(systemMsg.MultiContent,schema.ChatMessagePart{Type:schema.ChatMessagePartTypeText,Text:instructions})
        }else{systemMsg.Content+="\\n"+instructions}
    }
    if systemMsg == nil {""")
    prompt.write_text(src)

# Skills use native Eino tools. Context is resolved by the running node, not at build time.
(domain/"probe_environment.py").write_bytes((here/"runtime"/"probe_environment.py").read_bytes())
for name in ("skills_bundle.go","skills_environment.go","skills_runtime.go","skills_runtime_test.go","native_runtime.go","native_runtime_test.go"):
    if (here/name).exists():
        (domain/name).write_bytes((here/name).read_bytes())
(llm.parent/"skill_tools.go").write_bytes((here/"skill_tools.go").read_bytes())
src=llm.read_text()
if "SkillTools(c.SkillIDs)" not in src:
    llm.write_text(replace_once(src,"if len(tools) > 0 {","tools = append(tools, SkillTools(c.SkillIDs)...)\n if len(tools) > 0 {"))
init=base.parents[1]/"application/workflow/init.go"
src=init.read_text()
if "externalagents.SkillStorage" not in src:
    src=replace_once(src,'import (','import (\n "github.com/coze-dev/coze-studio/backend/domain/externalagents"')
    init.write_text(replace_once(src,"SVC.TosClient = components.Tos","SVC.TosClient = components.Tos\n externalagents.SkillStorage = components.Tos"))

# Package the built-in catalog entry with this binary, preserving local plugin configurations.
plugin=base.parent/"plugin"
(plugin/"service/tool/eda_plugin.go").write_bytes((here/"eda_plugin.go").read_bytes())
conf=plugin/"conf"
for file in ("eda_meta.yaml","eda_api.yaml"):
    (conf/file).write_bytes((here/file).read_bytes())
load=conf/"load_plugin.go"
src=load.read_text()
if "chipflowEDAMeta" not in src:
    src=replace_once(src,'import (','import (\n _ "embed"')
    src=replace_once(src,'type pluginProductMeta struct {',"""//go:embed eda_meta.yaml
var chipflowEDAMeta []byte
//go:embed eda_api.yaml
var chipflowEDAAPI []byte

type pluginProductMeta struct {""")
    src=replace_once(src,'pluginProducts = make(map[int64]*PluginInfo, len(pluginsMeta))',"""var local []*pluginProductMeta
    if err = yaml.Unmarshal(chipflowEDAMeta,&local);err!=nil{return err}
    for _,item:=range pluginsMeta{
        if item.PluginID==986{return fmt.Errorf("reserved EasyEDA plugin id 986 is already used")}
        for _,t:=range item.Tools{if t.ToolID>=9860001 && t.ToolID<=9860021{return fmt.Errorf("reserved EasyEDA tool id is already used")}}
    }
    pluginsMeta=append(pluginsMeta,local...)
    pluginProducts = make(map[int64]*PluginInfo, len(pluginsMeta))""")
    src=replace_once(src,'_doc, err := loader.LoadFromFile(docPath)',"""var _doc *openapi3.T
        if m.PluginID==986{_doc,err=loader.LoadFromData(chipflowEDAAPI)}else{_doc,err=loader.LoadFromFile(docPath)}""")
    load.write_text(src)

# A root execution's variable store is shared by its branches and restored on resume.
# Flush persistent histories only on successful root completion, including streams.
(base/"entity/vo/agent_settings.go").write_bytes((here/"agent_settings.go").read_bytes())
dto=canvas.read_text()
if "ExternalAgentSettings" not in dto:
    canvas.write_text(replace_once(dto,"type Inputs struct {",'type Inputs struct {\n ExternalAgentSettings *ExternalAgentSettings `json:"externalAgentSettings,omitempty"`'))
context_file=base/"internal/execute/context.go"
src=context_file.read_text()
if "externalagents.SessionRun" not in src:
    src=replace_once(src,"import (",'import (\n "github.com/coze-dev/coze-studio/backend/domain/externalagents"')
    context_file.write_text(replace_once(src,"type AppVariables struct {","type AppVariables struct {\n AgentSessions externalagents.SessionRun"))
import eprj3_install
eprj3_install.install(base, replace_once)

callbacks=base/"internal/execute/callback.go"
src=callbacks.read_text()
if "AgentSessions.Commit" not in src:
    for marker in ["func (w *WorkflowHandler) OnEnd(", "func (w *WorkflowHandler) OnEndWithStreamOutput("]:
        block=src.index(marker)
        success=src.index("WorkflowSuccess,",block)
        send=src.index("w.ch <- e",success)
        if "func (" in src[block+len(marker):send]:
            raise ValueError("unexpected root workflow callback")
        src=src[:send]+"""if w.subWorkflowBasic==nil && c.AppVarStore!=nil {
            if err:=c.AppVarStore.AgentSessions.Commit(ctx);err!=nil{
                e.Type=WorkflowFailed
                e.Err=err
                logs.CtxErrorf(ctx,"failed to commit agent session: %v",err)
            }
        }
        """+src[send:]
    callbacks.write_text(src)
mgr = base.parents[1] / "bizpkg/config/modelmgr"
(mgr/"model-catalog.json").write_bytes((here/"model-catalog.json").read_bytes())
for name in ("providers.go","providers_test.go","admin_providers.go","compatible-providers.json"):
    (mgr/name).write_bytes((here/name).read_bytes())
getter=mgr/"model_get.go"
src=getter.read_text()
if "groupAdminModels(res, allModels)" not in src:
    start=src.index("func (c *ModelConfig) GetProviderModelList(")
    end=src.index("func (c *ModelConfig) GetAllModelList(",start)
    src=src[:start]+replace_once(src[start:end],"return res, nil","return groupAdminModels(res, allModels), nil")+src[end:]
if "providerDisabled(" not in src:
    src=src.replace("m := c.toModel(ctx, model)\n\t\tmodelList = append", "if providerDisabled(model) { continue }\n\t\tm := c.toModel(ctx, model)\n\t\tmodelList = append")
    src=replace_once(src,"return c.toModel(ctx, m), nil",'if providerDisabled(m) { return nil, fmt.Errorf("模型已停用") }\n\treturn c.toModel(ctx, m), nil')
    getter.write_text(src)
# Inventory synchronization must recognize disabled rows without enabling them.
if "workflowProviderIcon(q)" not in src:
    src = replace_once(src, "conn, err := decryptConn(ctx, q.Connection)",
                       "q.Provider.IconURL = workflowProviderIcon(q)\n\tconn, err := decryptConn(ctx, q.Connection)")
src=src.replace("getModelByID(ctx context.Context, modelID int64)", "getModelByID(ctx context.Context, modelID int64, duringSync ...bool)")
getter.write_text(src.replace("if providerDisabled(m) { return nil", "if len(duringSync)==0 && providerDisabled(m) { return nil"))
sync_file=mgr/"deprecate_model_get.go"
sync_file.write_text(sync_file.read_text().replace("c.getModelByID(ctx, old.ID)", "c.getModelByID(ctx, old.ID, true)"))

from install_cli import install_cli
install_cli(domain,llm,load,callbacks)

from install_teamo import install_teamo
install_teamo(base.parents[1])
