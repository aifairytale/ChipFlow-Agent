"""Install the independent registry into pinned Coze Studio 0.5.1 Web assets."""
import hashlib
import subprocess
from pathlib import Path

CHUNKS = ("5752.82071ecb.js", "8462.afea01dd.js", "3986.fa7e878b.js", "7830.fe28ce7d.js", "4769.1e24295f.js", "1663.54c7c2a9.js", "5512.cffcca82.js", "7346.04f7bf5e.js", "7993.0525605a.js")


def replace(src, old, new):
    if src.count(old) != 1:
        raise ValueError("Unsupported Coze Web bundle at " + old)
    return src.replace(old, new)


def patch(name, src):
    # Preserve each native API row, its version checks and single-item actions.
    panels = {CHUNKS[4]: ("ey","f","j","L"), CHUNKS[1]: ("eb","_","w","Z"),
              CHUNKS[3]: ("e_","m","C","L")}
    panels.update({n: ('ey','h','k','L') for n in CHUNKS[5:]})
    if name in panels:
        rows, plugin, visible, market = panels[name]
        start = f'children:null=={rows}?void 0:{rows}.map(e=>'
        src = replace(src,start,f'children:null=={rows}?void 0:window.ChipFlowLibrary.ToolGroups.panel({plugin},{rows},{visible}&&(!{market}||["986","987"].includes(String({plugin}.id))),e=>')
    if name == CHUNKS[0]:
        # Keep the workflow's native model service and the useModels hook in sync
        # with supplier edits, including edits made in a second tab.
        src = replace(src, 'yield t.modelsService.load();try{yield t.triggerService.load()}',
                      'yield window.ChipFlowLibrary.ModelSync.load(t.modelsService,t.context);try{yield t.triggerService.load()}')
        src = replace(src, 'class c{load(){var e=this;return(0,o._)(function*(){if(e.globalState.readonly&&e.globalState.spaceId===d.RV6)',
                      'class c{load(cfRefresh=false){var e=this;return(0,o._)(function*(){if(e.globalState.readonly&&e.globalState.spaceId===d.RV6)')
        src = replace(src, 'e.models=yield(0,s.G)({info:e.globalState.info,spaceId:e.globalState.spaceId,document:e.document,isBindDouyin:e.globalState.isBindDouyin})',
                      'e.models=yield(0,s.G)({cfRefresh,info:e.globalState.info,spaceId:e.globalState.spaceId,document:e.document,isBindDouyin:e.globalState.isBindDouyin})')
        src = replace(src, 't.getModels())&&void 0!==e?e:[]);return(0,h.useEffect)(()=>{var e=n.onDependencyChange',
                      't.getModels())&&void 0!==e?e:[]);window.ChipFlowLibrary.ModelSync.useUpdates(h,t,r);return(0,h.useEffect)(()=>{var e=n.onDependencyChange')
        # Reuse the built-in plugin picker and cards. Only EasyEDA EPRJ3 gets
        # grouped selection in the external Agent; keep its other rows as-is.
        src = replace(src, 'o.map(e=>{var t,n,o,r=null==w?void 0:null===(t=w.plugin_detail_map)',
                      'window.ChipFlowLibrary.ToolGroups.bound(O,e.external,f.workflowId+"/"+g.id,o,w,(e,cfTitle,cfRemove)=>{var t,n,o,r=null==w?void 0:null===(t=w.plugin_detail_map)')
        # Reuse IconCozTrashCan and Tooltip from the native IconNameDescCard.
        src = replace(src, 'setting:e.fc_setting,onChange:S(e)}))})}),null===(i=d.workflowFCParam)',
                      'setting:e.fc_setting,onChange:S(e)}))})},{value:d,onChange:u,readonly:h,TrashIcon:V.dVD,Tooltip:R.u}),null===(i=d.workflowFCParam)')
        # The grouped card has a persistent remove action. Suppress only its
        # duplicate hover icon, keeping native params, copy and settings.
        src = replace(src, 'title:i,pasteTitle:null==a?void 0:a.name',
                      'title:cfTitle||i,pasteTitle:cfTitle||(null==a?void 0:a.name),className:cfTitle?"cf-bound-card":void 0,showDeleteBtn:!cfRemove')
        src = replace(src, 'nameSuffix:l,readonly:d,className:c,descriptionTooltipPosition:"bottom"',
                      'nameSuffix:l,readonly:d,className:c,showDeleteBtn:e.showDeleteBtn,descriptionTooltipPosition:"bottom"')
        src = replace(src, 'if(e===tx.Plugin)null==u||u((0,D._)((0,c._)({},d),{pluginFCParam:{pluginList:t}}))',
                      'if(e===tx.Plugin)null==u||u((0,D._)((0,c._)({},d),{pluginFCParam:{...d.pluginFCParam,pluginList:t}}))')
        src = replace(src, 'children:C.content}', 'children:window.ChipFlowLibrary.ToolGroups.provider(O,C.content,{external:e.external,list:v?.pluginFCParam?.pluginList||[],check:(id,version)=>w.addApiCheck(id,version),isDraft:ty.rK,change:list=>c(tx.Plugin,list)})}')
    if name in CHUNKS[5:]:
        return src
    if name.startswith("index~0."):
        anchor='dataTestId:"layout_avatar_profile-settings"}'
        return replace(src,anchor,anchor+',{prefixIcon:(0,a.jsx)("svg",{width:"1em",height:"1em",viewBox:"0 0 24 24",fill:"none",stroke:"currentColor",strokeWidth:1.8,strokeLinejoin:"round","aria-hidden":true,children:(0,a.jsx)("path",{d:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"})}),title:"管理后台",onClick:()=>window.open("/admin/#model-management","_blank","noopener"),dataTestId:"layout_avatar_admin"}')
    if name in (CHUNKS[4], CHUNKS[1]):
        old,react,hidden,visible=("N","n","I","M") if name==CHUNKS[4] else ("k","i","E","N")
        src=replace(src,old+",{hidden:"+hidden+",disabled:",f"e.cfWorkflow?window.ChipFlowLibrary.ModelGroups:{old},{{React:{react},opened:{visible},hidden:"+hidden+",disabled:")
    if name.startswith('index~'):
        return replace(src,'t(e,t,a){return o.oc.t(e,t,a)}','t(e,t,a){const v=o.oc.t(e,t,a);return typeof v==="string"?v.replace(/(?<!工具)插件/g,"工具插件"):v}')
    if name == CHUNKS[4]:
        return replace(src, 'a.JsonStringify="58"', 'a.ExternalAgent="905",a.JsonStringify="58"')
    if name == CHUNKS[3]:
        src = replace(src, 'children:t.name}),t.publish_status===E.Published?',
                      'children:t.name}),[905,906].includes(t.res_type)?(0,l.jsx)(window.ChipFlowLibrary.Status,'
                      '{React:c,jsx:l.jsx,Check:S.nAC,row:t},t.res_id):t.publish_status===E.Published?')
        src = replace(src, 's.JsonStringify="58"', 's.ExternalAgent="905",s.JsonStringify="58"')
        src = replace(src, 'q({spaceId:s});var T=(0,g.Z)',
            'q({spaceId:s});u=[...u,window.ChipFlowLibrary.config(l.jsx,x.v2,s,()=>T.reload(),x.iA.TableAction),window.ChipFlowLibrary.skillConfig(l.jsx,x.v2,s,()=>T.reload(),x.iA.TableAction),window.ChipFlowLibrary.providerConfig(l.jsx,x.v2,s,()=>T.reload(),x.iA.TableAction)];var T=(0,g.Z)')
        src = replace(src, 'var t=yield _.Js.LibraryResourceList(u.reduce',
            'const cfRows=e?[]:(yield Promise.all([window.ChipFlowLibrary.resources(s,f),window.ChipFlowLibrary.skillRows(s,f),window.ChipFlowLibrary.providerRows(s,f)].map(v=>v.catch(()=>[])))).flat();'
            'if([905,906,907].includes(f.res_type_filter?.[0]))return {list:cfRows,hasMore:false};'
            'var t=yield _.Js.LibraryResourceList(u.reduce')
        return replace(src, 'space_id:s,size:15})));return{list:(null==t?void 0:t.resource_list)||[],',
                      'space_id:s,size:15})));return{list:cfRows.concat(t?.resource_list||[]),')
    if name == CHUNKS[0]:
        src = replace(src, 'g=Object.values(m.ny),h=yield', 'g=Array.from(new Set([...Object.values(m.ny),"905"])),h=yield')
        src = replace(src, 'l.forEach(e=>{e[_]&&t.nodeTemplateMap.set',
                      'l.forEach(e=>{if(String(e[_])==="905")e={...e,icon_url:"/cf-agent.svg",color:"#5149DA"};e[_]&&t.nodeTemplateMap.set')
        src = replace(src, '32448:function(e,t,n){n.d(t,{p:()=>j,s:()=>k})',
                      '32448:function(e,t,n){n.d(t,{p:()=>j,s:()=>k,agent:()=>externalAgent})')
        # Keep the native user prompt editor and its input-variable completion for DSH.
        src = replace(src, 'header:_.o.t("workflow_detail_llm_prompt"),tooltip:_.o.t("workflow_detail_llm_prompt_tooltip"),required:u',
                      'header:e.cfSystem?"系统提示词":_.o.t("workflow_detail_llm_prompt"),tooltip:e.cfSystem?"设定 DSH 的角色与要求，支持引用输入变量。":_.o.t("workflow_detail_llm_prompt_tooltip"),required:!e.cfSystem&&u')
        src = replace(src, 'placeholder:_.o.t("workflow_detail_llm_prompt_content"),maxLength:500',
                      'placeholder:_.o.t(e.cfSystem?"workflow_detail_llm_sys_prompt_content":"workflow_detail_llm_prompt_content"),maxLength:e.cfSystem?16384:500')
        registry = Path(__file__).with_name("node-ui.js").read_text(encoding="utf8")
        binding = """
const externalAgent=components=>createExternalAgent({...components,
 settingsUI:()=>n("392646").external,React:n("455069"),jsx:l.jsx,Field:a.gN,formats:r.B5l,outputTip:u.o.t("workflow_detail_llm_output_tooltip"),Form:c.X_,useForm:a.cI,Outputs:n("594073").y,
 useReadonly:g.j,stringType:r.owu.String,nanoid:v.x0,
 effects:b.effect,meta:j.meta,trigger:a.C$.onChange
});
"""
        src = replace(src, 'formMeta:b};function k(){return(0,l.jsxs)(l.Fragment',
                      'formMeta:b};\n'+registry+'\n'+binding+'function k(){return(0,l.jsxs)(l.Fragment')
        src = replace(src, 'header:_.o.t("chatflow_agent_skill_name")', 'header:"工具"')
        src = replace(src, 'title:_.o.t("wf_chatflow_155")', 'title:skill?"暂未配置技能":"暂未配置工具"')
        src = replace(src, '!c&&(c=tk(d));', '!c&&(c=tk(d.filter(item=>item.name?.trim())));')
        # Share the LLM field array renderer, validation rules and error setter.
        start = src.index('(0,p.jsx)(m.F2,{name:"$$input_decorator$$.inputParameters",defaultValue:[{name:"input"')
        end = src.index(',r?null:(0,p.jsx)(e9,{}),', start)
        block = src[start:end]
        src = replace(src, block, '(0,p.jsx)(SharedSkillField,{}),(0,p.jsx)(SharedAgentInputs,{isChatflow:o})')
        src = replace(src, 'e9=()=>{var e,t,n,o=(e=e1(),', 'e9=({external=false})=>{var e,t,n,o=external?[u.owu.Image]:(e=e1(),')
        src = replace(src,'y={nodeMeta:null==e?void 0:e.nodeMeta,$$input_decorator$$:', 'y={skillIds:e?.inputs?.skillIds||[],nodeMeta:null==e?void 0:e.nodeMeta,$$input_decorator$$:')
        src = replace(src,'llmParam:s,fcParam:function(e){','llmParam:s,skillIds:e.skillIds,fcParam:function(e){')
        src = replace(src,'!(t&&n.isFunctionCallModel(t))),x=y?', '!e.external&&!(t&&n.isFunctionCallModel(t))),x=y?')
        src = replace(src,'(nZ,{boundSkills:d,onSkillsChange:', '(nZ,{external:e.external,boundSkills:d,onSkillsChange:')
        src = replace(src,'}})})})]})}]}})},nZ=e=>', '}})})})]})}].filter(item=>!e.external||item.tabPaneProps.itemKey!==tx.Knowledge)}})},nZ=e=>')
        src = replace(src, 'function nx(){return', 'function nx({skill}={}){return')
        # One native modal, including a Skills tab. The separate + buttons select its opening tab.
        src = replace(src,'[N,S]=(0,O.useState)(tx.Plugin);var C=', '[N,S]=(0,O.useState)(tx.Plugin);(0,O.useEffect)(()=>{if(u)S(e.openSkills?"cfSkills":tx.Plugin)},[u,e.openSkills]);var C=')
        src = replace(src,'{tabPaneProps:{tab:_.o.t("Datasets"),itemKey:tx.Knowledge}', '{tabPaneProps:{tab:"Skills",itemKey:"cfSkills"},content:(0,p.jsx)(window.ChipFlowLibrary.SkillPane,{form:e.cfForm,css:nM.Z,React:O,jsx:p.jsx})},{tabPaneProps:{tab:_.o.t("Datasets"),itemKey:tx.Knowledge}')
        src = replace(src, 'nZ=e=>{var[t,n]=(0,O.useState)(!1);return', 'nZ=e=>{var[t,n]=(0,O.useState)(!1);const form=(0,m.cI)(),key=(0,L.j1)().workflowId+"/"+(0,m.PF)().id;(0,O.useEffect)(()=>{const tabs=window.ChipFlowLibrary.skillTabs,open=()=>n("skills");tabs.set(key,open);return ()=>{if(tabs.get(key)===open)tabs.delete(key)}},[key]);return')
        src = replace(src,'(nF,(0,c._)({visible:t,onCancel:()=>n(!1)},e))','(nF,(0,c._)({visible:!!t,cfForm:form,openSkills:t==="skills",onCancel:()=>n(!1)},e))')
        shared = """SharedAgentInputs=({isChatflow:o=false})=>{const t=(0,m.cI)(),n=(0,T.j)();return """+block+"""},
        SharedSkillField=()=>{const readonly=(0,T.j)(),tabKey=(0,L.j1)().workflowId+"/"+(0,m.PF)().id;return (0,p.jsx)(m.gN,{name:"skillIds",children:({field})=>(0,p.jsx)(window.ChipFlowLibrary.SkillBlock,{React:O,jsx:p.jsx,Block:eT.E,Empty:nx,Card:nN,Button:R.hU,Plus:V.PwN,readonly,field,tabKey})})},
        agentRegistry=ls.agent({Block:eT.E,useWorkflow:L.j1,Tools:nR,SkillField:SharedSkillField,Inputs:SharedAgentInputs,Vision:e9,Prompt:tD,llm:nB}),
        ss=[agentRegistry,ls.p,lr.P,"""
        return replace(src, 'ss=[ls.p,lr.P,', shared)
    if name == CHUNKS[1]:
        src = replace(src, '[n.nyy.JsonStringify]:!0', '"905":!0,[n.nyy.JsonStringify]:!0')
        return replace(src, 'l.JsonStringify="58"', 'l.ExternalAgent="905",l.JsonStringify="58"')
    src=replace(src,'a.q2,{enableJumpDetail:!1,className:l()(s.Z.select,t)','a.q2,{cfWorkflow:true,enableJumpDetail:!1,className:l()(s.Z.select,t)')
    panel = Path(__file__).with_name('model-panel.js').read_text(encoding='utf8')
    for filename in ("teamo/panel.js", "dsh-permissions.js", "agent-panel.js"):
        panel += "\n" + (Path(__file__).parent / filename).read_text(encoding="utf8")
    src=replace(src,'392646:function(e,t,n){n.d(t,{q:()=>M})','392646:function(e,t,n){n.d(t,{q:()=>M,external:()=>WorkflowModelSettings.External})')
    src = replace(src, 'Z=u.Gu0.Balance,M=e=>', 'WorkflowModelSettings=(()=>{'+panel+';return {Panel:WorkflowModelSettings,Popover:SettingsPopover,External:{Button:AgentOptionsButton,Session:AgentSessionPanel}}})(),Z=u.Gu0.Balance,M=e=>')
    src = replace(src, '(0,l.jsx)(p.J2,{autoAdjustOverflow:w||!1,className:"rounded-md w-[660px]"', '(0,l.jsx)(WorkflowModelSettings.Popover,{autoAdjustOverflow:w||!1,className:"rounded-md w-[660px]"')
    src = replace(src, 'content:(0,l.jsx)(D,{id:P.id,defaultValue:T,value:E,', 'content:(0,l.jsx)(WorkflowModelSettings.Panel,{id:P.id,defaultValue:T,value:E,')
    src = replace(src, 't=eR.o.t("debug_skills")', 't="工具"')
    src = replace(src, 'r=[o.nyy.Code,o.nyy.LLM,o.nyy.Api', 'r=["905",o.nyy.Code,o.nyy.LLM,o.nyy.Api')
    src = replace(src, 'c={[o.nyy.LLM]:{timeout:', 'c={"905":{timeout:{default:180000,max:1230000,init:1230000}},[o.nyy.LLM]:{timeout:')
    logo = '(0,r.jsx)(N.q,{className:I.Z.logo,nodeId:$.id,size:24,alt:"logo"})'
    src = replace(src, logo,
                  '!ev&&String($.flowNodeType)==="905"?(0,r.jsx)(window.ChipFlowLibrary.NodeLogo,{React:l,jsx:r.jsx,node:$,formData:d.Ps,css:I.Z.logo}):'
                  '$.flowNodeType===v.ny.LLM?(0,r.jsx)(window.ChipFlowLibrary.LLMLogo,{React:l,form:$.getData(d.Ps),useModels:w.C5,css:I.Z.logo,fallback:'+logo+'}):'+logo)
    src = replace(src, 'C=null!==(n=null===(t=(0,d.G2)(f.we))||void 0===t?void 0:t.getModels())&&void 0!==n?n:[],S=(0,a.useMemo)',
                  'C=window.ChipFlowLibrary.ModelSync.useModels(a,(0,d.G2)(f.we)).filter(model=>model.name?.trim()),S=(0,a.useMemo)')
    # A save can happen well within React Query's three-second stale period.
    src = replace(src, 'document:o,isBindDouyin:l}=e;try{return yield v.fetchQuery({queryKey:["llm-model"]',
                  'document:o,isBindDouyin:l,cfRefresh}=e;try{return yield v.fetchQuery({queryKey:["llm-model",n,l,t?.workflow_id,window.ChipFlowLibrary.ModelSync.revision]')
    src = replace(src, 'return i.kg.error({error:e,eventName:"api/bot/get_type_list fetch error"}),(0,a.Tbq)(Error(s.o.t("workflow_detail_error_message",{msg:"fetch error"}))),[]',
                  'i.kg.error({error:e,eventName:"api/bot/get_type_list fetch error"});(0,a.Tbq)(Error(s.o.t("workflow_detail_error_message",{msg:"fetch error"})));if(cfRefresh)throw e;return []')
    src = replace(src, 'var{event:t,nodeTemplate:n}=e,{type:a}=n;if((0,g.a1)(n)', '''
        var{event:t,nodeTemplate:n}=e,{type:a}=n;
        if(a==="905"){
          if(Z.current)return;
          Z.current=true;
          try {
            z?.({...N,isDrag:false});
            const space=String(new URLSearchParams(location.search).get("space_id")||location.pathname.split("/")[2]||I.spaceId||"");
            const row=yield window.ChipFlowLibrary.chooseAgent(space);
            if(row){
              const nodeJSON={data:{
                nodeMeta:{title:V.createUniqTitle("外部 Agent"),description:"调用资源库中的 A2A Agent",icon:"/cf-agent.svg"},
                inputs:{externalAgentId:row.res_id,inputParameters:[{name:"task"}]}
              }};
              yield T({nodeType:a,selectEvent:t,nodeJSON});
              Z.current=false;
              G();
            }
          }finally{Z.current=false}
          return;
        }
        if((0,g.a1)(n)''')
    return replace(src, '[eM.nyy.JsonStringify]:rZ.s', '"905":rZ.s,[eM.nyy.JsonStringify]:rZ.s')


