// Endpoint metadata comes from Coze's model list, including for non-admins.
// No credentials or upstream URLs are read by the workflow form.
function teamoProfile(model) {
  const id = model?.endpoint_name?.match(/^teamorouter\/(gpt-[\w.-]+|claude-opus-5-6)(?:\[1M\])?$/)?.[0];
  if (!id) return;
  const name = id.slice('teamorouter/'.length);
  const claude = name.startsWith('claude-');
  return {name, claude, reasoning: !name.startsWith('gpt-4'),
    limit: Number(model.model_quota?.token_resp) || 128000,
    context: Number(model.model_quota?.token_limit) || (claude ? 1000000 : 1050000)};
}

function TeamoSettings({model, profile, value={}, onChange, readonly, closePanel}) {
  const h=a.createElement, {name,claude,reasoning,limit,context}=profile;
  const tokens=n=>n.toLocaleString('en-US');
  const min=claude?1:16;
  let saved={};
  try {
    const parsed=JSON.parse(value.teamoOptions||'{}');
    if(parsed?.model===name) saved=parsed;
  } catch {}
  const current={model:name,max_tokens:Math.min(limit,Math.max(min,Number(value.maxTokens)||4096)),...saved};
  const save=options=>{
    if(readonly)return;
    const next={...value,teamoOptions:JSON.stringify(options),generationDiversity:u.Gu0.Customize};
    for(const k of ['temperature','topP','maxTokens','frequencyPenalty','presencePenalty','flashEffort','flashOptions']) delete next[k];
    onChange(next);
  };
  const set=(key,v)=>save({...current,[key]:v});
  const row=(title,desc,control)=>h('div',{className:'cf-tr-row'},
    h('div',null,h('div',{className:'cf-tr-title'},title),h('div',{className:'coz-fg-secondary cf-tr-hint'},desc)),control);
  const choices=(key,title,options,fallback)=>h('div',{className:'cf-tr-choice',role:'group','aria-label':title},
    ...options.map(([id,label])=>h('button',{key:String(id),type:'button',disabled:readonly,
      'aria-pressed':(current[key]??fallback)===id,onClick:()=>set(key,id)},label)));
  const toggle=(key,title)=>h(v.rs,{'aria-label':title,checked:!!current[key],disabled:readonly,onChange:x=>set(key,x)});
  const note=text=>h('span',{className:'cf-tr-text'},text);
  const levels=[['','默认'],['low','低'],['medium','中'],['high','高'],['xhigh','很高'],['max','最高']];
  return h('div',{className:'cf-tr-settings coz-fg-primary'},
    h('style',null,`
      .cf-tr-settings{padding:20px 24px;max-height:min(84vh,700px);overflow-y:auto;overscroll-behavior:contain;box-sizing:border-box;font-size:13px;line-height:1.5}
      .cf-tr-settings .cf-tr-head,.cf-tr-settings .cf-tr-row{display:flex;align-items:center;justify-content:space-between;gap:16px}
      .cf-tr-settings .cf-tr-head{padding-bottom:14px}
      .cf-tr-settings .cf-tr-head strong{font-size:17px;flex:1;overflow-wrap:anywhere}
      .cf-tr-settings .cf-tr-row{padding:12px 0;border-top:1px solid var(--coz-stroke-primary,#e8e9ef)}
      .cf-tr-settings .cf-tr-title{font-size:14px;font-weight:500}
      .cf-tr-settings .cf-tr-hint{font-size:12px;margin-top:3px;line-height:18px}
      .cf-tr-settings .cf-tr-overview{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding-bottom:16px}
      .cf-tr-settings .cf-tr-text{white-space:nowrap;font-size:12px;padding:3px 8px;border-radius:6px;background:var(--coz-mg-primary,#f0f1f6)}
      .cf-tr-settings .cf-tr-choice{display:flex;flex:none;gap:2px;padding:3px;border-radius:8px;background:var(--coz-mg-primary,#f0f1f6)}
      .cf-tr-settings .cf-tr-choice button,.cf-tr-settings .cf-tr-head button{appearance:none;white-space:nowrap;font:inherit;color:inherit;background:none;border:0;padding:4px 10px;border-radius:6px;cursor:pointer}
      .cf-tr-settings .cf-tr-choice button[aria-pressed=true]{background:var(--coz-bg-plus,#fff);box-shadow:0 1px 3px #121a3817;color:var(--coz-fg-hglt,#5149da);font-weight:600}
      .cf-tr-settings .cf-tr-head button:hover,.cf-tr-settings .cf-tr-choice button:not([aria-pressed=true]):hover{background:var(--coz-mg-secondary,#e9eaf0)}
      .cf-tr-settings button:disabled{opacity:.65;cursor:default}
      .cf-tr-settings button:focus-visible{outline:2px solid var(--coz-fg-hglt,#5149da)}
      @media(max-height:800px){.cf-tr-settings{padding:16px 22px}.cf-tr-settings .cf-tr-row{padding:9px 0}.cf-tr-settings .cf-tr-head,.cf-tr-settings .cf-tr-overview{padding-bottom:10px}}
      @media(max-width:760px){.cf-tr-settings .cf-tr-row{flex-wrap:wrap;gap:8px}.cf-tr-settings .cf-tr-choice{flex-wrap:wrap;max-width:100%}}
    `),
    h('div',{className:'cf-tr-head'},h('strong',null,model.name),
      h('button',{type:'button',disabled:readonly,onClick:()=>save({model:name,max_tokens:4096})},'恢复默认值'),
      h('button',{type:'button','aria-label':'关闭模型设置',style:{fontSize:20,lineHeight:1},onClick:closePanel},'×')),
    h('div',{className:'cf-tr-overview'},note(claude?'Messages':'Responses'),
      note('上下文 '+tokens(context)),note('最大输出 '+tokens(limit))),
    reasoning&&row('思考强度',claude?'自适应思考始终开启，默认强度为中。':'选择默认时由模型决定。强度越高，可能越慢。',choices('effort','思考强度',levels,'')),
    row('最大回复长度','思考和回复共用此额度，单位为 token。',h(v.Rn,{'aria-label':'最大回复长度',disabled:readonly,
      min,max:limit,precision:0,step:1,value:current.max_tokens,style:{width:138},
      onChange:n=>{if(n!==''&&n!=null&&Number.isInteger(+n)&&+n>=min&&+n<=limit)set('max_tokens',+n)}})),
    !claude&&reasoning&&row('快速模式','按标准价格的 2 倍计费，默认关闭。',toggle('fast','快速模式')),
    row('提示缓存',claude?'仅缓存系统提示词。命中时可降低输入费用，写入缓存可能额外收费。':'自动复用相同开头的计算结果，命中时可降低输入费用。每次回答都会重新生成。',
      claude?toggle('cache','提示缓存'):note('自动')),
    row('工具调用','在节点的「工具」中绑定插件。逐个调用时每轮最多调用一个工具。',
      choices('serial','工具调用',[[false,'允许并行'],[true,'逐个调用']],false)),
    row(claude?'视觉理解':'图片精度','在提示词中引用视觉输入。支持 PNG、JPEG、WebP，单张限 5 MB。',
      claude?note('Base64'):choices('detail','图片精度',[['auto','自动'],['low','低'],['high','高']],'auto')),
    row('回复格式','跟随节点「输出」。JSON 按字段结构校验，文本和 Markdown 可流式返回。',
      note(({0:'文本',1:'Markdown',2:'JSON 结构化'})[value.responseFormat]||'跟随节点')));
}
