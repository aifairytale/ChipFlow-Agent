// Base catalog: langgenius/dify-official-plugins c559564. TeamoRouter profiles
// and the corresponding capability overrides are documented in TEAMOROUTER.md.
const catalog=/* cf-catalog */;
const compatibleProviders=/* cf-compatible */;
const brands={deepseek:'DeepSeek',tongyi:'通义千问',openai:'OpenAI',gemini:'Gemini',anthropic:'Anthropic',SEED:'豆包',Llama:'Ollama',...Object.fromEntries(compatibleProviders.map(v=>[v.id,v.name]))};
const vendorID=p=>(p.Class==='GPT'&&compatibleProviders.find(v=>v.endpoint===p.Endpoint?.replace(/\/$/,''))?.id)||({GPT:'openai',DeekSeek:'deepseek',Claude:'anthropic',QWen:'tongyi',Gemini:'gemini'})[p.Class]||p.Class;
const providerName=p=>brands[vendorID(p)]||p.Class;
const keyLabel=(p,key)=>p.Keys[key]?.replace(/ · ••••.{4}$/,'')||'配置密钥';
const currentKey=p=>p.Current||p.Models[0]?.key;
const modelRevisionKey='chipflow-model-revision';
function notifyModelsChanged(){
  window.dispatchEvent(new Event('cf-models'));
  // Only send an invalidation token to other tabs, never supplier or credential data.
  try{window.localStorage.setItem(modelRevisionKey,Date.now()+'-'+Math.floor(Math.random()*1e9))}catch{}
}
function modelTags(p,id){
  const spec=catalog[vendorID(p)]?.[id.replace(/\[1M\]$/,'')];
  const row=p.Models?.find(m=>m.model===id);
  const teamo=teamoPreset(p,p.URLs?.[row?.key])&&(p.Class==='GPT'||id.startsWith('claude-opus-5-6'));
  const tags=['LLM','CHAT'];
  if(!spec)return tags.concat('能力待确认');
  const limit=n=>n?n.toLocaleString('en-US'):'未标明';
  tags.push('上下文 '+limit(spec.context),'最大输出 '+limit(spec.output));
  const media=[spec.vision&&'图像',!teamo&&spec.audio&&'音频',spec.video&&'视频'].filter(Boolean);
  tags.push(media.length?'多模态 · '+media.join(' / '):'文本');
  if(spec.tools||teamo)tags.push('工具调用');
  if(teamo)tags.push(p.Class==='GPT'?'Responses':'Messages','结构化输出');
  return tags;
}
function providerIcon(p){
  if(p.Icon&&!(p.Class==='GPT'&&vendorID(p)!=='openai'))return p.Icon;
  const name=providerName(p).slice(0,1);
  return 'data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="9" fill="#5854ea"/><text x="16" y="22" fill="white" text-anchor="middle" font-size="18">'+name+'</text></svg>');
}
async function providerRequest(Action='list',body={}){
  const response=await fetch('/api/chipflow/providers',{method:'POST',headers:{'Content-Type':'application/json','X-ChipFlow':'A2A'},body:JSON.stringify({Action,...body})});
  const result=await response.json().catch(()=>null);
  if(!response.ok||!Array.isArray(result?.data))throw Error(response.status===400?result?.error||'保存失败，请检查配置并刷新重试':'无法访问模型管理，请检查管理员权限');
  if(Action==='list')window.cfDeepSeekIDs=new Set(result.data.filter(p=>vendorID(p)==='deepseek').flatMap(p=>p.Models.map(m=>String(m.id))));
  return result.data;
}
// Each credential id already incorporates its URL. Share checks across the picker and settings.
const liveProbes=new Map();
// Results belong to a list snapshot. A later list must win, even if the new
// failure has a shorter cache lifetime than the previous successful check.
const snapshotHealth=new WeakMap();
const boundLight=new WeakMap();
const supplierId=(p,id)=>JSON.stringify([p.Class,p.Endpoint,id]);
function checkCredential(p,id,model){
  const token=supplierId(p,id);
  if(liveProbes.has(token))return liveProbes.get(token);
  const task=(async()=>{
    let error='';
    try{
      await providerRequest('test',{Auto:true,Class:p.Class,Endpoint:p.Endpoint,Names:[model],Select:id});
    }catch(e){error=e.message}
    let next;
    try{
      const rows=await providerRequest();
      next=rows.find(row=>row.Class===p.Class&&row.Endpoint===p.Endpoint);
    }catch(e){error=e.message}
    const state={verified:next?.Verified?.[id]||0,due:next?.NextCheck?.[id]||Math.floor(Date.now()/1000)+300,error};
    // Do not keep a previous green light on a transport failure.
    if(error)state.verified=0;
    if(error)state.due=Math.floor(Date.now()/1000)+300;
    return state;
  })().finally(()=>liveProbes.delete(token));
  liveProbes.set(token,task);
  return task;
}
function credentialLight(node,p,id,auto){
  if(!node||!id)return;
  const token=supplierId(p,id);
  const model=p.Models.find(m=>m.enabled&&m.key===id)||p.Models.find(m=>m.enabled);
  const now=Date.now()/1000;
  boundLight.set(node,token);
  if(!snapshotHealth.has(p))snapshotHealth.set(p,new Map());
  const cache=snapshotHealth.get(p);
  const stored={verified:p.Verified?.[id]||0,due:p.NextCheck?.[id]||0};
  const state=cache.get(id)||stored;
  const draw=(kind,label)=>{
    node.className='cf-credential-light '+({ok:'coz-fg-hglt-green',failed:'coz-fg-hglt-red',loading:'coz-fg-hglt',idle:'coz-fg-dim'}[kind]);
    node.dataset.state=kind;
    node.setAttribute('role','img');node.setAttribute('aria-label',label);node.title=label;
    const color={ok:'var(--coz-fg-hglt-green,#00b642)',failed:'var(--coz-fg-hglt-red,#db394e)',loading:'var(--coz-fg-hglt,#5149ef)',idle:'var(--coz-fg-dim,#abadbc)'}[kind];
    Object.assign(node.style,{display:'inline-block',width:'7px',height:'7px',flex:'none',borderRadius:'50%',background:color,verticalAlign:'middle'});
  };
  const display=s=>s.verified?draw('ok','连接验证成功 · '+new Date(s.verified*1000).toLocaleString()):
    draw('failed',s.error||'连接失败，请检查密钥、接口地址和模型权限');
  if(state.due>now)return display(state);
  if(!liveProbes.has(token)&&(!auto||!model))return draw('idle',model?'尚未验证':'没有已启用的模型');
  draw('loading','正在验证连接');
  checkCredential(p,id,model?.model).then(s=>{
    cache.set(id,s);
    if(node.isConnected&&boundLight.get(node)===token)display(s);
  });
}
function svgElement(tag,attrs,...children){
  const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [k,v] of Object.entries(attrs))if(k!=='key')node.setAttribute(k==='viewBox'?k:k.replace(/[A-Z]/g,c=>'-'+c.toLowerCase()),v);
  node.append(...children);
  return node;
}
function selectedCredential(h=svgElement){
  return h('svg',{key:'check',width:16,height:16,viewBox:'0 0 16 16','aria-hidden':true,fill:'none'},
    h('path',{d:'M2.8 8.2 6.4 11.6 13.3 4.4',stroke:'var(--coz-fg-hglt,#5149ef)',strokeWidth:2,strokeLinecap:'round',strokeLinejoin:'round'}));
}
/* workspace-only */
async function providerRows(space,f){
  if(![-1,907].includes(f.res_type_filter?.[0]??-1)||f.publish_status_filter>0)return [];
  return (await providerRequest()).filter(p=>currentKey(p)&&providerName(p).toLowerCase().includes((f.name||'').trim().toLowerCase())).map(p=>({
    space,res_type:907,res_id:'provider-'+p.Class+'-'+encodeURIComponent(p.Endpoint),key:'provider-'+p.Class+p.Endpoint,
    name:providerName(p),desc:p.Models.filter(m=>m.enabled).length+' / '+p.Models.length+' 个模型已启用 · 实例共享',
    icon:providerIcon(p),creator_name:'管理员',edit_time:p.Updated,provider:p
  }));
}
function providerConfig(jsx,Menu,space,reload,TableAction){
  const edit=row=>openProviders(reload,row.provider);
  return {target:[907],typeFilter:{label:'大模型',value:907},
    renderCreateMenu:()=>jsx(Menu.Item,{icon:jsx('svg',{width:'1em',height:'1em',viewBox:'0 0 24 24',stroke:'currentColor',strokeWidth:1.6,fill:'none',children:jsx('path',{d:'M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10'})}),children:'大模型',onClick:()=>openProviders(reload)},'models'),
    onItemClick:edit,renderActions:row=>jsx(TableAction,{deleteProps:{hide:true},actionList:[{actionKey:'configure-model',actionText:'配置供应商',handler:()=>edit(row)}]})};
}
/* supplier-editor */
function providerDefaultURL(p){
  return compatibleProviders.find(v=>v.id===vendorID(p))?.endpoint||({deepseek:'https://api.deepseek.com',openai:'https://api.openai.com/v1'})[vendorID(p)]||'供应商默认地址';
}
function teamoPreset(p,url=''){
  if(!/^https:\/\/api\.teamorouter\.com(?:\/v1)?\/?$/.test(url.trim()))return;
  if(p.Class==='Claude')return 'claude-opus-5-6';
  if(p.Class==='GPT'&&vendorID(p)==='openai')return 'gpt-6.3-astra';
}
function providerDefaults(p){
  const vendor=vendorID(p),defaults=Object.keys(catalog[vendor]||{});
  const preferred={
    openai:['gpt-6.3-astra','gpt-6.2-astra'],
    anthropic:['claude-opus-5-6','claude-sonnet-5-5','claude-opus-5','claude-sonnet-5'],
    deepseek:['deepseek-v4-flash','deepseek-v4-pro']
  }[vendor]||[];
  if(p.Class==='SEED')defaults.push('doubao-seed-1-6-250615');
  if(p.Class==='Llama')defaults.push('qwen3:8b');
  return [...new Set([...preferred.filter(id=>defaults.includes(id)),...defaults])].slice(0,5);
}
function selectedModels(selected,custom=''){
  const ids=[...new Set([...selected,...custom.split(/[,，\n]/)].map(x=>x.trim()).filter(Boolean))];
  if(!ids.length)throw Error('请至少勾选或添加一个模型');
  if(ids.length>32)throw Error('首次最多添加 32 个模型');
  if(ids.some(id=>/\s/.test(id)||new TextEncoder().encode(id).length>128))throw Error('模型 ID 不能有空白字符，长度不能超过 128 字节');
  return ids;
}
function initialModelPicker(form,p,msg){
  const box=form.querySelector('fieldset'),list=box.querySelector('.cf-model-options');
  const custom=box.querySelector('input[name=custom]'),count=box.querySelector('output');
  const checks=new Map();
  const values=()=>[...checks].filter(([,input])=>input.checked).map(([id])=>id);
  const all=box.querySelector('legend button');
  const update=()=>{
    const n=values().length;
    count.textContent='已选 '+n+' 个';
    all.hidden=!checks.size;
    all.textContent=n?'清空选择':'全选';
    msg.textContent='';
  };
  all.onclick=()=>{
    const checked=!values().length;
    for(const input of checks.values())input.checked=checked;
    update();
  };
  function add(id){
    if(!checks.has(id)){
      const label=document.createElement('label'),input=document.createElement('input');
      input.type='checkbox';input.value=id;input.onchange=update;label.append(input,document.createTextNode(id));
      list.append(label);checks.set(id,input);
    }
    checks.get(id).checked=true;
  }
  providerDefaults(p).forEach(add);
  update();
  function apply(){
    const ids=selectedModels(values(),custom.value);
    ids.forEach(add);
    custom.value='';update();
    return ids;
  }
  const append=()=>{
    if(!custom.value.trim())return custom.focus();
    try{apply();list.scrollTop=list.scrollHeight;custom.focus()}catch(e){msg.textContent=e.message}
  };
  box.querySelector('.cf-custom button').onclick=append;
  custom.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();append()}};
  return apply;
}
function credentialDialog(p,save,id){
  const {Class}=p,editing=!!id,first=!editing&&!currentKey(p),required=!editing&&Class!=='Llama';
  const modal=skillDialog(editing?'编辑 API 密钥':'API 密钥授权配置',`<style>
    dialog.cf-auth{width:min(540px,94vw);padding:24px;overflow:auto;box-sizing:border-box;overscroll-behavior:contain}
    .cf-auth form>label{display:block;font-weight:500;margin-top:14px}
    .cf-auth form>label input,.cf-auth input[name=custom]{display:block;box-sizing:border-box;width:100%;margin-top:6px;padding:10px 12px;background:var(--coz-mg-primary,#f1f2f7);border:1px solid transparent;border-radius:8px;font-weight:400}
    .cf-auth input:focus-visible{outline:1px solid var(--coz-mg-hglt-plus,#5149ef)}
    .cf-auth small{line-height:1.6}
    .cf-auth footer{margin:18px 0 0}
    .cf-auth [role=alert]{font-size:13px;margin-top:8px}
    .cf-auth fieldset{border:none;padding:0;margin:16px 0 0;min-width:0}
    .cf-auth legend{display:block;width:100%;font-weight:500;padding:0}
    .cf-auth output{margin-left:8px;font-weight:400;font-size:12px;color:var(--coz-fg-secondary,#63667e)}
    .cf-auth legend button{float:right;font-size:12px;color:var(--coz-fg-hglt,#5149ef);padding:2px 5px}
    @media(max-height:760px){dialog.cf-auth{max-height:92vh;padding:18px 22px}.cf-auth form>label{margin-top:10px}}
    .cf-model-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(200px,100%),1fr));gap:6px;margin:8px 0;max-height:168px;overflow:auto}
    .cf-model-options label{display:flex;align-items:center;padding:7px 9px;gap:7px;font-size:13px;overflow-wrap:anywhere;cursor:pointer;border-radius:8px;border:1px solid var(--coz-stroke-primary,#dddfea)}
    .cf-model-options label:has(:checked){background:var(--coz-mg-hglt-secondary,#f2f2ff);border-color:#5149ef35}
    .cf-model-options input{flex:none;width:15px;height:15px;margin:0;accent-color:#5149ef;cursor:pointer}
    .cf-auth .cf-custom{display:flex;gap:8px;align-items:stretch}
    .cf-auth input[name=custom]{margin:0;flex:1;min-width:0}
    .cf-auth .cf-custom button{color:var(--coz-fg-hglt,#5149ef);border:1px solid var(--coz-stroke-primary,#dddfea)}
  </style><small id="scope"></small>
  <form><label>密钥名称<input name="alias" maxlength="64" placeholder="例如：研发团队" autocomplete="off"></label>
  <label>API Key <span class="coz-fg-hglt-red">${required?'*':''}</span><input name="secret" type="password" maxlength="4096" autocomplete="new-password" placeholder="${editing?'留空保留原密钥':'请输入 API Key'}" ${required?'required':''}></label>
  <label>API Base URL<input name="base" type="url" maxlength="1024" autocomplete="off"></label>
  <small style="margin-top:6px">留空使用供应商默认地址。密钥会发送至此地址，请确认服务可信。${editing?'更换服务器或协议时请重新输入密钥。':''}</small>
  ${first?'<fieldset><legend>选择模型<output aria-live="polite"></output><button type="button"></button></legend><div class="cf-model-options"></div><div class="cf-custom"><input name="custom" aria-label="自定义模型 ID" placeholder="自定义模型 ID，多个用逗号分隔" autocomplete="off"><button type="button">添加</button></div></fieldset>':''}
  <small style="margin-top:10px">${first?'仅添加选中的模型。':'现有模型列表保持不变。'}自动验证连接可能产生少量费用。</small>
  <footer><button type="button">取消</button><button type="submit" class="brand">${editing?'保存修改':'保存密钥'}</button></footer></form>`);
  modal.classList.add('cf-auth');
  const form=modal.querySelector('form'),submit=form.querySelector('[type=submit]'),msg=modal.querySelector('[role=alert]');
  const {alias,secret,base}=form.elements;
  const selected=first?initialModelPicker(form,p,msg):()=>[];
  modal.querySelector('#scope').textContent=providerName(p)+' · 此配置由所有空间共享。';
  base.placeholder=providerDefaultURL(p);
  if(editing){
    alias.value=keyLabel(p,id);
    base.value=p.URLs?.[id]||'';
    alias.required=true;
  }
  form.querySelector('footer [type=button]').onclick=()=>modal.close();
  modal.addEventListener('close',()=>form.reset(),{once:true});
  form.onsubmit=async e=>{
    e.preventDefault();
    if(submit.disabled)return;
    const Alias=alias.value.trim(),Key=secret.value.trim();
    const BaseURL=base.value.trim()||compatibleProviders.find(v=>v.id===vendorID(p))?.endpoint||'';
    if(editing&&!Alias){msg.textContent='请输入密钥名称';return}
    if(required&&!Key){msg.textContent='请输入 API Key';return}
    if(BaseURL&&!/^https?:\/\//i.test(BaseURL)){msg.textContent='请填写 HTTP 或 HTTPS 地址';return}
    if(/^http:/i.test(BaseURL)&&Key&&!confirm('HTTP 将明文传输密钥，确认使用该地址？'))return;
    submit.disabled=true;
    try{
      const params={Alias,Key,BaseURL,...(editing?{Select:id}:{Names:selected()})};
      if(await save(editing?'edit':'add',params,msg))modal.close();
    }catch(e){msg.textContent=e.message}
    finally{submit.disabled=false}
  };
  return modal;
}
function confirmProviderRemoval(title,detail,action){
  const modal=skillDialog(title,'<p style="line-height:1.65;overflow-wrap:anywhere"></p><footer><button type="button">取消</button><button type="button" class="brand" style="background:#ce3545">确认删除</button></footer>');
  modal.querySelector('p').textContent=detail;
  const [cancel,ok]=modal.querySelectorAll('footer button');
  cancel.onclick=()=>modal.close();
  ok.onclick=async()=>{
    ok.disabled=true;
    try{if(await action(modal.querySelector('[role=alert]')))modal.close()}
    finally{ok.disabled=false}
  };
}
async function openProviders(reload,focus,showKeys=false){
  // A direct add from the model selector or admin has no underlying settings dialog.
  if(focus&&showKeys==='add'){
    const {Class,Endpoint}=focus;
    return credentialDialog(focus,async(action,params,msg)=>{
      try{
        await providerRequest(action,{Class,Endpoint,...params});
      }catch(e){msg.textContent=e.message;return false}
      notifyModelsChanged();
      reload();
      const rows=await providerRequest().catch(()=>[]);
      const updated=rows.find(p=>p.Class===Class&&p.Endpoint===Endpoint);
      const enabled=updated?.Models.find(m=>m.enabled);
      if(enabled)for(const id of Object.keys(updated.Keys)){
        if(!Object.hasOwn(focus.Keys,id))checkCredential(updated,id,enabled.model);
      }
      return true;
    });
  }
  const d=skillDialog('模型供应商',`<style>
    dialog.cf-providers{width:min(850px,94vw);overflow:auto}
    .cf-providers article{border:1px solid var(--coz-stroke-primary,#dddfea);border-radius:12px;padding:16px;margin:12px 0}
    .cf-providers h3{font-size:14px;margin:20px 0 10px;font-weight:600}
    .cf-skills.cf-providers section{margin:0;flex-wrap:wrap;min-height:34px}
    .cf-providers strong{font-size:16px;flex:1}
    .cf-providers aside{padding:12px;background:var(--coz-mg-primary,#f4f5fa);border-radius:8px;margin:10px 0}
    .cf-skills.cf-providers aside section{margin:6px 0}
    .cf-providers .model{border-top:1px solid var(--coz-stroke-primary,#e6e7ee);padding:9px 0;margin-top:6px}
    .cf-providers .model span{flex:1;overflow-wrap:anywhere}
    .cf-providers .switch{appearance:none;position:relative;background:#9899a6;border-radius:16px;width:32px;height:18px;cursor:pointer}
    .cf-providers .switch:checked{background:var(--coz-mg-hglt-plus,#5149ef)}
    .cf-providers .switch:before{content:'';position:absolute;width:14px;height:14px;left:2px;top:2px;background:white;border-radius:50%}
    .cf-providers .switch:checked:before{left:16px}
    .cf-providers button{display:inline-flex;align-items:center;gap:5px}
    dialog.cf-skills.cf-providers [hidden]{display:none!important}
    .cf-providers button:disabled{opacity:.55;cursor:default}
    .cf-providers .cf-chip{border:1px solid var(--coz-stroke-primary,#dedfe8);border-radius:5px;padding:2px 4px;font-size:11px}
    .cf-skills.cf-providers .model{display:grid;grid-template-columns:22px minmax(120px,1fr) minmax(0,3fr) auto 30px;gap:8px;align-items:center}
    .cf-providers .cf-model-tags{display:flex;flex-wrap:wrap;gap:4px;min-width:0}
    .cf-providers .cf-model-tags small{overflow-wrap:anywhere}
    .cf-providers .cf-icon-action{width:30px;height:30px;padding:0;justify-content:center;flex:none;color:var(--coz-fg-secondary,#535d73)}
    .cf-providers .cf-icon-action svg{width:16px;height:16px}
    .cf-providers .cf-icon-action:enabled:hover{color:var(--coz-fg-hglt,#5149ef);background:#5149ef10}
    .cf-providers .cf-delete:enabled:hover{color:#ce3545;background:#ce354512}
    .cf-providers .cf-actions{display:flex;align-items:center;gap:3px;margin-left:auto}
    .cf-providers .switch{flex:none;margin:0}
    @media(max-width:720px){
      .cf-skills.cf-providers .model{grid-template-columns:22px minmax(0,1fr) auto 30px}
      .cf-providers .cf-model-tags{grid-area:2/2/3/-1}
      .cf-providers .cf-key-address{order:2;min-width:100%}
    }
    .cf-providers .cf-credential{display:inline-flex;align-items:center;gap:6px;opacity:1;color:var(--coz-fg-secondary,#63667e)}
    .cf-providers .cf-endpoint{margin:2px 0 5px;line-height:18px}
    .cf-providers .cf-key-name{margin-right:auto;overflow-wrap:anywhere;min-width:0;max-width:100%}
    .cf-providers .cf-key-name,.cf-providers .cf-key-name[aria-pressed=true]{color:#354052;background:transparent;opacity:1;font-weight:500}
    .dark .cf-providers .cf-key-name,.dark .cf-providers .cf-key-name[aria-pressed=true]{color:var(--coz-fg-primary,#e3e7ef)}
    .cf-providers .cf-key-name:enabled:hover{background:#5149ef0d}
    .cf-providers .cf-key-name svg{flex:none}
    .cf-providers .cf-key-address{max-width:45%}
    .cf-providers .cf-key-info{line-height:1.6;margin-bottom:8px}
    .cf-providers .model span{min-width:0}
    .cf-providers>small{padding-top:10px}
  </style><main>正在加载…</main><small>与管理后台共享配置。切换密钥、停用或删除模型会影响所有空间，工作流的模型列表将自动更新。</small>`);
  d.classList.add('cf-providers');
  const root=d.querySelector('main'),error=d.querySelector('[role=alert]');
  function el(parent,tag,text='',cls=''){
    const child=document.createElement(tag);child.textContent=text;child.className=cls;parent.append(child);return child;
  }
  function button(parent,text,fn,cls){const b=el(parent,'button',text,cls);b.onclick=fn;return b}
  function mark(b,path='M3 8h10M8 3v10'){
    b.insertAdjacentHTML('afterbegin','<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+path+'"/></svg>');
  }
  function iconButton(parent,kind,label,fn){
    const b=button(parent,'',fn,'cf-icon-action cf-'+kind);
    b.type='button';b.title=label;b.setAttribute('aria-label',label);
    mark(b,kind==='edit'?'M9.8 3.5l2.7 2.7M2 14l3.5-.8 8-8a1.9 1.9 0 0 0-2.7-2.7l-8 8L2 14Z':
      'M2 4h12M6 4V2h4v2M3.5 4l.7 9a1 1 0 0 0 1 1h5.6a1 1 0 0 0 1-1l.7-9M6.5 7v4m3-4v4');
    return b;
  }
  async function render(addedTo){
    const rows=(await providerRequest()).sort((a,b)=>providerName(a).localeCompare(providerName(b),"zh"));
    root.replaceChildren();
    if(focus)button(root,'‹ 全部供应商',()=>{focus=null;render().catch(fail)});
    for(const active of [true,false]){
      const providers=rows.filter(p=>Boolean(currentKey(p))===active&&(!focus||focus.Class===p.Class&&focus.Endpoint===p.Endpoint));
      if(!providers.length)continue;
      el(root,'h3',active?'已配置':'待配置');
      for(const p of providers)card(p,addedTo);
    }
  }
  function fail(e){error.textContent=e.message;error.scrollIntoView({block:'nearest'})}
  function card(p,addedTo){
    const {Class,Endpoint,Models,Keys}=p;
    const area=el(root,'article'),head=el(area,'section');
    {const img=el(head,'img');img.src=providerIcon(p);img.width=28;img.height=28}
    el(head,'strong',providerName(p));
    const current=currentKey(p);
    const same=Models.every(m=>m.key===current);
    const defaultURL=providerDefaultURL(p);
    if(current){
      const badge=el(head,'small','','cf-credential');
      if(same)credentialLight(el(badge,'i'),p,current,true);
      el(badge,'span',same?keyLabel(p,current):'多组密钥');
    }
    const configure=button(head,current?'配置':'添加 API 密钥',()=>{if(current)panel.hidden=!panel.hidden;else authorize()},current?'':'brand');
    if(!current)mark(configure);
    if(current&&same)el(area,'small',p.URLs?.[current]||defaultURL,'cf-endpoint');
    const panel=el(area,'aside');
    const added=addedTo?.Class===Class&&addedTo?.Endpoint===Endpoint;
    panel.hidden=!current||!(focus&&showKeys===true||added);
    const save=async(action,params,msg)=>{
      error.textContent=['models','test'].includes(action)?'正在验证连接…':'';root.inert=true;
      try{
        await providerRequest(action,{Class,Endpoint,...params});
        error.textContent="";notifyModelsChanged();reload();await render(action==='add'||!panel.hidden?p:undefined);
      }catch(e){if(msg)msg.textContent=e.message;else fail(e);return false}
      finally{root.inert=false}
      return true;
    };
    const authorize=()=>credentialDialog(p,save);
    const line=el(panel,'section');
    el(line,'strong','API 密钥');
    if(!current)return;
    mark(button(line,'添加 API 密钥',authorize));
    el(panel,'small','自动验证已启用的模型，可能产生少量费用。绿色表示最近一次连接成功。','cf-key-info');
    for(const [id,label] of Object.entries(Keys)){
      const line=el(panel,'section');
      const inUse=Models.some(m=>m.key===id);
      const active=inUse||(!Models.length&&current===id);
      const choose=button(line,'',()=>save('switch',{Select:id}),'cf-key-name');
      choose.setAttribute('aria-pressed',String(active));
      if(active)choose.append(selectedCredential());
      const justAdded=added&&!Object.hasOwn(addedTo.Keys,id);
      credentialLight(el(choose,'i'),p,id,active||justAdded);
      el(choose,'span',label);
      el(line,'small',p.URLs?.[id]||defaultURL,'cf-key-address');
      choose.disabled=active&&same;
      const actions=el(line,'div','','cf-actions');
      iconButton(actions,'edit','编辑密钥 '+keyLabel(p,id),()=>credentialDialog(p,save,id));
      const del=iconButton(actions,'delete','删除密钥 '+keyLabel(p,id),()=>confirmProviderRemoval(
        '删除 API 密钥','确定删除「'+keyLabel(p,id)+'」？此操作将影响所有空间。',msg=>save('remove',{Select:id},msg)));
      del.disabled=inUse;if(inUse)del.title='这把密钥正在使用，请先切换至其他密钥';
    }
    const modelHead=el(area,'section'),list=el(area,'div');
    const collapse=button(modelHead,Models.length+' 个模型',()=>{list.hidden=!list.hidden;collapse.firstChild.style.transform=list.hidden?'rotate(-90deg)':'';collapse.setAttribute('aria-expanded',String(!list.hidden))});
    mark(collapse,'M4 6l4 4 4-4');
    const addModels=el(list,'section');addModels.hidden=true;
    const names=el(addModels,'input');names.placeholder='输入模型 ID，多个用逗号分隔';
    names.setAttribute('aria-label','添加模型 ID');
    const plus=button(modelHead,'添加模型',()=>{list.hidden=false;addModels.hidden=!addModels.hidden;if(!addModels.hidden)names.focus()});mark(plus);plus.style.marginLeft='auto';
    if(focus&&showKeys==='model'){showKeys=false;plus.click()}
    button(addModels,'添加',()=>{
      const Names=names.value.split(/[,，]/).map(x=>x.trim()).filter(Boolean);
      if(!Names.length||Names.length>5)return fail(Error('每次可添加 1 至 5 个模型'));
      return save('models',{Names,Select:current});
    },'brand');
    for(const m of Models){
      const row=el(list,'section','','model');
      const img=el(row,'img');img.src=providerIcon(p);img.width=20;
      const caption=el(row,'span',m.model);caption.title=m.name;
      const tags=el(row,'div','','cf-model-tags');
      for(const t of modelTags(p,m.model))el(tags,'small',t,'cf-chip');
      if(!same)el(tags,'small',keyLabel(p,m.key));
      const toggle=el(row,'input','','switch');toggle.type='checkbox';toggle.checked=m.enabled;
      toggle.setAttribute('role','switch');toggle.setAttribute('aria-label',m.name);
      toggle.onchange=async()=>{if(!await save('toggle',{ID:m.id,Enabled:toggle.checked}))toggle.checked=m.enabled};
      iconButton(row,'delete','删除模型 '+m.model,()=>confirmProviderRemoval(
        '删除模型','确定从所有空间移除「'+m.model+'」？引用它的工作流需要重新选模型。供应商密钥会保留。',
        msg=>save('delete_model',{ID:m.id},msg)));
    }
  }
  try{await render()}catch(e){root.textContent='';fail(e)}
}
/* workflow-only */
// The workflow service, the node form and the supplier picker otherwise hold
// separate snapshots. Refresh the native service so selecting a newly added
// model also gets Coze's parameters, tools, vision and output capabilities.
const ModelSync=(()=>{
  const entries=new WeakMap(),active=new Set();
  let revision=0;
  function entry(service){
    if(!entries.has(service))entries.set(service,{service,version:0,listeners:new Set()});
    return entries.get(service);
  }
  async function load(service,context){
    const state=entry(service);
    state.context=context;
    state.version=revision;
    await service.load();
    context.models=service.getModels();
  }
  async function refresh(state){
    if(state.loading||state.version===revision)return;
    state.loading=true;
    try{
      while(state.listeners.size&&state.version!==revision){
        const requested=revision;
        try{await state.service.load(true)}
        catch{
          // The native fetcher reports the error. Keep the last good list
          // and retry on the next subscription or configuration change.
          if(requested!==revision)continue;
          break;
        }
        if(requested!==revision)continue;
        const models=state.service.getModels();
        state.version=requested;
        if(state.context)state.context.models=models;
        for(const notify of state.listeners)notify(models);
      }
    }finally{state.loading=false}
  }
  function subscribe(service,notify){
    if(!service)return;
    const state=entry(service);
    state.listeners.add(notify);
    active.add(state);
    if(state.version===revision)notify(service.getModels());
    else refresh(state);
    return ()=>{
      state.listeners.delete(notify);
      if(!state.listeners.size)active.delete(state);
    };
  }
  function useUpdates(React,service,setModels){
    React.useEffect(()=>subscribe(service,setModels),[service,setModels]);
  }
  function useModels(React,service){
    const [models,setModels]=React.useState(()=>service?.getModels()||[]);
    useUpdates(React,service,setModels);
    return models;
  }
  function refreshPending(){
    for(const state of active)refresh(state);
  }
  window.addEventListener?.('cf-models',()=>{revision++;refreshPending()});
  window.addEventListener?.('online',refreshPending);
  window.addEventListener?.('storage',event=>{
    if(event.key===modelRevisionKey)window.dispatchEvent(new Event('cf-models'));
  });
  return {load,subscribe,useUpdates,useModels,refreshPending,get revision(){return revision}};
})();
function LLMLogo({React,form,useModels,css,fallback}){
  // The canvas and the side sheet share this header but may mount outside the
  // form context. Subscribe to the same node events as Coze's form provider.
  const subscribe=React.useCallback(notify=>{
    const change=form?.onDataChange(notify);
    const init=form?.formModel?.onInitialized(notify);
    return ()=>{change?.dispose();init?.dispose()};
  },[form]);
  const id=React.useSyncExternalStore(subscribe,()=>form?.formModel?.getFormItemValueByPath('/')?.model?.modelType);
  const {models}=useModels();
  const src=id&&models.find(model=>String(model.model_type)===String(id))?.model_icon;
  const [failed,setFailed]=React.useState('');
  if(!src||src===failed)return fallback;
  return React.createElement('img',{key:src,className:css,width:24,height:24,alt:'',
    style:{objectFit:'contain',borderRadius:6,flexShrink:0},src,onError:()=>setFailed(src)});
}
// Keep the floating menu in the selector's DOM for Semi's outside-click handling.
// The native top layer escapes the scroll container without moving the model rows.
function useKeyMenu(React,menu,setMenu,opened){
  const anchor=React.useRef(null),popup=React.useRef(null);
  React.useLayoutEffect(()=>{
    const trigger=anchor.current,box=popup.current;
    if(!opened||!menu||!box||!trigger)return;
    const host=trigger.closest('.cf-mg');
    const native=typeof box.showPopover==='function';
    if(native){box.setAttribute('popover','manual');box.showPopover()}
    function place(){
      const a=trigger.getBoundingClientRect(),boundary=host.getBoundingClientRect();
      if(a.bottom<boundary.top||a.top>boundary.bottom){setMenu('');return}
      const width=box.offsetWidth;
      const below=window.innerHeight-a.bottom-14,above=a.top-14;
      const up=below<Math.min(box.scrollHeight,300)&&above>below;
      box.style.maxHeight=Math.max(80,Math.min(320,up?above:below))+'px';
      const left=Math.max(8,Math.min(a.right-width,window.innerWidth-width-8));
      const top=up?a.top-box.offsetHeight-5:a.bottom+5;
      box.style.left=(native?left:left-boundary.left+host.scrollLeft)+'px';
      box.style.top=(native?top:top-boundary.top+host.scrollTop)+'px';
    }
    const outside=e=>{
      if(!box.contains(e.target)&&!trigger.contains(e.target))setMenu('');
    };
    const escape=e=>{
      if(e.key!=='Escape'||document.querySelector('dialog[open]'))return;
      e.preventDefault();e.stopPropagation();setMenu('');trigger.focus({preventScroll:true});
    };
    place();
    const observer=new ResizeObserver(place);
    observer.observe(trigger);observer.observe(box);
    window.addEventListener('resize',place);
    window.addEventListener('scroll',place,true);
    document.addEventListener('pointerdown',outside,true);
    document.addEventListener('focusin',outside,true);
    document.addEventListener('keydown',escape,true);
    return ()=>{
      observer.disconnect();
      window.removeEventListener('resize',place);
      window.removeEventListener('scroll',place,true);
      document.removeEventListener('pointerdown',outside,true);
      document.removeEventListener('focusin',outside,true);
      document.removeEventListener('keydown',escape,true);
      if(native&&box.matches(':popover-open'))box.hidePopover();
    };
  },[opened,menu]);
  return {anchor,popup};
}
function ModelGroups({React,opened,hidden,disabled,modelList,selectedModelId,onModelClick}){
  const h=React.createElement;
  const [rows,setRows]=React.useState(null),[query,setQuery]=React.useState('');
  const [fold,setFold]=React.useState({}),[menu,setMenu]=React.useState(''),[error,setError]=React.useState('');
  const [busy,setBusy]=React.useState(false);
  const {anchor,popup}=useKeyMenu(React,menu,setMenu,opened&&!hidden);
  React.useEffect(()=>{
    if(!opened){setQuery('');setMenu('');return}
    ModelSync.refreshPending();
    let request=0;
    const load=async()=>{
      const current=++request;
      const list=await providerRequest().catch(()=>[]);
      if(current===request)setRows(list);
    };
    load();window.addEventListener('cf-models',load);
    return ()=>{request++;window.removeEventListener('cf-models',load)};
  },[opened]);
  if(hidden||!opened)return null;
  const groups=new Map(),byID=new Map();
  for(const p of rows||[])for(const m of p.Models)byID.set(m.id,{p,m});
  const term=query.toLowerCase().trim();
  for(const item of modelList){
    const id=String(item.model_type);
    const {p,m}=byID.get(id)||{};
    if((m&&!m.enabled)||(!m&&item.model_status_details?.is_upcoming_deprecated))continue;
    const name=p?providerName(p):String(item.model_series?.series_name||'其他模型');
    if(![name,item.name,m?.model,id,p?.Class].some(t=>typeof t==='string'&&t.toLowerCase().includes(term)))continue;
    const key=p?p.Class+p.Endpoint:String(name);
    if(!groups.has(key))groups.set(key,{p,name,items:[]});
    groups.get(key).items.push({item,m,id});
  }
  const btn=(text,click,props={})=>h('button',{type:'button',onClick:click,disabled:busy,...props},text);
  const sliders=()=>h('svg',{key:'config',width:16,height:16,viewBox:'0 0 20 20',stroke:'currentColor',fill:'none',strokeWidth:1.6,strokeLinecap:'round'},h('path',{d:'M3 6h2m4 0h8M3 14h8m4 0h2'}),h('circle',{cx:7,cy:6,r:2}),h('circle',{cx:13,cy:14,r:2}));
  const dot=(p,id,auto=true)=>h('i',{key:'dot',ref:node=>credentialLight(node,p,id,auto)});
  const children=[];
  for(const [key,{p,name,items}] of groups){
    const active=items.find(x=>x.id===String(selectedModelId))?.m?.key||items[0].m?.key;
    const closed=!term&&fold[key];
    children.push(h('div',{key,className:'cf-mg-head'},
      btn(name+(closed?'  ▸':'  ▾'),()=>setFold({...fold,[key]:!fold[key]}),{'aria-expanded':!closed}),
      p&&btn([dot(p,active),keyLabel(p,active),' ▾'],()=>setMenu(menu===key?'':key),{title:'配置 API 密钥','aria-expanded':menu===key,'aria-haspopup':'dialog',ref:menu===key?anchor:null})));
    if(p&&menu===key)children.push(h('div',{key:key+'-keys',className:'cf-mg-keys coz-bg-plus coz-fg-primary',ref:popup,role:'dialog','aria-label':'API 密钥'},
      h('div',{className:'cf-mg-head'},h('small',null,'API 密钥'),btn(sliders(),()=>{setMenu('');openProviders(()=>{},p,true)},{title:'配置密钥'})),
      ...Object.entries(p.Keys).map(([id,label])=>btn([active===id?selectedCredential(h):h('span',{key:'check',style:{width:16}}),dot(p,id,active===id),keyLabel(p,id)],async()=>{
        if(active===id){setMenu('');return}
        setBusy(true);setError('');
        try{
          await providerRequest('switch',{Class:p.Class,Endpoint:p.Endpoint,Select:id});
          notifyModelsChanged();setMenu('');
        }catch(e){setError(e.message)}finally{setBusy(false)}
      },{key:id,title:label,'aria-pressed':active===id})),
      btn('＋ 添加 API 密钥',()=>{setMenu('');openProviders(()=>{},p,'add')},{className:'cf-add'}),h('small',null,'切换后对所有空间生效')));
    if(!closed)for(const {item,id,m} of items){
      const selected=String(selectedModelId)===id;
      const icon=p?providerIcon(p):item.model_icon;
      children.push(btn([icon?h('img',{key:'img',src:icon,alt:'',width:20,height:20}):null,
        h('span',{key:'name'},item.name,m&&h('div',{className:'cf-tags'},...modelTags(p,m.model).map(t=>h('small',{key:t},t)))),selected?'✓':''],()=>onModelClick(item),{key:id,disabled:disabled||busy,
        className:'cf-mg-row'+(selected?' coz-mg-hglt-secondary':''),title:m?[m.model,...modelTags(p,m.model)].join(' · '):item.name,'aria-pressed':selected}));
    }
  }
  return h('div',{className:'cf-mg coz-bg-plus coz-fg-primary',onKeyDown:e=>{if(e.key!=='Escape')e.stopPropagation()}},
    h('style',null,`
    .cf-mg{position:relative;padding:12px;font-size:14px;max-height:48vh;overflow:auto}
    .cf-mg input{border:1px solid var(--coz-stroke-primary,#dedee8);border-radius:8px;padding:8px 10px;width:100%;color:inherit;background:var(--coz-bg-plus,#fff);margin-bottom:6px}
    .cf-mg input:focus{outline:1px solid var(--coz-mg-hglt-plus,#5149ef)}
    .cf-mg button{display:flex;align-items:center;gap:8px;border:0;color:inherit;cursor:pointer;padding:7px;border-radius:7px;background-color:transparent;text-align:left}
    .cf-mg button:hover,.cf-mg .cf-mg-row[aria-pressed=true]{background:var(--coz-mg-primary,#eeeef9)}
    .cf-mg-head{display:flex;justify-content:space-between;color:var(--coz-fg-secondary,#666885);font-size:13px}
    .cf-mg .cf-mg-row,.cf-mg-keys button{width:100%}
    .cf-mg-row span{flex:1;overflow-wrap:anywhere}
    .cf-tags{display:flex;flex-wrap:wrap;gap:4px;margin-top:4px}
    .cf-tags small{border:1px solid var(--coz-stroke-primary,#dedee8);border-radius:4px;font-size:11px;padding:1px 4px;color:var(--coz-fg-secondary,#656980)}
    .cf-mg .cf-foot{width:100%;margin-top:6px;border-top:1px solid var(--coz-stroke-primary,#dedee8);border-radius:0;padding-top:12px;color:var(--coz-fg-secondary,#656980)}
    .cf-mg-keys .cf-mg-head{align-items:center}
    .cf-mg-keys .cf-mg-head button{width:auto}
    .cf-mg-keys .cf-add{justify-content:center;border:1px solid var(--coz-stroke-primary,#dedee8);margin:6px 0}
    .cf-mg-keys small{color:var(--coz-fg-secondary,#656980)}
    .cf-mg .cf-mg-keys{position:absolute;inset:auto;z-index:10;margin:0;box-sizing:border-box;width:min(280px,94vw);color:var(--coz-fg-primary,#262940);font:inherit;background:var(--coz-bg-plus,#fff);overflow:auto;box-shadow:0 5px 22px #15173520,0 1px 4px #1517350a;padding:10px;border-radius:12px;border:1px solid var(--coz-stroke-primary,#dedee8)}
    .cf-mg .cf-mg-keys[popover]{position:fixed}
    .cf-mg-keys button{overflow-wrap:anywhere}
    .cf-mg-keys button[aria-pressed=true]{font-weight:500;background:transparent;color:#354052}
    .dark .cf-mg-keys button[aria-pressed=true]{color:var(--coz-fg-primary,#e3e7ef)}
    .cf-mg-keys svg{flex:none}
    .cf-mg-keys::backdrop{background:transparent;pointer-events:none}
    `),
    h('input',{type:'search',autoFocus:true,value:query,placeholder:'搜索模型','aria-label':'搜索模型',onChange:e=>{setQuery(e.target.value);setMenu('')}}),
    error&&h('small',{role:'alert'},error),
    children.length?children:h('p',null,rows?'没有匹配的模型':'正在加载…'),
    rows?.length?btn([sliders(),'模型供应商设置'],()=>openProviders(()=>{}),{className:'cf-foot'}):null);
}
