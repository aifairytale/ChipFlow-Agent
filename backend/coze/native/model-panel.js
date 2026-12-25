// Runs in the pinned Coze model selector scope. Keep the native field renderers.
function WorkflowModelSettings(props){
  const {model,value={},onChange,readonly}=props;
  const jsx=l.jsx;
  if(!model)return jsx('div',{className:'p-4',children:'请先选择可用模型'});
  const profile=teamoProfile(model);
  if(profile)return jsx(TeamoSettings,{...props,profile},profile.name);
  const isFlash=window.cfDeepSeekIDs?.has(String(model.model_type)) || /deepseek|deekseek|深度求索/i.test(model.model_series?.series_name||'') || /^deepseek(?:[ -]|$)/i.test(model.name?.trim());
  if(!isFlash){
    // Only display generation fields understood by the workflow DTO.
    const params=(model.model_params||[]).filter(x=>['temperature','top_p','max_tokens'].includes(x.name));
    if(!params.length)return jsx('div',{className:'p-4',children:'当前模型使用服务默认参数'});
    return jsx(D,{...props,model:{...model,model_params:params}});
  }
  return jsx(FlashSettings,props);
}

function FlashSettings({model,value={},onChange,readonly,closePanel}){
  const jsx=l.jsx, Switch=v.rs;
  const memory=a.useRef({});
  const [draft,setDraft]=a.useState('');
  const [error,setError]=a.useState('');
  const root=a.useRef(null);
  const activeSelect=a.useRef(null);
  a.useEffect(()=>{
    const dismiss=e=>{
      const current=activeSelect.current;
      if(!current||current.el?.contains(e.target)||e.target.closest?.('.semi-select-option,.semi-select-option-list,.semi-select-dropdown'))return;
      current.ref?.closeDropdown?.();
    };
    document.addEventListener('pointerdown',dismiss,true);
    return ()=>document.removeEventListener('pointerdown',dismiss,true);
  },[]);
  const legacy={};
  if(value.flashEffort){
    legacy.thinking=value.flashEffort!=='none';
    if(legacy.thinking)legacy.reasoning_effort=value.flashEffort;
  }
  if(value.maxTokens!=null)legacy.max_tokens=Number(value.maxTokens);
  if(value.topP!=null&&legacy.thinking!==false)legacy.top_p=Math.max(.95,+value.topP);
  if(value.temperature!=null&&legacy.thinking===false)legacy.temperature=Number(value.temperature);
  const config=value.flashOptions?JSON.parse(value.flashOptions):legacy;
  const thinking=config.thinking!==false, web=config.deepseek_web_search||config.deepseek_read_url;
  const json=config.response_format==='json_object';
  const has=k=>Object.prototype.hasOwnProperty.call(config,k);
  const profiles={fast:'极快',low:'低',medium:'中',high:'高',custom:'自定义'};
  const effort={low:'low',medium:'high',high:'max'};
  const preset=config._preset??(Object.keys(config).every(k=>k==='max_tokens')?'medium':'custom');
  function choosePreset(key){
    if(readonly)return;
    const c={...config};
    if(key==='fast'){
      c.thinking=false;
      // Extensions combined with function tools would force thinking on.
      for(const k of ['reasoning_effort','top_p','deepseek_web_search','deepseek_read_url','title','safety_check'])delete c[k];
    }else if(key!=='custom'){
      c.thinking=true;
      c.reasoning_effort=effort[key];
      delete c.temperature;
    }
    save(c,key);
  }
  function reset(){
    memory.current={};
    setDraft('');setError('');
    const limit=model.model_params?.find(x=>x.name==='max_tokens')?.default_val?.default_val;
    save(limit?{max_tokens:Number(limit)}:{},'medium');
  }
  function update(key,next){
    if(readonly)return;
    const c={...config};
    if(next===undefined){memory.current[key]=c[key];delete c[key]}
    else c[key]=next;
    if(c.thinking===false){delete c.reasoning_effort;delete c.top_p}
    else delete c.temperature;
    save(c,'custom');
  }
  function save(c,profile){
    if(readonly)return;
    const state={...value,flashOptions:JSON.stringify({...c,_preset:profile}),generationDiversity:u.Gu0.Customize};
    for(const name of ['flashEffort','temperature','topP','maxTokens'])delete state[name];
    onChange(state);
  }
  function row(k,label,help,initial,render,blocked=false){
    const enabled=has(k);
    const disabled=readonly||blocked;
    const current=config[k]??memory.current[k]??initial;
    return jsx('div',{style:{display:'flex',gap:12,alignItems:'center',minHeight:32},children:[
      jsx(Switch,{size:'mini','aria-label':'自定义'+label,checked:enabled,disabled,
        onChange:checked=>update(k,checked?current:undefined)}),
      jsx('div',{style:{flex:1,minWidth:0},children:render({title:label,description:help},current,disabled||!enabled,next=>update(k,next))})
    ]},k);
  }
  const number=(k,label,help,fallback,min,max,precision,blocked)=>row(k,label,help,fallback,
    (title,num,disabled,set)=>jsx(E,{...title,readonly:disabled,min,max,precision,value:num,
      onChange:x=>{if(x!==''&&x!=null&&Number.isFinite(+x))set(Math.min(max,Math.max(min,+x)))}}),blocked);
  const choice=(k,label,help,items,blocked=false)=>{
    let el,ref;
    return row(k,label,help,items[0][0],(title,selected,disabled,set)=>jsx(T,{...title,center:
      jsx('div',{ref:x=>el=x,children:jsx(p.Ph,{ref:x=>ref=x,className:'w-full',disabled,value:selected,
        onDropdownVisibleChange:open=>{if(open)activeSelect.current={el,ref};else if(activeSelect.current?.el===el)activeSelect.current=null},
        onChange:set,optionList:items.map(([value,label])=>({value,label}))})})}),blocked)
  };
  const toggle=(k,label,help,initial=false,blocked=false)=>row(k,label,help,initial,
    (title,current,disabled,set)=>jsx(T,{...title,center:jsx(p.FX,{name:'flash-'+k,disabled,value:current?'yes':'no',
      onChange:e=>set(e.target.value==='yes'),children:['yes','no'].map(v=>jsx(p.Y8,{value:v,children:v==='yes'?'开启':'关闭'},v))})}),blocked);
  const stops=config.stop||[];
  function commit(){
    if(!draft)return;
    if(stops.length>=16||new TextEncoder().encode(draft).length>512){setError('最多 16 项，每项不超过 512 字节');return}
    if(!stops.includes(draft))update('stop',[...stops,draft]);
    setDraft('');setError('');
  }
  const note=error||(web?'联网功能按服务商规则计费。请在节点输出区选择文本或 Markdown。':
    '关闭参数开关后使用服务默认值。回复格式还需与节点输出结构一致。');
  return jsx('div',{ref:root,className:'coz-fg-primary',style:{padding:24,display:'flex',flexDirection:'column',gap:14,maxHeight:'min(72vh,680px)',overflowY:'auto'},children:[
    jsx('div',{style:{display:'flex',alignItems:'center',justifyContent:'space-between'},children:[
      jsx('div',{style:{fontWeight:600,fontSize:18,lineHeight:'26px',flex:1},children:model.name}),
      jsx('button',{type:'button',disabled:readonly,className:'coz-fg-secondary hover:coz-mg-primary-hovered',style:{border:0,background:'transparent',cursor:readonly?'default':'pointer',fontSize:13,marginRight:12,padding:'5px 8px',borderRadius:6},onClick:reset,children:'恢复默认值'}),
      jsx('button',{type:'button','aria-label':'关闭模型设置',className:'coz-fg-secondary',style:{background:'transparent',border:0,cursor:'pointer',fontSize:21},
        onClick:closePanel,children:'×'})
    ]}),
    jsx(I,{}),
    jsx(T,{title:'配置预设',description:'极快关闭思考及会强制开启思考的扩展。低、中、高对应低、高、最高思考强度。手动调整参数后切换为自定义。',center:
      jsx(p.FX,{name:'flash-preset',type:'button',disabled:readonly,value:preset,onChange:e=>choosePreset(e.target.value),
        className:k.Z.radioGroup+' w-full !flex',children:Object.entries(profiles).map(([key,label])=>jsx(p.Y8,{value:key,children:label},key))})}),
    number('temperature','温度','仅关闭思考模式时可调。',1,0,2,2,thinking),
    number('max_tokens','最大回复长度','推理与回复共享额度，实际长度受上下文限制。',65536,1,393216,0),
    number('top_p','核采样 Top P','仅思考模式下生效，支持 0.95 到 1。',1,.95,1,2,!thinking),
    toggle('thinking','思考模式','默认开启。关闭思考模式后可设置温度。',true),
    choice('reasoning_effort','思考强度','更高的强度可能增加耗时及费用。',[['high','高（默认）'],['low','低'],['max','最高']],!thinking),
    choice('response_format','回复格式','默认跟随节点输出。JSON 模式需在提示词中明确要求 JSON。',[['text','文本'],['json_object','JSON 对象']],!!web),
    jsx(I,{}),
    toggle('deepseek_web_search','联网搜索','允许模型使用 DeepSeek 网络搜索。需要文本回复，可能产生额外费用。',false,json),
    toggle('deepseek_read_url','阅读链接','允许服务访问用户消息中的链接。需要文本回复，可能产生额外费用。',false,json),
    choice('safety_check','内容安全检查','高等级会额外检查输入和输出。',[['low','默认'],['high','高']]),
    toggle('title','生成会话标题','向模型请求标题元数据，不会自动更改工作流名称。'),
    jsx(I,{}),
    jsx(T,{title:'停止序列',description:'遇到任一序列时停止生成。按 Tab 或回车添加。',center:jsx('div',{style:{display:'flex',alignItems:'center',gap:4,flexWrap:'wrap',border:'1px solid var(--coz-stroke-primary,#d9dce8)',borderRadius:6,padding:'4px 8px'},children:[
      ...stops.map(v=>jsx('button',{type:'button',disabled:readonly,className:'coz-mg-primary coz-fg-primary',style:{border:0,borderRadius:4,cursor:'pointer',maxWidth:230,overflow:'hidden',textOverflow:'ellipsis',whiteSpace:'pre'},onClick:()=>update('stop',stops.length>1?stops.filter(t=>t!==v):undefined),children:v+' ×'},v)),
      jsx('input',{disabled:readonly,value:draft,placeholder:'输入序列并按 Tab 键',style:{flex:1,minWidth:120,border:0,background:'transparent',color:'inherit',height:22},onChange:e=>setDraft(e.target.value),
        onKeyDown:e=>{if(!e.nativeEvent.isComposing&&draft&&['Tab','Enter'].includes(e.key)){e.preventDefault();commit()}},onBlur:commit})
    ]})}),
    jsx('div',{className:'coz-fg-secondary',style:{fontSize:12,lineHeight:'18px'},children:note})
  ]});
}

