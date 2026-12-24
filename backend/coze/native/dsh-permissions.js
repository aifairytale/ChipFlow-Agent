// Coze controls select the permission policy and the task's native DSH tool registry.
// Keep the tool names in sync with dsh_profiles.TOOLS and externalagents.dshTools.
const dshRead=['read','read_image','glob','grep','skill','todo_write'];
const dshWrite=['write','edit','apply_patch'];
const dshControl=['list_agents','wait_agent','send_message','interrupt_agent'];
const dshTeam=['team_task_list','team_task_get','team_task_create','team_task_update'];
const dshJobs=['job_list','job_output','job_kill'];
const dshDesktop='chipflow_eda';
function dshPermissionDraft(saved){
  if(Array.isArray(saved?.allow))return {...saved,approval:'never'};
  // Both generations of old workflows remain usable without granting omitted tools.
  const sandbox=saved?.sandbox||(saved?.write?'workspace-write':'read-only');
  const writable=sandbox!=='read-only',terminal=writable&&(saved?.terminal??true),native=writable&&(saved?.eda??true);
  return {sandbox,approval:'never',
    allow:[...dshRead,...(writable?dshWrite:[]),...(terminal?['pwsh']:[])],
    ...(saved?.disableTools?{disableTools:true}:{}),
    ...(native?{skillScripts:true,nativeRun:true,mcp:{[dshDesktop]:['run_eda']}}:{})};
}
function dshDirectory(input,roots){
  const path=input.trim().replace(/\//g,'\\').replace(/\\+$/,'');
  if(!/^[a-z]:\\[^\\/:*?"<>|\x00-\x1f]+(?:\\[^\\/:*?"<>|\x00-\x1f]+)*$/i.test(path)
      ||path.slice(3).split('\\').some(p=>/[. ]$/.test(p)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(p)))
    return {error:'请输入 Windows 本机的绝对目录，如 D:\\Projects。'};
  if(roots.some(s=>s.toLowerCase()===path.toLowerCase()))return {error:'该目录已添加。'};
  if(roots.length>=16)return {error:'每个节点最多添加 16 个目录。'};
  return {path};
}
const dshAccessGroups=[
  ['fs','文件系统','M3 7V5a2 2 0 0 1 2-2h5l3 4h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7h10'],
  ['shell','终端','M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zm3 5 3 3-3 3m6 0h4'],
  ['skills','技能','M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3z'],
  ['mcp','MCP 服务','M8 7V3m8 4V3M5 7h14v4a7 7 0 0 1-14 0V7zm7 11v3'],
  ['agent','智能体','M8 5h8v6H8zM3 16h6v5H3zm12 0h6v5h-6zM12 11v2H6v3m6-3h6v3'],
];

