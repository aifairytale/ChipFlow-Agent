function importCard(id,title,description,svg){
  return `<label class="semi-radio semi-radio-cardRadioGroup coz-radio flex-[0_0_49%]" id="${id}">
    <span class="semi-radio-inner semi-radio-inner-pureCardRadio">
      <input type="radio" name="kind" aria-label="${title}"><span class="semi-radio-inner-display"></span>
    </span>
    <div class="semi-radio-content semi-radio-isCardRadioGroup_content">
      <span class="semi-radio-addon"><div class="flex items-center mr-2"><svg width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" viewBox="0 0 24 24"><path d="${svg}"/></svg></div>${title}</span>
      <div class="semi-radio-extra"><span class="semi-typography coz-typography coz-text font-normal semi-typography-tertiary semi-typography-normal">${description}</span></div>
    </div>
  </label>`;
}

const skillIconPicker=`<div class="cf-icon-edit"><button id="cf-upload" title="上传图标" aria-label="上传图标"><img id="cf-preview" width="48" height="48" alt=""></button>
  <input hidden id="cf-file" type="file" accept="image/png,image/webp,image/jpeg">
  <button id="cf-reset" hidden>恢复图标</button><button id="cf-save-icon" hidden></button>
  <small>点击图标上传 PNG、JPG 或 WebP，最大 5 MB</small></div>`;

function editSkill(id,reload,project,view){
  const space=agentSpace();
  if(id)return navigateSkill({id,space,reload,view});
  const d=skillDialog('创建技能',`<style>
    .cf-skills.cf-editor{scrollbar-width:thin;max-height:min(90vh,825px)}
    .cf-skills .entry{display:grid;gap:6px;margin-bottom:14px;font-weight:500}
    .cf-editor footer{position:sticky;bottom:-24px;padding:12px 0 18px;margin:0 0 -18px;background:var(--coz-bg-plus,#fff)}
    .cf-editor .cf-choose{margin-bottom:4px}
    .cf-skills .entry input,.cf-skills .entry textarea{width:100%;background:var(--coz-mg-primary,#f5f5fa);border:1px solid transparent;font-weight:400;margin:0}
    .cf-skills .entry :focus{outline:1px solid var(--coz-stroke-hglt,#5149ef)}
    .cf-skills .cf-kind{display:flex;gap:8px;margin-bottom:12px;justify-content:space-between}
    .cf-skills .cf-kind label{display:flex;align-items:center;border-radius:8px;flex:1;min-width:0;margin:0;height:70px;padding:10px 12px;cursor:pointer;border:1px solid var(--coz-stroke-primary,#e2e3ed)}
    .cf-skills .cf-kind label.semi-radio-checked{border-color:var(--coz-stroke-hglt,#5149ef);background:var(--coz-mg-hglt,#5149ef0b)}
    .cf-skills .cf-kind .semi-radio-content{min-width:0;flex:1;margin:0}
    .cf-skills .cf-kind .semi-radio-addon{display:flex;align-items:center;font-weight:500;line-height:22px}
    .cf-skills .cf-kind .semi-radio-extra span{font-size:12px}
    .cf-skills .cf-kind .semi-radio-extra{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:12px;line-height:20px;margin:2px 0 0}
    .cf-skills #cf-upload{padding:0}
    .cf-skills #package-info{font-size:12px;line-height:20px;overflow-wrap:anywhere;margin-bottom:8px}
    .cf-skills .cf-check{font-size:13px;display:flex;align-items:center;gap:6px;margin:10px 0}
    .cf-skills .cf-check input{accent-color:#5149ef}
    .cf-skills button:disabled{opacity:.55;cursor:default}
    .cf-skills [hidden]{display:none!important}
    .cf-skills .cf-choose{width:100%;border:1px dashed var(--coz-stroke-primary,#c7c8db)!important;font-size:13px;line-height:24px}
    .cf-skills footer button#save{padding:7px 16px}
  </style>
  <label class="entry"><span>名称</span><input id="skill-name" maxlength="60" placeholder="留空使用文件中的名称"></label>
  <label class="entry">描述<textarea rows="2" id="skill-desc" placeholder="简要说明技能的用途，可在下一步完善"></textarea></label>
  <div style="margin-bottom:8px">导入类型</div>
  <div class="cf-kind radio-group-QrwSYq semi-radioGroup semi-radioGroup-wrapper semi-radioGroup-horizontal semi-radioGroup-horizontal-card">
    ${importCard('import','本地文件','SKILL.md / ZIP / .skill','M6 2h8l5 5v15H5V2z M14 2v6h5 M8 12h8 M8 16h6')}
    ${importCard('manual','自定义','编写或编辑技能说明','M12 4H4v16h16v-8 M10 14l1-4L19 2l3 3-8 8z')}
  </div>
  <div style="margin-bottom:7px">图标</div>
  <style>.cf-editor .cf-icon-edit{display:flex;align-items:center;gap:10px}.cf-editor #cf-upload{flex:none}.cf-editor .cf-icon-edit small{font-size:12px}</style>
  ${skillIconPicker}
  <footer><button id="cancel">取消</button><button class="brand" id="save">下一步</button></footer>`);
  d.classList.add('cf-editor');
  const $=s=>d.querySelector(s),error=m=>{$('[role=alert]').textContent=m};
  const icon=imagePicker(d,error,null,skillIcon);
  icon.load(null);
  function mode(local){
    for(const key of ['import','manual']){
      const label=$('#'+key),checked=(key==='import')===local;
      label.querySelector('input').checked=checked;
      label.classList.toggle('semi-radio-checked',checked);
      label.classList.toggle('semi-radio-cardRadioGroup_checked',checked);
      label.querySelector('.semi-radio-inner').classList.toggle('semi-radio-inner-checked',checked);
      label.querySelector('.semi-radio-inner-display').innerHTML=checked?'<span class="semi-icon semi-icon-default semi-icon-radio"><svg viewBox="0 0 24 24" width="1em" height="1em"><circle cx="12" cy="12" r="5" fill="currentColor"/></svg></span>':'';
    }
    $('#skill-name').placeholder=local?'留空使用文件中的名称':'请输入技能名称';
  }
  mode(true);
  $('#cancel').onclick=()=>d.close();
  $('#manual input').onchange=()=>mode(false);
  $('#import input').onchange=()=>mode(true);
  $('#save').onclick=()=>{
    const seed={name:$('#skill-name').value.trim(),description:$('#skill-desc').value.trim(),icon:icon.get()};
    const manual=$('#manual input').checked;
    if(manual&&!seed.name)return error('请填写技能名称');
    d.close();
    document.querySelector('dialog.cf-project-picker[open]')?.close();
    navigateSkill({space,project,reload,seed,manual});
  };
}

