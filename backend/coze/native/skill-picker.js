// The native tools modal owns the tab bar and Coze form. The project picker uses
// the same list with project membership as its selection, independent of node IDs.
const skillTabs=new Map();
function skillSummary(s){
  const source=(s?.summary?.trim()||s?.description)?.trim().replace(/\s+/g,' ')||'';
  const captions={
    'easyeda-api':['EasyEDA Pro API skill','查询 EDA API 与扩展开发文档'],
    'easyeda-format':['Generate EasyEDA format','生成并校验原理图和 PCB 格式数据'],
    'easyeda-cli':['Drive EasyEDA Pro','通过命令行操作嘉立创 EDA 专业版'],
    'easyeda-eprj3':['Create, edit, and verify EasyEDA Pro','创建、编辑与检查 EPRJ3 工程'],
  };
  const caption=captions[s?.name];
  if(!s?.summary?.trim()&&caption&&source.startsWith(caption[0]))return caption[1];
  const line=source.split(/[。！？]|[.!?]\s/)[0]||source;
  let value='',width=0;
  for(const c of line){
    width+=c.charCodeAt(0)>255?2:1;
    if(width>44)return value.trimEnd()+'…';
    value+=c;
  }
  return value;
}

const skillStyle=document.createElement('style');
skillStyle.textContent=`
  .cf-pane{display:flex;height:100%;min-height:0;width:100%;font-size:14px}
  .cf-pane *{box-sizing:border-box}
  .cf-pane aside{padding:24px 12px;background:var(--coz-bg-primary,#f7f7fa);width:218px;flex:none}
  .cf-pane input{border:1px solid var(--coz-stroke-primary,#e8e9f0);border-radius:8px;padding:7px 12px;color:inherit;width:100%}
  .cf-pane input:focus{outline:1px solid var(--coz-stroke-hglt,#5149ef)}
  .cf-pane button,.cf-shelf-menu button{cursor:pointer;font:inherit;border:0;border-radius:8px;display:flex;align-items:center;gap:8px;padding:9px 12px;white-space:nowrap;background:transparent;color:inherit}
  .cf-pane button:hover,.cf-pane aside button[aria-pressed=true],.cf-shelf-menu button:hover,.cf-shelf-menu button:focus-visible{background:var(--coz-mg-primary,#ececf3)}
  .cf-pane aside button,.cf-shelf-menu button{width:100%;margin:3px 0}
  .cf-pane button.cf-primary{color:white;background:var(--coz-mg-hglt-plus,#5149ef);justify-content:center;margin:22px 0 16px;font-weight:600}
  .cf-pane button.cf-primary:hover{filter:brightness(1.07)}
  .cf-pane main{overflow:auto;min-width:0;flex:1;padding:10px 24px}
  .cf-pane article{display:flex;gap:15px;align-items:center;padding:22px 12px;border-bottom:1px solid var(--coz-stroke-primary,#e6e7ef)}
  .cf-pane article b,.cf-pane article small{display:block;text-overflow:ellipsis;overflow:hidden;white-space:nowrap;text-align:left}
  .cf-pane article b{font-size:16px}
  .cf-pane article small{font-size:12px;line-height:22px}
  .cf-pane article img{border-radius:10px;object-fit:cover}
  .cf-pane article button{justify-content:center;background:var(--coz-mg-primary,#eeeef4);font-weight:500;min-width:72px}
  .cf-pane article button:hover{background:var(--coz-mg-hglt,#e7e6ff);color:var(--coz-fg-hglt,#5149ef)}
  .cf-pane button:disabled{opacity:.52;cursor:default}
  .cf-pane .cf-meta{display:flex;gap:10px;margin-top:7px;font-size:12px;flex-wrap:wrap}
  .cf-pane .cf-meta span{background:var(--coz-mg-primary,#eeeef5);padding:1px 5px;border-radius:4px}
  .cf-pane .cf-message{padding:35px 12px;font-size:14px;text-align:center}
  .cf-shelf-menu{position:fixed;z-index:1050;box-shadow:0 4px 18px #15162d24;padding:4px;border-radius:9px;border:1px solid var(--coz-stroke-primary,#e7e8f2);font-size:14px}
  .cf-shelf-menu button{padding:8px 12px;margin:0}
  .cf-skills.cf-project-picker{width:min(1136px,92vw);height:min(768px,85vh);padding:0;overflow:hidden}
  .cf-skills.cf-project-picker>header{margin:0;padding:21px 24px;border-bottom:1px solid var(--coz-stroke-primary,#e7e8f2)}
  .cf-project-picker .cf-pane{height:calc(100% - 74px)}
  @media(max-width:720px){.cf-pane aside{width:148px;padding:12px 6px}.cf-pane article{padding:14px 0;gap:8px}.cf-pane main{padding:6px 10px}.cf-pane article img{width:32px;height:32px}.cf-pane article button{min-width:48px}.cf-pane .cf-meta{font-size:11px}}
`;
document.head.append(skillStyle);