def write_web_asset(path, data):
    # Nginx workers read these public bind mounts as a non-root user.
    # Keep the caller's umask in force for backups, keys and other files.
    path.write_bytes(data)
    path.chmod(0o644)


def node_mounts(versions, webroot):
    directory = webroot + "/static/js/async/"
    mounts = []
    for name in (*CHUNKS,'index~0.7326c27f.js','index~2.1453ac4f.js'):
        directory = webroot + ('/static/js/' if name.startswith('index~') else '/static/js/async/')
        original = versions / ("original-" + name)
        if not original.exists():
            contents = subprocess.check_output(["docker","exec","coze-web","cat",directory+name])
            patch(name, contents.decode())
            original.write_bytes(contents)
        result = patch(name, original.read_text()).encode()
        dest = versions / ("node-" + hashlib.sha256(result).hexdigest()[:12] + "-" + name)
        write_web_asset(dest, result)
        mounts.append(str(dest)+":"+directory+name+":ro")
    svg=Path(__file__).with_name("agent.svg").read_bytes()
    icon=versions/("agent-"+hashlib.sha256(svg).hexdigest()[:12]+".svg")
    write_web_asset(icon, svg)
    mounts.append(str(icon)+":"+webroot+"/cf-agent.svg:ro")
    return mounts