function SettingsPopover(props){
  const [open,setOpen]=a.useState(false);
  const trigger=a.useRef(null),container=a.useRef(null);
  const close=a.useCallback(()=>setOpen(false),[]);
  a.useEffect(()=>{
    if(!open)return;
    const outside=e=>{
      if(container.current?.contains(e.target)||trigger.current?.contains(e.target))return;
      if(e.target.closest?.('.semi-select-option-list,.semi-select-dropdown,.semi-select-option,[role=listbox]'))return;
      close();
    };
    const escape=e=>{
      if(e.key==='Escape'&&!document.querySelector('.semi-select-option-list,[role=listbox]'))close();
    };
    document.addEventListener('pointerdown',outside,true);
    document.addEventListener('keydown',escape,true);
    return ()=>{
      document.removeEventListener('pointerdown',outside,true);
      document.removeEventListener('keydown',escape,true);
    };
  },[open,close]);
  return l.jsx(p.J2,{...props,trigger:'custom',visible:open,autoAdjustOverflow:true,spacing:10,
    position:'left',content:l.jsx('div',{ref:container,children:a.cloneElement(props.content,{closePanel:close})}),
    children:l.jsx('span',{ref:trigger,style:{display:'inline-flex'},onClick:()=>setOpen(x=>!x),children:props.children})
  });
}