function mountSkillList(root,form,css={}){
  const space=agentSpace(),project=projectId();
  root.className='cf-pane coz-bg-plus coz-fg-primary '+(css.main||'');
  root.innerHTML=`<aside>
    <input class="coz-bg-plus" placeholder="搜索技能" aria-label="搜索技能">
    <button class="cf-primary">创建技能</button>
    <button data-group="all" aria-pressed="true">资源库技能</button>
    <button data-group="project" aria-pressed="false">应用技能</button>
  </aside><main role="list"><div class="cf-message">正在加载…</div></main>`;
  const input=root.querySelector('input'),list=root.querySelector('main');
  let data=[],current='all',revision=0;
  const groups=root.querySelectorAll('[data-group]');
  if(!project)groups[1].style.display='none';
  for(const b of groups){
    const people=b.dataset.group==='project';
    b.insertAdjacentHTML('afterbegin','<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><circle cx="10" cy="7" r="4"/><path d="M2 21v-2a8 7 0 0116 0v2z"/>'+(people?'<path d="M16 4a4 4 0 010 8 6 6 0 000-8m2 10a6 6 0 014 7h-2a11 11 0 00-2-7"/>':'')+'</svg>');
    b.onclick=()=>{current=b.dataset.group;for(const group of groups)group.setAttribute('aria-pressed',String(group===b));render()};
  }
  root.querySelector('.cf-primary').onclick=()=>editSkill(null,null,form?null:project);
  function message(text){
    const msg=document.createElement('div');msg.className='cf-message coz-fg-secondary';msg.textContent=text;list.replaceChildren(msg);
  }
  function render(){
    const ids=form?.getValueIn('skillIds')||[];
    list.replaceChildren();
    for(const s of data){
      const attached=!!project&&s.projects?.includes(project);
      if(current==='project'&&!attached)continue;
      const query=input.value.trim().toLowerCase();
      if(query&&![s.name,s.description,skillSummary(s)].some(v=>v.toLowerCase().includes(query)))continue;
      const row=document.createElement('article');
      row.setAttribute('role','listitem');
      row.innerHTML='<img width="40" height="40" alt=""><div style="flex:1;min-width:0"><b></b><small class="coz-fg-secondary"></small><div class="cf-meta coz-fg-secondary"></div></div><button></button>';
      row.querySelector('img').src=s.icon||skillIcon;
      row.querySelector('b').textContent=s.name;
      const desc=row.querySelector('small');
      desc.textContent=skillSummary(s);desc.title=s.description;
      const meta=row.querySelector('.cf-meta');
      for(const tag of [s.file_count?s.file_count+' 个文件':'Markdown',s.native_run?'Windows 本机':s.allow_run?'隔离执行':'只读',attached?'当前应用':'']){
        if(!tag)continue;
        const span=document.createElement('span');span.textContent=tag;meta.append(span);
      }
      const button=row.querySelector('button'),selected=form?ids.includes(s.id):attached;
      button.textContent=selected?'移除':'添加';
      button.disabled=!!form&&!selected&&ids.length>=12;
      if(button.disabled)button.title='每个节点最多绑定 12 个技能';
      button.onclick=async()=>{
        button.disabled=true;
        try{
          if(form){
            const prev=form.getValueIn('skillIds')||[];
            if(!selected&&prev.length>=12)return;
            form.setValueIn('skillIds',selected?prev.filter(id=>id!==s.id):[...new Set([...prev,s.id])]);
            render();
          }else await skills(attached?'detach':'attach',{project,skill:{id:s.id}},space);
        }catch(e){button.disabled=false;message(e.message)}
      };
      list.append(row);
    }
    if(!list.children.length)message(current==='project'?'当前应用尚无匹配的技能，可从资源库添加':'暂无匹配的技能');
  }
  async function load(){
    const rid=++revision;
    try{const rows=await skills('list',{},space);if(revision===rid){data=rows;render()}}
    catch(e){if(revision===rid)message(e.message)}
  }
  input.oninput=render;load();
  window.addEventListener('cf-skills',load);
  return ()=>{revision++;window.removeEventListener('cf-skills',load)};
}
function SkillPane({React,jsx,form,css}){
  const ref=React.useRef(null);
  React.useEffect(()=>mountSkillList(ref.current,form,css),[form,css]);
  return jsx('div',{ref,style:{height:'100%'}});
}
function projectPicker(){
  const dialog=skillDialog('添加技能','<div class="cf-pane"></div>');
  dialog.classList.add('cf-project-picker');
  const dispose=mountSkillList(dialog.querySelector('.cf-pane'));
  dialog.addEventListener('close',dispose,{once:true});
}
function shelfMenu(anchor,project){
  const old=document.querySelector('.cf-shelf-menu');
  if(old){old.dismiss();return}
  const menu=document.createElement('div');
  menu.setAttribute('role','menu');menu.className='cf-shelf-menu coz-bg-plus coz-fg-primary';
  menu.innerHTML='<button role="menuitem">新建技能</button><button role="menuitem">从资源库添加</button>';
  document.body.append(menu);
  const box=anchor.getBoundingClientRect();
  menu.style.left=Math.max(8,Math.min(innerWidth-menu.offsetWidth-8,box.right-menu.offsetWidth))+'px';
  menu.style.top=(box.bottom+menu.offsetHeight+8>innerHeight?box.top-menu.offsetHeight-4:box.bottom+4)+'px';
  anchor.setAttribute('aria-expanded','true');
  const outside=e=>{if(!menu.contains(e.target)&&!anchor.contains(e.target))menu.dismiss()};
  const keys=e=>{
    if(e.key==='Escape'){e.preventDefault();e.stopPropagation();menu.dismiss();anchor.focus()}
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();(document.activeElement===menu.firstChild?menu.lastChild:menu.firstChild).focus()}
  };
  const hide=()=>menu.dismiss();
  menu.dismiss=()=>{
    menu.remove();anchor.setAttribute('aria-expanded','false');
    document.removeEventListener('pointerdown',outside,true);document.removeEventListener('keydown',keys,true);window.removeEventListener('resize',hide);
  };
  document.addEventListener('pointerdown',outside,true);document.addEventListener('keydown',keys,true);window.addEventListener('resize',hide);
  menu.firstChild.onclick=()=>{menu.dismiss();editSkill(null,null,project)};
  menu.lastChild.onclick=()=>{menu.dismiss();projectPicker()};
  menu.firstChild.focus();
}