function DSHAccess({settings,caps,readonly,update}){
  const jsx=l.jsx,policy=dshPermissionDraft(settings.permissions);
  const [section,show]=a.useState('fs');
  const [path,setPath]=a.useState(''),[message,setMessage]=a.useState('');
  const blocked=!!policy.disableTools,locked=!!readonly||blocked;
  const writable=policy.sandbox!=='read-only',has=name=>policy.allow.includes(name);
  const native=has('skill')&&writable&&!!policy.nativeRun;
  const background=!!policy.enableRunInBackground&&dshJobs.some(has);
  const color='var(--coz-brand-primary,#5147ff)',line='1px solid var(--coz-stroke-primary,#e3e5ee)';
  const row={display:'flex',alignItems:'center',justifyContent:'space-between',gap:8};
  const sub=(children,warn=false)=>jsx('div',{className:warn?'coz-fg-hglt-red':'coz-fg-secondary',style:{fontSize:12,lineHeight:'18px',overflowWrap:'anywhere'},children});
  const label=children=>jsx('div',{style:{fontSize:13,fontWeight:550,lineHeight:'21px'},children});
  const field={width:'100%',minWidth:0,border:line,borderRadius:7,background:'transparent',padding:'5px 8px',fontSize:13,color:'inherit',lineHeight:'18px',outlineColor:color};
  const grid=children=>jsx('div',{className:'cf-access-grid',children});
  function change(values){
    if(locked)return;
    update({permissions:{...policy,...values}});
  }
  function toggle(names,checked,extra={}){
    const values=new Set(policy.allow);
    for(const name of names)checked?values.add(name):values.delete(name);
    change({...extra,allow:[...values]});
  }
  function switchRow(title,checked,fn,disabled=false){
    return jsx('div',{style:{...row,minHeight:29},children:[
      jsx('span',{className:disabled||locked?'coz-fg-dim':'coz-fg-primary',style:{fontSize:13,lineHeight:'19px',overflowWrap:'anywhere'},children:title}),
      jsx(v.rs,{size:'mini',checked:!!checked&&!blocked,disabled:locked||disabled,'aria-label':title,onChange:b=>{if(!disabled&&!locked)fn(b)}})
    ]},title);
  }
  function choice(title,value,opts,fn,disabled=false){
    return jsx(p.FX,{name:title,'aria-label':title,type:'button',value,disabled:readonly||disabled,
      className:k.Z.radioGroup+' w-full !flex',onChange:e=>{if(!readonly&&!disabled)fn(e.target.value)},
      children:opts.map(([key,label])=>jsx(p.Y8,{value:key,disabled:readonly||disabled,children:label},key))});
  }
  function check(title,name,disabled=false){
    return jsx('label',{className:disabled||locked?'coz-fg-dim':'coz-fg-primary',
      style:{display:'flex',gap:7,alignItems:'center',cursor:disabled||locked?'default':'pointer',fontSize:13,minHeight:24},
      children:[jsx('input',{type:'checkbox',checked:!blocked&&has(name),disabled:locked||disabled,'aria-label':title,
        style:{margin:0,accentColor:color,width:14,height:14},onChange:e=>{if(!disabled&&!locked)toggle([name],e.target.checked)}}),title]},name);
  }
  function counter(title,key,initial,max,disabled){
    return jsx('label',{style:row,className:disabled||locked?'coz-fg-dim':'coz-fg-primary',children:[
      jsx('span',{style:{fontSize:12},children:title}),
      jsx('input',{key:policy[key]??initial,type:'number',min:1,max,step:1,'aria-label':title,style:{...field,width:62,height:27},
        disabled:locked||disabled,defaultValue:policy[key]??initial,onBlur:e=>{
          if(locked||disabled)return;
          const value=Math.min(max,Math.max(1,Math.round(Number(e.target.value)||initial)));
          e.target.value=String(value);
          if(value!==(policy[key]??initial))change({[key]:value});
        },onKeyDown:e=>{if(e.key==='Enter'){e.preventDefault();e.currentTarget.blur()}}})]},key);
  }
  function services(id,tools){
    const mcp={...policy.mcp};
    if(tools!=null)mcp[id]=tools;else delete mcp[id];
    return {mcp,...(id===dshDesktop?{nativeRun:!!tools?.includes('run_eda')}:{})};
  }
  function addRoot(){
    const roots=policy.additionalWritableRoots||[];
    const result=dshDirectory(path,roots);
    if(result.error){setMessage(result.error);return}
    change({additionalWritableRoots:[...roots,result.path]});
    setPath('');setMessage('');
  }
  const desktopAvailable=caps.dshMcp?.some(s=>s.id===dshDesktop&&s.tools.includes('run_eda'));
  const roots=policy.additionalWritableRoots||[];
  const group={
    fs:()=>[
      label('沙箱模式'),
      choice('沙箱模式',policy.sandbox,[['read-only','只读'],['workspace-write','工作区读写'],['danger-full-access','完全访问']],sandbox=>{
        if(sandbox===policy.sandbox)return;
        const next={sandbox,additionalWritableRoots:undefined};
        if(sandbox==='read-only')toggle(dshWrite,false,{...next,skillScripts:false,...services(dshDesktop,null)});
        else if(!writable)toggle(dshWrite,true,next);
        else change(next);
        setPath('');setMessage('');
      },blocked),
      policy.sandbox==='danger-full-access'?sub('可按当前 Windows 账号权限写入工作区外的文件，仅用于可信任务。',true)
        :sub(writable?'可写入任务工作区、产物目录和额外授权目录。':'文件和终端受只读策略约束。外部服务按各自的权限运行。'),
      grid([check('读取文件','read'),check('读取图片','read_image'),check('查找文件','glob'),check('搜索内容','grep'),
        check('写入文件','write',!writable),check('编辑文件','edit',!writable),check('应用补丁','apply_patch',!writable)]),
      policy.sandbox==='workspace-write'&&jsx('div',{style:{display:'grid',gap:5,borderTop:line,paddingTop:8},children:[
        label('额外授权目录'),
        ...roots.map((root,index)=>jsx('div',{className:'coz-mg-primary',style:{...row,borderRadius:6,padding:'2px 8px'},children:[
          jsx('span',{style:{fontSize:12,wordBreak:'break-all',userSelect:'text'},children:root}),
          jsx('button',{type:'button',className:'coz-fg-secondary','aria-label':'移除目录 '+root,disabled:locked,
            style:{border:0,cursor:'pointer',background:'transparent',fontSize:17},children:'×',
            onClick:()=>change({additionalWritableRoots:roots.filter((_,i)=>index!==i)})})]},root)),
        jsx('div',{style:row,children:[
          jsx('input',{style:field,'aria-label':'额外授权目录',disabled:locked,placeholder:'例如 D:\\Projects',value:path,
            maxLength:2048,onChange:e=>{setPath(e.target.value);setMessage('')},onKeyDown:e=>{
              e.stopPropagation();if(e.key==='Enter'&&!e.nativeEvent.isComposing){e.preventDefault();addRoot()}
            }}),
          jsx('button',{type:'button',className:'coz-fg-hglt hover:coz-mg-primary-hovered',
            style:{border:line,background:'transparent',flexShrink:0,cursor:'pointer',fontSize:13,padding:'5px 10px',borderRadius:7},
            disabled:locked||!path.trim(),onClick:addRoot,children:'添加'})]}),
        message&&sub(message,true),
        sub('仅限已存在的本机目录。授权只对 Windows 文件工具生效，受限终端不继承。')
      ]})
    ],
    shell:()=>[
      switchRow('PowerShell 终端',has('pwsh'),b=>toggle(['pwsh'],b,{promoteOnTimeout:false})),
      sub('允许执行命令，写入范围遵循沙箱模式。终端可自行访问网络和调用本机程序。'),
      jsx(I,{}),
      switchRow('允许后台运行',background,b=>change({enableRunInBackground:b,promoteOnTimeout:false}),!has('pwsh')||!dshJobs.some(has)),
      switchRow('超时后转入后台',has('pwsh')&&background&&policy.promoteOnTimeout,b=>change({promoteOnTimeout:b}),!has('pwsh')||!background),
      sub(!dshJobs.some(has)?'请先在「智能体」中启用后台任务。':'前台命令超时后可转入后台，节点结束时仍会清理子进程。')
    ],
    skills:()=>[
      switchRow('技能加载',has('skill'),b=>toggle(['skill'],b,b?{}:{skillScripts:false,...services(dshDesktop,null)})),
      sub('仅加载此节点绑定的技能。关闭后不会将技能包交给 DSH。'),
      switchRow('脚本执行',writable&&has('skill')&&policy.skillScripts,b=>change({skillScripts:b}),!has('skill')||!writable),
      sub('提供已授权的技能脚本，可通过终端或已授权的本机服务运行。'),
      switchRow('本机运行',native,b=>change(services(dshDesktop,b?['run_eda']:null)),!has('skill')||!writable||(!desktopAvailable&&!native)),
      sub('接入本机技能服务，与 MCP 服务中的选择同步。关闭脚本执行后，只开放已授权的客户端命令。'),
      !has('skill')||!writable?sub('脚本和本机运行需要启用技能加载，并选择可写的沙箱模式。'):
        policy.skillScripts&&!has('pwsh')&&!native&&sub('运行脚本还需启用终端或本机运行。',true)
    ],
    mcp:()=>[
      sub('选择本任务可用的服务和工具。服务由项目配置，按各自的授权运行。'),
      ...(caps.dshMcp||[]).map(({id,tools})=>{
        const desktop=id===dshDesktop,selected=Object.hasOwn(policy.mcp||{},id),names=selected?policy.mcp[id]:[];
        const unavailable=desktop&&(!has('skill')||!writable);
        return jsx('div',{style:{borderTop:line,paddingTop:5,display:'grid',gap:4},children:[
          switchRow(desktop?'本机技能服务':id,selected,b=>change(services(id,b?[]:null)),unavailable&&!selected),
          desktop&&sub(unavailable?'请先开启技能加载并选择可写的沙箱模式。':'仅在绑定已授权的本机技能后挂载。'),
          selected&&grid(tools.map(tool=>jsx('label',{style:{display:'flex',alignItems:'center',fontSize:13,gap:7,overflowWrap:'anywhere'},children:[
            jsx('input',{type:'checkbox',disabled:locked||unavailable,checked:!blocked&&names.includes(tool),'aria-label':id+' · '+tool,
              style:{margin:0,width:14,height:14,accentColor:color,flexShrink:0},onChange:e=>change(services(id,e.target.checked?[...names,tool]:names.filter(t=>t!==tool)))}),
            tool]},tool))),
          selected&&!names.length&&sub('勾选工具后才会连接服务。')
        ]},id);
      }),
      !caps.dshMcp?.length&&sub('此服务尚未配置可用的 MCP 工具。'),
      ...Object.keys(policy.mcp||{}).filter(id=>!caps.dshMcp?.some(s=>s.id===id&&policy.mcp[id].every(t=>s.tools.includes(t))))
        .map(id=>switchRow(id+'（服务或工具已不可用）',true,()=>change(services(id,null))))
    ],
    agent:()=>[
      switchRow('子智能体',has('subagent'),b=>toggle(b?['subagent','list_agents','wait_agent']:
        ['subagent','subagent_fork','workflow',...dshControl,...dshTeam],b)),
      grid([check('派生子智能体','subagent_fork',!has('subagent')),check('并行任务','workflow',!has('subagent')),
        check('列出智能体','list_agents',!has('subagent')),check('等待智能体','wait_agent',!has('subagent')),
        check('发送消息','send_message',!has('subagent')),check('中断智能体','interrupt_agent',!has('subagent'))]),
      has('subagent')&&grid([counter('活跃上限','maxActiveSubagents',8,64),counter('最大深度','maxDepth',1,16)]),
      switchRow('团队任务',dshTeam.some(has),b=>toggle(dshTeam,b),!has('subagent')),
      dshTeam.some(has)&&grid([check('列出任务','team_task_list'),check('查看任务','team_task_get'),
        check('创建任务','team_task_create'),check('更新任务','team_task_update')]),
      switchRow('待办事项',has('todo_write'),b=>toggle(['todo_write'],b)),
      jsx(I,{}),
      switchRow('后台任务',dshJobs.some(has),b=>toggle(dshJobs,b,{enableRunInBackground:b,promoteOnTimeout:false})),
      dshJobs.some(has)&&grid([check('列出任务','job_list'),check('读取输出','job_output'),check('终止任务','job_kill'),
        counter('并发上限','maxConcurrentJobsPerOwner',10,64)]),
      sub('并行任务由 DSH 调度子智能体执行。后台任务最多运行到本次节点调用结束。')
    ]
  };
  return jsx('div',{'data-testid':'dsh-permissions',className:'cf-access',children:[
    jsx('style',{children:'.cf-access{display:grid;grid-template-columns:128px minmax(0,1fr);border:1px solid var(--coz-stroke-primary,#e3e5ee);border-radius:11px;overflow:hidden;flex-shrink:0;height:clamp(264px,calc(100vh - 378px),352px)}.cf-access-nav{display:flex;flex-direction:column;padding:9px;gap:4px;border-right:1px solid var(--coz-stroke-primary,#e3e5ee);background:var(--coz-mg-primary,#f6f7fa)}.cf-access-nav button{display:flex;gap:8px;font-size:13px;align-items:center;flex:1;max-height:48px;padding:5px 8px;border:0;border-radius:7px;background:transparent;cursor:pointer}.cf-access-nav button[aria-pressed=true]{font-weight:550;background:var(--coz-bg-plus,#fff);color:var(--coz-brand-primary,#5147ff);box-shadow:0 1px 4px #101c3d14}.cf-access-nav button:hover{background:var(--coz-mg-primary-hovered,#ebedf5)}.cf-access-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:2px 14px}.cf-access-content{padding:13px 15px;overflow:auto;display:grid;grid-template-columns:minmax(0,1fr);gap:6px;align-content:start;overscroll-behavior:contain;scrollbar-width:thin}@media(max-width:620px){.cf-access{grid-template-columns:1fr;grid-template-rows:auto minmax(0,1fr);height:340px}.cf-access-nav{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:1px;padding:4px;border-right:0}.cf-access-nav button{justify-content:center;padding:4px 1px;font-size:12px}.cf-access-content{padding:10px}.cf-access-nav svg{display:none}}'}),
    jsx('nav',{className:'cf-access-nav','aria-label':'权限分组',children:dshAccessGroups.map(([key,title,d])=>
      jsx('button',{type:'button',className:'coz-fg-secondary','aria-label':title,'aria-pressed':section===key,onClick:()=>show(key),
        children:[jsx('svg',{width:16,height:16,viewBox:'0 0 24 24',stroke:'currentColor',fill:'none',strokeWidth:1.7,strokeLinecap:'round',strokeLinejoin:'round','aria-hidden':true,children:jsx('path',{d})}),title]},key))}),
    jsx('section',{className:'cf-access-content','aria-label':dshAccessGroups.find(([key])=>key===section)[1]+'权限',children:[
      blocked&&jsx('div',{style:row,children:[
        sub('此节点此前已停用所有工具。'),
        jsx('button',{type:'button',className:'coz-fg-hglt',disabled:readonly,style:{border:0,background:'transparent',cursor:'pointer'},
          onClick:()=>{if(!readonly)update({permissions:{...policy,disableTools:undefined}})},children:'恢复原工具权限'})
      ]}),
      ...group[section]()
    ]},section)
  ]});
}