// Give each skill a reloadable, same-origin URL, preserving the underlying
// project editor and unsaved form while navigating back from the resource.
let currentSkillPage;
const skillRoute='cf_skill';
const skillPageStyle=/* skill page styles */+'';
function goSkillURL(id,replace=false,manual=false,project){
  const url=new URL(location.href);
  url.searchParams.set(skillRoute,id||'new');
  for(const [k,v] of [['cf_manual',manual&&!id?'1':''],['cf_project',!id&&project||'']]){
    if(v)url.searchParams.set(k,v);else url.searchParams.delete(k);
  }
  const state={...history.state};
  if(!replace)state.cfResource=true;
  if(!replace&&Number.isInteger(state.idx))state.idx++;
  history[replace?'replaceState':'pushState'](state,'',url);
}
function navigateSkill(options){
  goSkillURL(options.id,false,options.manual,options.project);
  showSkillPage(options);
}
function restoreSkillRoute(){
  const q=new URLSearchParams(location.search),id=q.get(skillRoute),space=agentSpace();
  if(!space||!id||!(/^[a-f0-9]{32}$/.test(id)||id==='new')){
    currentSkillPage?.destroy();return;
  }
  if(currentSkillPage?.target===location.href)return;
  showSkillPage({id:id==='new'?null:id,space,manual:q.get('cf_manual')==='1',project:q.get('cf_project')});
}
window.addEventListener('popstate',restoreSkillRoute);
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',restoreSkillRoute,{once:true});
else restoreSkillRoute();
function showSkillPage({id,space,seed={},manual=false,project,reload,view}){
  currentSkillPage?.destroy();
  const el=document.createElement('main');
  el.id='cf-skill-page';
  el.setAttribute('aria-label','技能详情');
  el.innerHTML=`<style>${skillPageStyle}</style>
    <header class="cf-page-head">
      <button id="back" aria-label="返回" title="返回"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button>
      <img width="32" height="32" alt=""><h1 style="min-width:0"></h1><span style="flex:1"></span>
      <button id="edit" class="neutral" hidden>编辑技能</button><button class="brand" id="replace" hidden>替换技能包</button>
    </header>
    <div class="cf-scroll"><div class="cf-body">
      <div class="cf-steps" hidden></div><div id="stage"></div><div role="alert" id="cf-alert" aria-live="polite"></div>
    </div></div>
    <footer class="cf-actions" hidden><button id="prev" class="neutral">上一步</button><button id="next" class="brand">下一步</button></footer>`;
  document.body.append(el);
  const root=document.getElementById('root'),lastFocus=document.activeElement;
  const wasInert=root?.inert;
  if(root)root.inert=true;
  const $=sel=>el.querySelector(sel),stage=$('#stage');
  let saved=null,draft={...seed},payload='',filename='',dirty=false,busy=false,step=0;
  let revision=0;
  const notice=msg=>{
    $('#cf-alert').textContent=msg;
    if(msg)$('#cf-alert').scrollIntoView({block:'nearest'});
  };
  const blockUnload=e=>{if(dirty){e.preventDefault();e.returnValue=''}};
  window.addEventListener('beforeunload',blockUnload);
  currentSkillPage={target:location.href,destroy(){
    revision++;
    el.remove();
    if(root)root.inert=wasInert;
    lastFocus?.focus?.({preventScroll:true});
    window.removeEventListener('beforeunload',blockUnload);
    currentSkillPage=null;
  }};
  function leave(){
    if(busy)return;
    if(dirty&&!confirm('离开后会丢失尚未保存的修改，确定离开？'))return;
    dirty=false;
    if(history.state?.cfResource&&history.length>1){history.back();return}
    const url=new URL(location.href);
    for(const key of [skillRoute,'cf_manual','cf_project'])url.searchParams.delete(key);
    history.replaceState(history.state,'',url);
    currentSkillPage.destroy();
  }
  function lock(value){
    busy=value;
    for(const sel of ['#prev','#next','#back','#select-package','#edit','#replace']){const b=$(sel);if(b)b.disabled=value}
  }
  $('#back').onclick=leave;
  $('#back').focus();
  function headline(title){
    $('.cf-page-head h1').textContent=title;
    $('.cf-page-head img').src=draft.icon||skillIcon;
  }
  function renderSteps(n){
    step=n;revision++;notice('');
    $('.cf-scroll').scrollTop=0;
    $('#edit').hidden=$('#replace').hidden=!!n;
    $('.cf-actions').hidden=$('.cf-steps').hidden=!n;
    $('#prev').textContent=n===1||(id&&n===2&&!payload)?'取消':'上一步';
    $('#next').textContent=n===3?(id?'保存修改':'完成创建'):'下一步';
    $('.cf-steps').replaceChildren();
    const labels=[manual?'编写说明':'上传本地文件','包内文件预览','设置'];
    labels.forEach((label,i)=>{
      if(i>0)$('.cf-steps').append(document.createElement('i'));
      const span=document.createElement('span'),num=document.createElement('b');
      if(n===i+1)span.setAttribute('aria-current','step');
      if(n>i+1)span.className='done';
      num.textContent=n>i+1?'✓':i+1;
      span.append(num,label);$('.cf-steps').append(span);
    });
    headline(n?(id?'编辑技能':'创建技能'):draft.name);
    stage.replaceChildren();
  }
  function resetDraft(){
    draft={...saved};payload='';filename='';dirty=false;manual=false;
  }
  async function detail(info){
    if(!el.isConnected)return;
    saved=info;resetDraft();renderSteps(0);
    stage.innerHTML=`<section class="cf-card cf-overview">
      <img alt="" width="54" height="54"><div style="min-width:0;flex:1">
      <h2></h2><p></p><div class="cf-facts"></div></div>
      </section>
      <section class="cf-card" id="cf-runtime"></section>`;
    $('.cf-overview img').src=info.icon||skillIcon;
    $('.cf-overview h2').textContent=info.name;
    const description=$('.cf-overview p');
    description.textContent=skillSummary(info)||'暂无描述';
    for(const label of [
      (info.file_count||1)+' 个文件',scriptLabel(info.tree?.files,info.script_count),
      info.native_run?'Windows 本机':info.allow_run?'允许隔离执行':'只读',
      info.expanded?Math.ceil(info.expanded/1024)+' KB':'Markdown',
      '仅自己可用','编辑于 '+new Date(info.edit_time*1000).toLocaleString('zh-CN',{hour12:false})]){
      const tag=document.createElement('span');
      tag.textContent=label;
      if(label.includes('个脚本'))tag.dataset.scriptCount='';
      if(label==='Windows 本机'||label==='允许隔离执行')tag.className='enabled';
      $('.cf-facts').append(tag);
    }
    const initial='browse';
    await mountRuntime($('#cf-runtime'),id,space,info,null,initial);
  }
  function upload(){
    renderSteps(1);
    if(manual){
      stage.innerHTML=`<section class="cf-card cf-config"><h2>编写技能说明</h2>
        <label>SKILL.md<textarea id="custom-body" rows="14" placeholder="用 Markdown 编写适用场景、操作步骤和注意事项"></textarea></label>
        <small>保存后可从大模型节点和外部 Agent 节点加载说明。</small></section>`;
      $('#custom-body').value=draft.body||'';
      $('#custom-body').oninput=()=>{dirty=true;draft.body=$('#custom-body').value};
      return;
    }
    stage.innerHTML=`<section class="cf-card cf-config"><h2>上传本地文件</h2>
      <input id="package" hidden type="file" accept=".md,.zip,.skill">
      <div class="drop">
        <svg width="46" height="46" viewBox="0 0 48 48" fill="none" stroke="var(--brand)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="42" height="42" rx="12" fill="var(--tint)" stroke="none"/><path d="M24 30V14m-6 6 6-6 6 6M13 27v5a2 2 0 0 0 2 2h18a2 2 0 0 0 2-2v-5"/></svg>
        <strong>将技能文件拖到这里</strong>
        <small id="stats">支持 SKILL.md、ZIP 和 .skill，文件大小不超过 8 MB</small>
        <button class="brand" id="select-package">选择本地文件</button>
      </div>
      <small>压缩包中应包含一份 SKILL.md。上传只检查文件结构，完成创建后才保存技能。请勿上传密钥或个人凭证。</small>
      </section>`;
    const drop=$('.drop');
    function showFile(){
      if(!payload&&!saved)return;
      $('.drop strong').textContent=filename||saved.name+'（当前版本）';
      $('#stats').textContent=(draft.file_count||1)+' 个文件 · '+scriptLabel(draft.tree?.files,draft.script_count)+(draft.expanded?' · '+Math.ceil(draft.expanded/1024)+' KB':'');
      $('#select-package').textContent='重新选择文件';
    }
    showFile();
    const receive=async file=>{
      if(!file||busy)return;
      if(!/\.(skill|md|zip)$/i.test(file.name)||file.size>8388608)return notice('请选择不超过 8 MB 的 SKILL.md、ZIP 或 .skill 文件');
      notice('');lock(true);
      $('#select-package').textContent='正在解析…';
      try{
        const data=await new Promise((resolve,reject)=>{
          const reader=new FileReader();
          reader.onload=()=>resolve(reader.result.split(',')[1]);
          reader.onerror=()=>reject(Error('读取文件失败'));
          reader.readAsDataURL(file);
        });
        const result=await skills('import',{package:data},space);
        if(!el.isConnected)return;
        draft={...result,name:seed.name||result.name||draft.name||'',description:seed.description||result.description||'',icon:draft.icon,summary:'',allow_run:false};
        dirty=true;payload=data;filename=file.name;
        showFile();
      }catch(e){notice(e.message);$('#select-package').textContent='重新选择文件'}
      finally{lock(false)}
    };
    $('#select-package').onclick=()=>$('#package').click();
    $('#package').onchange=e=>{receive(e.target.files[0]);e.target.value=''};
    drop.ondragover=e=>{e.preventDefault();drop.classList.add('over')};
    drop.ondragleave=()=>drop.classList.remove('over');
    drop.ondrop=e=>{e.preventDefault();drop.classList.remove('over');receive(e.dataTransfer.files[0])};
  }
  function settings(){
    renderSteps(3);
    stage.innerHTML=`<div class="cf-card cf-config">
      <h2>技能设置</h2>
      ${skillIconPicker}
      <label>名称 <input id="skill-name" maxlength="60" placeholder="技能名称" required></label>
      <div style="margin-top:16px">列表短描述 <button id="suggest" type="button" title="选择模型生成短描述" aria-label="选择模型生成短描述" class="text-brand">✦</button></div><label style="margin-top:4px"><input aria-label="列表短描述" id="skill-summary" maxlength="90" placeholder="留空自动精简完整描述"></label>
      <small id="summary-preview"></small>
      <label>完整描述<textarea rows="3" id="skill-desc" placeholder="适用场景和使用条件"></textarea></label>
      <label>技能说明 · SKILL.md<textarea rows="7" id="skill-body" required placeholder="用 Markdown 编写技能说明"></textarea></label>
      <label class="cf-enable"><input id="allow-run" type="checkbox">允许隔离运行包内脚本</label>
      <label class="cf-enable"><input id="native-run" type="checkbox">允许 Windows 本机运行</label>
      <small id="permission"></small><small id="version" style="overflow-wrap:anywhere"></small></div>`;
    const icon=imagePicker(stage,notice,null,skillIcon);
    icon.load(draft);
    for(const [selector,prop] of [['#skill-name','name'],['#skill-summary','summary'],['#skill-desc','description'],['#skill-body','body']]){
      const input=$(selector);
      input.value=draft[prop]||'';
      input.oninput=()=>{draft[prop]=input.value;dirty=true;updateSummary()};
    }
    function updateSummary(){$('#summary-preview').textContent='列表显示　'+(skillSummary(draft)||'暂无描述')}
    updateSummary();
    $('#suggest').onclick=async()=>{
      const d=skillDialog('描述生成器',`<style>
        dialog.cf-generator{width:min(960px,94vw)}
        .cf-generator main{display:grid;grid-template-columns:42% 1fr;gap:24px}
        .cf-generator article{min-width:0}
        .cf-generator article+article{border-left:1px solid var(--coz-stroke-primary,#dedee8);padding-left:24px}
        .cf-generator select{width:100%;background:var(--coz-mg-primary,#f2f3fa);color:inherit;border:none;border-radius:8px;padding:10px;margin:18px 0}
        .cf-generator button:disabled{opacity:.45;cursor:default}
        .cf-generator output{display:grid;place-items:center;min-height:210px;overflow-wrap:anywhere;white-space:pre-wrap}
        @media(max-width:700px){.cf-generator main{display:block}.cf-generator article+article{border:0;padding:16px 0}.cf-generator output{min-height:70px}}
      </style><main><article>
        <small>生成时将完整描述和 SKILL.md 发送给所选模型。</small>
        <select aria-label="生成模型"></select>
        <label>指令<textarea rows="7" maxlength="900"></textarea></label>
        <footer><button id="cancel">取消</button><button class="brand" id="run" disabled>✦ 生成</button></footer>
      </article><article><section><strong style="flex:1">生成的描述</strong><button id="copy" disabled>复制</button><button class="brand" id="apply" disabled>应用</button></section>
        <output class="coz-fg-secondary" aria-live="polite">✦　点击生成，预览短描述</output></article></main>`);
      d.classList.add('cf-generator');
      const get=q=>d.querySelector(q),select=get('select'),run=get('#run'),output=get('output'),error=get('[role=alert]');
      const apply=get('#apply'),copy=get('#copy'),instruction=get('textarea');
      instruction.value='根据完整描述和 SKILL.md，用一句中文概括「'+(draft.name||'此技能')+'」的核心用途。突出能完成的任务，控制在 30 字以内。';
      get('#cancel').onclick=()=>d.close();
      copy.onclick=async()=>{try{await navigator.clipboard.writeText(output.textContent);copy.textContent='已复制'}catch{error.textContent='请选中结果手动复制'}};
      apply.onclick=()=>{
        const input=$('#skill-summary');
        input.value=output.textContent;input.oninput();d.close();
      };
      run.onclick=async()=>{
        run.disabled=copy.disabled=apply.disabled=true;error.textContent='';copy.textContent='复制';
        output.textContent='正在生成…';
        try{
          output.textContent=await skills('summary',{query:select.value,path:instruction.value,skill:{description:draft.description,body:draft.body}},space);
          copy.disabled=apply.disabled=false;
        }catch(e){output.textContent='';error.textContent=e.message}
        finally{run.disabled=false}
      };
      try{
        const choices=await skills('models',{},space);
        if(!choices.length)throw Error('暂无可用模型');
        for(const m of choices)select.add(new Option(m.name,m.id));
        run.disabled=false;
      }catch(e){error.textContent=e.message}
    };
    const offline=$('#allow-run'),local=$('#native-run');
    local.checked=!!draft.native_run;
    offline.checked=!!draft.allow_run&&!local.checked;
    offline.closest('label').hidden=!draft.script_count;
    local.closest('label').hidden=!draft.native_entries?.length&&!local.checked;
    function permissions(){
      draft.native_run=local.checked;
      draft.allow_run=offline.checked;
      $('#permission').textContent=local.checked?
        (draft.native_entries?.length?'仅信任已核对的版本。脚本以本机账号运行，可访问本机文件。绑定后，本机 Codex 会直接加载技能，大模型可调用已批准的入口。':'本机授权不可用，请检查执行器及技能包版本。'):
        offline.checked?'在临时断网容器执行 Node.js 和 Python 脚本。':
        '技能仅供阅读。运行脚本前请检查来源和依赖。';
      $('#version').textContent=draft.sha256?'ZIP SHA-256　'+draft.sha256:'';
    }
    for(const box of [offline,local])box.onchange=()=>{
      dirty=true;
      if(box.checked)(box===local?offline:local).checked=false;
      permissions();
    };
    permissions();
    for(const control of ['#cf-reset','#cf-file'])$(control).addEventListener(control==='#cf-reset'?'click':'change',()=>{dirty=true});
    stage.takeIcon=()=>{draft.icon=icon.get()};
  }
  async function preview(){
    renderSteps(2);
    const key=revision;
    stage.innerHTML='<div class="cf-card draft" id="cf-preview-stage"></div>';
    lock(true);
    try{
      if(!draft.tree&&id&&!payload)draft.tree=await skills('tree',{skill:{id}},space);
      if(revision!==key)return;
      await mountRuntime($('#cf-preview-stage'),id,space,draft,{payload});
    }catch(e){notice(e.message)}
    finally{if(revision===key)lock(false)}
  }
  $('#edit').onclick=settings;
  $('#replace').onclick=upload;
  $('#prev').onclick=()=>{
    if(step===3){stage.takeIcon();return preview()}
    if(id&&(step===1||(step===2&&!payload))){
      if(!dirty||confirm('放弃本次修改并返回技能详情？'))detail(saved);
      return;
    }
    if(step===2)return upload();
    leave();
  };
  $('#next').onclick=async()=>{
    if(busy)return;
    if(step===1){
      if(!manual&&!payload&&!id)return notice('请先选择一个本地文件');
      if(manual&&!draft.body?.trim())return notice('请填写技能说明');
      return preview();
    }
    if(step===2)return settings();
    if(step===3){
      stage.takeIcon();
      draft.name=draft.name.trim();draft.summary=draft.summary?.trim()||'';
      if(!draft.name||!draft.body?.trim())return notice('请填写技能名称和说明');
      if(new Blob([draft.body]).size>65536)return notice('技能说明不可超过 64 KB');
    }
    try{
      lock(true);
      const {name,description,summary,icon,body,allow_run,native_run}=draft;
      const info=await skills('save',{project,package:payload,skill:{id,name,description,summary,icon,body,allow_run,native_run}},space);
      if(!el.isConnected)return;
      id=info.id;
      goSkillURL(id,true);currentSkillPage.target=location.href;
      seed={};view='browse';
      await detail(info);
      reload?.();
    }catch(e){notice(e.message)}finally{lock(false)}
  };
  if(!id){upload();return}
  headline('正在加载技能…');
  skills('get',{skill:{id}},space).then(async info=>{
    if(!el.isConnected)return;
    if(view==='settings'){saved=info;resetDraft();settings();return}
    await detail(info);
  }).catch(e=>notice(e.message));
}
