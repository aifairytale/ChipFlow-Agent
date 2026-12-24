// Shell and other source scripts can be inspected, never promoted to a runner input.
// The backend alone decides which files are runnable.
function previewScript(file){
  return file.runnable||/\.(?:sh|bash|zsh|fish|cmd|bat|ps1|psm1|vbs|ts|mts|cts|tsx|jsx|lua|rb|pl|php|r|tcl)$/i.test(file.name);
}
function scriptLabel(files,eligible=0){
  const readOnly=files?.filter(f=>!f.runnable&&previewScript(f)).length||0;
  if(!readOnly)return eligible+' 个脚本';
  if(!eligible)return readOnly+' 个脚本仅可预览';
  return (eligible+readOnly)+' 个脚本，'+readOnly+' 个仅可预览';
}
// Embed the same read-only browser in the import preview and the saved resource.
// Draft views have no execution or persistence endpoints.
async function mountRuntime(d,id,space,info,draft=null,initial='browse'){
  const native=!!info.native_run;
  d.innerHTML=`<style>
    .cf-runtime [hidden]{display:none!important}
    .cf-runtime nav{display:flex;gap:8px;border-bottom:1px solid var(--coz-stroke-primary,#e4e5ee);margin-bottom:14px}
    .cf-runtime nav button{font-weight:500;border-bottom:2px solid transparent;border-radius:0;padding:8px 12px}
    .cf-runtime nav button[aria-pressed=true]{color:var(--coz-fg-hglt,#5149ef);border-color:currentColor}
    .cf-runtime a{color:var(--coz-fg-hglt,#5149ef);text-decoration:none;cursor:pointer;overflow-wrap:anywhere}
    .cf-runtime nav a{margin-left:auto;align-self:center}
    .cf-runtime #browse{display:grid;grid-template-columns:36% minmax(0,1fr);height:min(490px,54vh);gap:16px}
    .cf-runtime #browse>div{display:flex;min-height:0;flex-direction:column;gap:8px;min-width:0}
    .cf-runtime #browse input{flex:none}
    .cf-runtime #paths,.cf-runtime #preview{overflow:auto}
    .cf-runtime #paths button{text-align:left;width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13px;line-height:22px}
    .cf-runtime #paths .active{background:var(--coz-mg-hglt,#5149ef0c);color:var(--coz-fg-hglt,#5149ef)}
    .cf-runtime #filename,.cf-runtime summary{overflow-wrap:anywhere;line-height:22px}
    .cf-runtime #filename{font-weight:500}
    .cf-runtime pre{padding:12px;font:12px/1.6 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;overflow:auto;margin:0;border-radius:8px;background:var(--coz-mg-primary,#f5f5fa)}
    .cf-runtime #preview{flex:1}
    .cf-runtime button:disabled{cursor:default;opacity:.5}
  </style>
  <nav><button data-view="browse">技能文件</button><button data-view="environment">运行环境</button><a download>下载原包</a></nav>
  <div id="browse"><div>
    <input type="search" placeholder="搜索文件路径" aria-label="搜索文件路径"><div class="cf-file-filter"><small id="count"></small><button id="scripts-only" aria-pressed="false">仅脚本</button></div><div id="paths"></div>
  </div><div>
    <div class="cf-file-title"><span id="filename"></span><button id="toggle-source" hidden>原文</button><small id="file-size"></small></div><pre id="preview"></pre><button id="more" hidden>继续阅读</button>
    <small id="read-only-script" hidden>此脚本仅可预览，未获当前环境的执行授权。</small>
  </div></div>
  <div id="environment" hidden>
    <div class="cf-env-title"><h3>${native?'Windows 本机执行器':'隔离执行器'}</h3><button id="check-environment" class="neutral">检测环境</button></div>
    <div id="env-result" aria-live="polite"></div>
    <small>检测使用独立的内置脚本，只检查解释器、依赖及运行环境。技能包不会参与检测。</small>
    <section id="cf-cli-tools" hidden></section>
    <h3>包内依赖清单</h3>
    <div id="manifests"></div>
    <small>导入时不会安装第三方依赖。缺少依赖时，请先核对来源并更新运行环境。</small>
    <h3>运行限制</h3>
    ${native?`<p>使用独立临时目录，最长 600 秒，产物合计最多 8 MB。仅运行本机已批准的入口。</p>`:`<p>支持 .js、.cjs、.mjs 和 .py。每次运行使用临时容器，最多 1 核 CPU、384 MB 内存、64 个进程、30 秒。输出文件合计最多 8 MB。</p>
    <small>容器不能访问宿主机的桌面客户端。如需操作 EDA，请在节点「工具」里添加 EasyEDA CLI 提供的操作。</small>`}
  </div>
  <div role="alert"></div>`;
  d.classList.add('cf-runtime');
  const $=q=>d.querySelector(q);
  const request=(op,params={})=>{
    if(draft?.payload&&op==='read')return skills('preview_read',{package:draft.payload,...params},space);
    return skills(op,{skill:{id},...params},space);
  };
  const error=msg=>{$('[role=alert]').textContent=msg};
  const control=fn=>async()=>{error('');try{await fn()}catch(e){error(e.message)}};
  const el=(parent,tag,text,cls='')=>{
    const child=document.createElement(tag);
    child.className=cls;child.textContent=text;parent.append(child);return child;
  };
  if (!draft && native && Array.isArray(info.cli_tools) && info.cli_tools.length) {
    const granted=info.cli_tools.filter(name=>typeof name==='string'&&/^cli_[a-z_]+$/.test(name));
    if (granted.length) {
      const section=$('#cf-cli-tools');
      section.hidden=false;
      el(section,'h3','EasyEDA CLI · '+granted.length+' 个已授权工具');
      el(section,'p','下列工具是本机授权范围。绑定技能不会添加插件，请在大模型节点的「工具」中单独选择 EasyEDA CLI 及所需工具。');
      el(section,'pre',granted.join('  '));
      if(granted.includes('cli_invoke')){
        el(section,'small',info.cli_review?'自定义脚本须经本机逐次审核。':'当前仅允许已预审的只读脚本。');
      }
    }
  }
  const size=n=>n<1024?n+' B':(n/1024).toFixed(1)+' KB';
  const link=$('nav a');
  link.href='/api/chipflow/skill_download?'+new URLSearchParams({space,id});
  let selected,readKey=0,files=[],timer;
  let raw='',sourceMode=false;
  function drawPreview(){
    const target=$('#preview'),toggle=$('#toggle-source');
    const ext=selected.name.split('.').pop().toLowerCase();
    const html=cfPreview.render(raw,ext);
    toggle.hidden=html===null;
    toggle.textContent=sourceMode?'预览':'原文';
    target.classList.toggle('formatted',!sourceMode&&/^(md|markdown)$/.test(ext));
    if(sourceMode||html===null)target.textContent=raw;
    else target.innerHTML=html;
  }
  $('#toggle-source').onclick=()=>{sourceMode=!sourceMode;drawPreview()};
  async function page(f,offset=0){
    const key=++readKey;
    if(!offset){
      selected=f;raw='';sourceMode=false;$('#toggle-source').hidden=true;$('#preview').classList.remove('formatted');
      for(const b of d.querySelectorAll('#paths button'))b.classList.toggle('active',b.dataset.file===f.name);
      $('#filename').textContent=f.name;
      $('#file-size').textContent=size(f.size);
      $('#preview').textContent='';$('#preview').scrollTop=0;
      $('#read-only-script').hidden=!!f.runnable||!previewScript(f);
    }
    $('#more').hidden=true;
    if(f.name==='SKILL.md'){
      raw=info.body||'';drawPreview();
      return;
    }
    let result;
    try{result=await request('read',{path:f.name,offset})}
    catch(e){if(key===readKey)$('#preview').textContent=e.message;return}
    if(key!==readKey)return;
    raw+=result.content;drawPreview();
    $('#more').hidden=result.next>=result.total;
    $('#more').onclick=control(()=>page(f,result.next));
  }
  const expanded=new Set(['scripts']);
  function list(){
    const q=$('#browse input[type=search]').value.trim().toLowerCase();
    const onlyScripts=$('#scripts-only').getAttribute('aria-pressed')==='true';
    const rows=files.filter(f=>f.name.toLowerCase().includes(q)&&(!onlyScripts||previewScript(f)));
    $('#count').textContent=rows.length===files.length?'共 '+files.length+' 个文件':rows.length+' / '+files.length+' 个文件';
    const root={dirs:new Map(),items:[]};
    for(const file of rows){
      const parts=file.name.split('/'),leaf=parts.pop();
      let node=root;
      for(const part of parts){
        if(!node.dirs.has(part))node.dirs.set(part,{dirs:new Map(),items:[]});
        node=node.dirs.get(part);
      }
      node.items.push({leaf,file});
    }
    function render(root,parent,prefix,depth){
      for(const [name,node] of root.dirs){
        const dir=el(parent,'details','','cf-folder');
        const full=prefix+name;
        const summary=el(dir,'summary','');
        summary.title=full;
        summary.innerHTML='<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M2.5 19V5a1 1 0 011-1H10l2 3h8a1 1 0 011 1v11a1 1 0 01-1 1H4a1.5 1.5 0 01-1.5-1zM3 10h18"/></svg>';
        el(summary,'span',name);
        dir.open=Boolean(q||onlyScripts||expanded.has(full));
        const content=el(dir,'div','');
        const fill=()=>{if(dir.open&&!content.childElementCount)render(node,content,full+'/',depth+1)};
        dir.ontoggle=()=>{
          if(!q&&!onlyScripts){if(dir.open)expanded.add(full);else expanded.delete(full)}
          fill();
        };
        fill();
      }
      for(const {leaf,file:f} of root.items){
        const row=el(parent,'button','',selected?.name===f.name?'active':'');
        row.dataset.file=f.name;
        row.title=f.name+' · '+size(f.size);
        const ext=leaf.split('.').pop().toLowerCase();
        const glyph=f.runnable?(ext==='py'?'PY':'JS'):ext==='md'?'M':previewScript(f)?ext.slice(0,2).toUpperCase():'≡';
        if(!f.runnable&&previewScript(f))row.title+=' · 仅预览';
        const icon=el(row,'small',glyph,'cf-filetype '+(f.runnable?'script':''));
        icon.setAttribute('aria-hidden','true');
        el(row,'span',leaf);
        row.onclick=control(()=>page(f));
      }
    }
    const paths=$('#paths');
    paths.replaceChildren();
    if(!rows.length)el(paths,'small','没有匹配的文件');
    else render(root,paths,'',0);
  }
  function manifests(){
    const box=$('#manifests');box.replaceChildren();
    const declared=files.filter(f=>/(^|\/)(package\.json|requirements[^/]*\.txt|pyproject\.toml|Pipfile|environment\.ya?ml)$/i.test(f.name));
    if(!declared.length)el(box,'p','未找到常见依赖清单，请查看 SKILL.md 中的运行要求。');
    for(const f of declared){
      const b=el(box,'button',f.name,'text-brand');
      b.onclick=control(async()=>{
        await view('browse');
        const a=f.name.split('/');
        for(let i=1;i<a.length;i++)expanded.add(a.slice(0,i).join('/'));
        $('#browse input[type=search]').value='';
        $('#scripts-only').setAttribute('aria-pressed','false');
        list();await page(f);
        $('#paths .active')?.scrollIntoView({block:'nearest'});
      });
    }
  }
  let checked=false;
  async function check(){
    const box=$('#env-result'),button=$('#check-environment');
    if(button.disabled)return;
    button.disabled=true;
    box.textContent='正在检测运行环境…';
    try{
      const info=await request('environment');
      checked=true;
      box.replaceChildren();
      const states=native?[['本机已连接',true],['已配置 EDA CLI',info.eda]]:[['执行器已连接',true],['非 root 用户',info.non_root],['根目录只读',info.read_only],['仅回环网络',info.loopback_only]];
      const tags=el(box,'div','','cf-facts');
      for(const [label,ok] of states)el(tags,'span',ok?label:label+' · 待检查',ok?'enabled':'coz-fg-hglt-red');
      for(const [name,modules] of [['Node.js '+info.node,info.npm],['Python '+info.python,info.distributions]]){
        const row=el(box,'div','','cf-engine');
        el(row,'b',name);
        const names=Object.entries(modules||{}).map(([k,v])=>k+' '+v);
        el(row,'div',(name.startsWith('Python')?'标准库'+(names.length?'、':''):'')+names.join('、'),'coz-fg-secondary');
      }
    }catch(e){box.textContent=e.message}
    finally{button.disabled=false;button.textContent='重新检测'}
  }
  $('#check-environment').onclick=check;
  async function view(name){
    for(const b of d.querySelectorAll('nav button')){
      const active=b.dataset.view===name;
      b.setAttribute('aria-pressed',String(active));
      $('#'+b.dataset.view).hidden=!active;
    }
    if(name==='environment'){manifests();if(!checked)await check()}
  }
  $('#browse input[type=search]').oninput=()=>{clearTimeout(timer);timer=setTimeout(list,120)};
  $('#scripts-only').onclick=control(async()=>{
    const button=$('#scripts-only');
    const on=button.getAttribute('aria-pressed')!=='true';
    button.setAttribute('aria-pressed',String(on));
    list();
    const first=$('#paths button')?.dataset.file;
    if(on&&first&&!$('#paths .active'))await page(files.find(f=>f.name===first));
  });
  await control(async()=>{
    if(!info.bundle_id)link.textContent='下载 SKILL.md';
    if(draft){
      $('nav').hidden=true;
      link.removeAttribute('href');
    }
    for(const b of d.querySelectorAll('nav button'))b.onclick=control(()=>view(b.dataset.view));
    const tree=info.tree||(draft?null:await request('tree'));
    const first={name:'SKILL.md',size:new Blob([info.body]).size};
    files=[first,...(tree?.files||[]).filter(f=>f.name!=='SKILL.md')];
    if(native)files=files.map(f=>({...f,runnable:!!info.native_entries?.includes(f.name)}));
    const count=d.closest('#stage')?.querySelector('[data-script-count]');
    if(count)count.textContent=scriptLabel(files,info.script_count);
    list();
    await page(first);
    await view(draft?'browse':initial);
  })();
}
