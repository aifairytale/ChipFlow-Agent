// Lives next to the LLM settings in the pinned model selector module. Reuse
// Coze's popover, radio group, selects and slider (including the read-only path).
function AgentParameterPanel({settings,onChange,agent,readonly,hasSkills,closePanel}){
  const jsx=l.jsx;
  const [caps,setCaps]=a.useState(null);
  const [error,setError]=a.useState('');
  const [refresh,setRefresh]=a.useState(0);
  const active=a.useRef(null),panel=a.useRef(null);
  // Semi centers the side popover on its trigger even after extra settings expand.
  // Measure its unshifted portal so the title and footer stay within the viewport.
  a.useLayoutEffect(()=>{
    if(agent.runtime!=='dsh')return;
    const wrapper=panel.current?.closest('.semi-popover-wrapper');
    const portal=wrapper?.parentElement;
    if(!portal)return;
    const fit=()=>{
      const r=portal.getBoundingClientRect();
      wrapper.style.top=Math.max(12-r.top,Math.min(0,innerHeight-12-r.bottom))+'px';
      wrapper.style.left=Math.max(12-r.left,Math.min(0,innerWidth-12-r.right))+'px';
    };
    const size=new ResizeObserver(fit),position=new MutationObserver(fit);
    size.observe(portal);
    position.observe(portal,{attributes:true,attributeFilter:['style']});
    window.addEventListener('resize',fit);
    fit();
    return ()=>{
      size.disconnect();
      position.disconnect();
      window.removeEventListener('resize',fit);
      wrapper.style.removeProperty('top');
      wrapper.style.removeProperty('left');
    };
  },[agent.runtime]);
  a.useEffect(()=>{
    let mounted=true;
    setError('');setCaps(null);
    window.ChipFlowLibrary.agentAction('capabilities',{agent:{id:agent.id}}).then(next=>{
      if(mounted)setCaps(next);
    }).catch(e=>{if(mounted)setError(e.message)});
    return ()=>{mounted=false};
  },[agent.id,refresh]);
  a.useEffect(()=>{
    const dismiss=e=>{
      const current=active.current;
      if(!current||current.el?.contains(e.target)||e.target.closest?.('.semi-select-option,.semi-select-option-list,.semi-select-dropdown'))return;
      current.ref?.closeDropdown?.();
    };
    document.addEventListener('pointerdown',dismiss,true);
    return ()=>document.removeEventListener('pointerdown',dismiss,true);
  },[]);
  const labels={none:'关闭',minimal:'最低',low:'低',medium:'中',high:'高',xhigh:'更高',max:'极高',ultra:'最高'};
  const profiles=caps?.profiles||[];
  const profileId=settings.profile||caps?.defaultProfile||profiles[0]?.id;
  const profile=profiles.find(item=>item.id===profileId);
  const models=caps?.models||[];
  const current=models.find(m=>m.id===settings.model);
  const preferred=models.find(m=>m.id===caps?.preferred)||models[0];
  const model=current||preferred;
  const allowed=model?.efforts||[];
  const incompatible=!!caps&&!!settings.model&&(!current||settings.effort&&!allowed.includes(settings.effort));
  const presets=[['fast','极快','none'],['low','低','low'],['medium','中','medium'],['high','高','high'],['custom','自定义','']];
  function patch(values){
    if(!readonly)onChange({...settings,preset:'custom',...values});
  }
  function reset(){
    const copy={...settings};
    for(const k of ['model','effort','toolLimit','preset','profile','permissions','allowWeb'])delete copy[k];
    if(!readonly)onChange(copy);
  }
  function useProfile(key){
    if(key==='custom'){patch({});return}
    const effort=presets.find(([k])=>key===k)?.[2];
    if(!allowed.includes(effort))return;
    patch({model:model.id,effort,preset:key,toolLimit:undefined});
  }
  const select=(title,description,value,optionList,change,disabled=false)=>{
    let el,ref;
    return jsx(T,{title,description,center:jsx('div',{ref:x=>el=x,children:
      jsx(p.Ph,{ref:x=>ref=x,'aria-label':title,className:'w-full',disabled:disabled||readonly,
        value,optionList,onChange:change,onDropdownVisibleChange:visible=>{
          if(visible)active.current={el,ref};
          else if(active.current?.el===el)active.current=null;
        }})})});
  };
  const button=(label,click)=>jsx('button',{type:'button',disabled:readonly,className:'coz-fg-secondary hover:coz-mg-primary-hovered',
    style:{border:0,background:'transparent',cursor:readonly?'default':'pointer',fontSize:13,padding:'5px 8px',borderRadius:6},onClick:click,children:label});
  const note=(children,bad=false)=>jsx('div',{className:bad?'coz-fg-hglt-red':'coz-fg-secondary',style:{fontSize:12,lineHeight:'19px'},children});
  const effort=settings.effort||'low';
  const dsh=agent.runtime==='dsh',custom=dsh&&profileId==='coze-custom';
  const blocked=custom&&!!settings.permissions?.disableTools;
  const skillEnabled=hasSkills&&(!custom||dshPermissionDraft(settings.permissions).allow.includes('skill'));
  function updateDSH(values){
    if(!readonly)onChange({...settings,model:undefined,preset:undefined,profile:profileId,...values});
  }
  const selected=settings.preset||'';
  return jsx('div',{ref:panel,'data-testid':'agent-parameters',className:'coz-fg-primary',style:{padding:custom?18:22,display:'flex',flexDirection:'column',gap:custom?9:dsh?11:14,width:custom?'min(638px,92vw)':'min(598px,88vw)',maxHeight:custom?'calc(100vh - 40px)':'76vh',overflow:'auto',overscrollBehavior:'contain'},children:[
    jsx('div',{style:{display:'flex',alignItems:'center',gap:8},children:[
      jsx('div',{style:{fontWeight:600,fontSize:18,lineHeight:'26px',flex:1,minWidth:0,overflowWrap:'anywhere'},children:agent.name+' 参数设置'}),
      button('恢复默认值',reset),
      jsx('button',{type:'button','aria-label':'关闭参数设置',className:'coz-fg-secondary',style:{background:'transparent',border:0,cursor:'pointer',fontSize:21},onClick:closePanel,children:'×'})
    ]}),
    jsx(I,{}),
    error?note([error,button('重新加载',()=>setRefresh(x=>x+1))],true):!caps?note('正在读取 Agent 支持的模型…'):
      agent.runtime==='dsh'&&profiles.length?jsx(a.Fragment,{children:[
        jsx(T,{title:'思考强度',description:'只影响模型推理，不改变工具权限。',center:
          jsx(p.FX,{name:'dsh-reasoning',type:'button',disabled:readonly,value:effort,
            className:k.Z.radioGroup+' w-full !flex',onChange:e=>updateDSH({effort:e.target.value}),
            children:[['off','直觉'],['low','低'],['high','中'],['max','高']].map(([value,label])=>
              jsx(p.Y8,{value,disabled:readonly||!caps.dshEfforts?.includes(value),children:label},value))})}),
        !custom&&note(({off:'直觉 · 关闭深度思考',low:'低（默认）',high:'中等思考强度',max:'高思考强度'})[effort]),
        select('权限预设','仅控制执行权限，系统提示词在节点中单独填写。',profileId,
          profiles.map(item=>({value:item.id,label:(item.id==='coze-mini'?'精简':item.name)+(item.id===caps.defaultProfile?'（默认）':'')})),
          value=>updateDSH({profile:value,permissions:value==='coze-custom'?dshPermissionDraft(settings.permissions):undefined})),
        !profile?note('当前权限预设已不可用，请重新选择或恢复默认值。',true):!custom&&note(profile.description,profileId==='coze-full'),
        custom&&jsx(DSHAccess,{settings,caps,readonly,update:updateDSH}),
        jsx(I,{}),
        jsx('div',{style:{display:'flex',alignItems:'center',justifyContent:'space-between',gap:14},children:[
          jsx('label',{style:{display:'flex',alignItems:'center',gap:7,cursor:readonly?'default':'pointer',fontSize:13},children:[
            jsx('input',{type:'checkbox',checked:!!settings.allowWeb&&!blocked,disabled:readonly||blocked,'aria-label':'允许联网',
              style:{width:15,height:15,margin:0,accentColor:'var(--coz-brand-primary,#5147ff)'},
              onChange:e=>{if(!blocked)updateDSH({allowWeb:e.target.checked})}}),'允许联网']}),
          note(blocked?'工具已停用':'自动执行 · 超出权限时拒绝')
        ]}),
        !blocked&&note('启用网页搜索和读取。模型请求、终端、脚本、MCP 和 Coze 工具的网络访问不受此开关限制。')
      ]}):models.length?jsx(a.Fragment,{children:[
        jsx(T,{title:'配置预设',description:'仅使用当前模型声明的思考强度。预设将工具上限重置为自动。',center:
          jsx(p.FX,{name:'agent-preset',type:'button',disabled:readonly,value:selected,onChange:e=>useProfile(e.target.value),
            className:k.Z.radioGroup+' w-full !flex',children:presets.map(([key,label,effort])=>jsx(p.Y8,
              {value:key,disabled:readonly||!!effort&&!allowed.includes(effort),children:label},key))})}),
        select('模型','未指定时由服务选择，选择预设会固定具体模型。',settings.model||'auto',
          [{label:'跟随服务默认',value:'auto'},...models.map(m=>({value:m.id,label:m.id}))],v=>patch({model:v==='auto'?undefined:v,effort:undefined})),
        select('思考强度','高强度通常需要更长时间。切换模型后恢复该模型的默认强度。',settings.effort||'auto',
          [{value:'auto',label:'跟随服务默认'},...allowed.map(v=>({value:v,label:(labels[v]||v)+' · '+v}))],
          v=>patch({model:v==='auto'?settings.model:model?.id,effort:v==='auto'?undefined:v}),!allowed.length),
        incompatible?note('当前配置已不在服务支持列表中，请切换模型或恢复默认值。',true):
          note((settings.model?'':'服务优先模型为 '+(preferred?.id||'未指定')+'。')+(allowed.includes('none')?'极快会关闭思考。':'该模型未声明可关闭思考，极快不可用。'))
      ]}):note('此 A2A 服务未开放模型参数，模型及思考强度由服务端控制。',!!settings.model),
    jsx(I,{}),
    jsx('div',{style:{display:'flex',alignItems:'center',gap:10},children:[
      jsx(v.rs,{size:'mini',checked:!blocked&&settings.toolLimit!=null,disabled:readonly||blocked,'aria-label':'自定义工具调用上限',
        onChange:checked=>!blocked&&patch({toolLimit:checked?(skillEnabled?12:4):undefined})}),
      jsx('div',{style:{flex:1,minWidth:0},children:jsx(E,{title:'工具调用上限',description:'每次节点运行最多请求 Coze 工具的次数，0 表示禁止调用。',min:0,max:12,precision:0,value:blocked?0:settings.toolLimit??(skillEnabled?12:4),
        readonly:readonly||blocked||settings.toolLimit==null,onChange:n=>{if(!blocked&&n!==null&&n!==''&&Number.isFinite(+n))patch({toolLimit:Math.min(12,Math.max(0,Math.round(+n)))})}})})
    ]}),
    note(blocked?'本次节点仅生成回复。':dsh?'Coze 工具默认上限为 4 次，加载技能后为 12 次。':'自动上限为 4 次，绑定技能后为 12 次。回复格式在「输出」中设置，超时和重试在「异常处理」中设置。')
  ]});
}
function AgentOptionsButton(props){
  const jsx=l.jsx;
  return jsx(SettingsPopover,{className:'rounded-md',content:jsx(AgentParameterPanel,props),children:
    jsx('button',{type:'button',title:'参数设置','aria-label':'外部 Agent 参数设置',className:'coz-fg-secondary hover:coz-mg-primary-hovered',
      style:{display:'flex',alignItems:'center',cursor:'pointer',padding:5,border:0,borderRadius:6,background:'transparent',color:'inherit'},children:
      jsx('svg',{viewBox:'0 0 24 24',width:18,height:18,fill:'none',stroke:'currentColor',strokeWidth:1.65,strokeLinecap:'round',strokeLinejoin:'round',
        children:[jsx('path',{d:'m9 3 1.2-1h3.6L15 3l.5 1.7 1.2.8 1.9-.3 1.4 1.2 1.6 2.8-.5 1.5-1.3 1v1.2l1.3 1 .5 1.5-1.6 2.8-1.4.8-1.9-.4-1.2.7L15 21l-1.2 1h-3.6L9 21l-.5-1.7-1.2-.7-1.9.4-1.4-.8-1.6-2.8.5-1.5 1.3-1v-1.2l-1.3-1-.5-1.5L4 6.4l1.4-1.2 1.9.3 1.2-.8z'}),jsx('circle',{cx:12,cy:12,r:3.6})]})})
  });
}
function AgentSessionPanel({settings,onChange,agentId,workflowId,inputs,readonly,Block}){
  const jsx=l.jsx;
  const mode=settings.mode||'independent';
  const history=mode!=='independent';
  const options=[{value:'independent',label:'独立会话'},{value:'workflow',label:'工作流共享会话'},{value:'persistent',label:'持久会话'}];
  const hint={independent:'每次调用单独执行，不读取或保存上轮历史。',workflow:'同次运行的同一 Agent 按标识共享。并行分支只读分叉前的历史，汇合时按依赖和节点编号合并。',persistent:'在同一工作流、Agent 和用户下跨次保留，随 Coze 对话隔离。并行分支使用快照，工作流成功后才保存。'};
  const inputNames=inputs.filter(i=>i.name&&!i.input?.rawMeta?.isVision).map(i=>i.name);
  const change=patch=>{if(!readonly)onChange({...settings,...patch})};
  const boxStyle={width:'100%',borderRadius:6,fontFamily:'inherit',fontSize:13,lineHeight:'18px',height:28,color:'inherit',padding:'3px 9px',border:'1px solid var(--coz-stroke-primary,#d9dce8)',background:'transparent',minWidth:0};
  const note=text=>jsx('div',{className:'coz-fg-secondary',style:{fontSize:12,lineHeight:'18px'},children:text});
  const row=(label,child)=>jsx('div',{style:{display:'grid',gridTemplateColumns:'78px minmax(0,1fr)',alignItems:'center',gap:6},children:[
    jsx('span',{style:{fontSize:13},children:label}),child
  ]});
  const choice=(label,value,optionList,onChange)=>jsx(p.Ph,{'aria-label':label,style:{width:'100%'},size:'small',disabled:readonly,
    value,optionList,onChange});
  return jsx(Block,{header:'会话管理',children:jsx('div',{'data-testid':'agent-sessions',style:{display:'grid',gap:10},children:[
    row('会话模式',choice('会话模式',mode,options,m=>{
      if(m==='independent')change({mode:m,group:undefined,groupInput:undefined,history:undefined,exportHistory:false});
      else change({mode:m});
    })),
    note(hint[mode]),
    history&&row('标识来源',choice('标识来源',settings.groupInput?'var:'+settings.groupInput:'fixed',
      [{value:'fixed',label:'固定标识'},...inputNames.map(name=>({value:'var:'+name,label:'输入变量 · '+name}))],
      name=>change({groupInput:name==='fixed'?undefined:name.slice(4),group:undefined}))),
    history&&!settings.groupInput&&row('会话标识',jsx('input',{style:boxStyle,value:settings.group||'',placeholder:'留空使用默认分组',disabled:readonly,
      maxLength:64,'aria-label':'会话标识',onChange:e=>change({group:e.target.value})})),
    history&&row('历史轮数',choice('历史轮数',settings.history||10,Array.from({length:40},(_,i)=>({value:i+1,label:(i+1)+' 轮'})),n=>change({history:n}))),
    history&&jsx('div',{style:{display:'flex',alignItems:'center',justifyContent:'space-between'},children:[
      jsx('span',{style:{fontSize:13},children:'输出会话历史变量'}),
      jsx(v.rs,{size:'mini',checked:!!settings.exportHistory,disabled:readonly,'aria-label':'输出会话历史变量',onChange:checked=>change({exportHistory:checked})})]}),
    history&&settings.exportHistory&&note('下游可引用 session_history（String）。每轮 variables 保存该节点的输出，包含当前轮。'),
    mode==='persistent'&&agentId&&jsx('button',{type:'button',className:'coz-fg-hglt hover:coz-mg-primary-hovered',
      style:{border:0,cursor:'pointer',textAlign:'left',background:'transparent',padding:'3px 0',fontSize:13},onClick:()=>window.ChipFlowLibrary.sessionManager(agentId,workflowId,readonly),children:'查看持久会话'})
  ]})});
}
