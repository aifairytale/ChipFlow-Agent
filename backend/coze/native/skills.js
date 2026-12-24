const skillIcon='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><rect width="48" height="48" rx="12" fill="#8061ed"/><path fill="white" d="M12 10h15v8h8v20H12zM29 10l6 6h-6z"/><path fill="#8061ed" d="M23 19l2 6 6 2-6 2-2 6-2-6-6-2 6-2z"/></svg>');
const projectId=()=>location.pathname.match(/project-ide\/(\d+)/)?.[1];
async function skills(op,params={},space=agentSpace()){
  const r=await fetch('/api/chipflow/external_agents',{method:'POST',headers:{'Content-Type':'application/json','X-ChipFlow':'A2A'},body:JSON.stringify({space,op:'skill_'+op,...params})});
  const v=await r.json().catch(()=>({}));
  if(!r.ok||v.data==null)throw Error(v.error||'无法访问技能，请检查登录状态和文件大小');
  if(['save','delete','attach','detach'].includes(op))window.dispatchEvent(new Event('cf-skills'));
  return v.data;
}
/* skill editor */
/* skill runtime */
function skillConfig(jsx,Menu,space,reload,TableAction){
  const edit=row=>editSkill(row.res_id,reload);
  return {target:[906],typeFilter:{label:'Skills',value:906},
    renderCreateMenu:()=>jsx(Menu.Item,{icon:jsx('svg',{width:'1em',height:'1em',viewBox:'0 0 24 24',fill:'none',stroke:'currentColor',strokeWidth:1.7,children:jsx('path',{d:'M5 2h10l4 4v16H5z M12 7v10 M7 12h10'})}),children:'Skills',onClick:()=>editSkill(null,reload)},'skills'),
    onItemClick:edit,renderActions:row=>jsx(TableAction,{deleteProps:{deleteDesc:'删除后，绑定此技能的节点将无法加载它。',handler:async()=>{await skills('delete',{skill:{id:row.res_id}},space);reload()}},actionList:[{actionKey:'skill-edit',actionText:'编辑技能',handler:()=>editSkill(row.res_id,reload,null,'settings')},{actionKey:'skill-runtime',actionText:'查看技能文件',handler:()=>editSkill(row.res_id,reload)}]})};
}
async function skillRows(space,f){
  if(![-1,906].includes(f.res_type_filter?.[0]??-1)||f.publish_status_filter>0)return [];
  return (await skills('list',{},space)).filter(s=>s.name.toLowerCase().includes((f.name||'').trim().toLowerCase())).map(s=>({space,res_type:906,res_id:s.id,key:s.id,name:s.name,desc:skillSummary(s),icon:s.icon||skillIcon,creator_name:'我',edit_time:s.edit_time}));
}
/* skill picker */
function SkillBlock({React,jsx,Block,Empty,Card,Button,Plus,readonly,field,tabKey}){
  const ids=field.value||[];
  const [rows,setRows]=React.useState(null);
  React.useEffect(()=>{
    let active=true;
    const load=()=>skills('list').then(r=>{if(active)setRows(r)}).catch(()=>{});
    load();window.addEventListener('cf-skills',load);
    return ()=>{active=false;window.removeEventListener('cf-skills',load)};
  },[]);
  return jsx(Block,{header:'技能',actionButton:readonly?null:jsx(Button,{color:'highlight',size:'small',disabled:ids.length>=12,icon:jsx(Plus,{className:'text-sm'}),onClick:e=>{e.stopPropagation();skillTabs.get(tabKey)?.()}}),
    children:!ids.length?jsx(Empty,{skill:true}):jsx('div',{className:'flex flex-col gap-2',children:ids.map(id=>{
      const s=rows?.find(v=>v.id===id);
      return jsx(Card,{title:s?.name||(rows?'技能不可用':'正在加载技能…'),iconUrl:s?.icon||skillIcon,description:skillSummary(s),readonly,onRemove:()=>field.onChange(ids.filter(i=>i!==id))},id);
    })})});
}
function mountShelf(){
  const project=projectId();
  if(!project)return;
  const host=document.querySelector('[id="coze-project:///side-bar/resource"] [class*="resource-list-wrapper-"]');
  if(!host)return;
  const old=host.querySelector('#cf-shelf');
  if(old?.dataset.project===project)return;
  old?.remove();
  const shelf=document.createElement('div');
  shelf.id='cf-shelf';shelf.dataset.project=project;
  const sample=host.querySelector('[class*="resource-group-header-"]');
  if(!sample?.querySelector('button'))return;
  shelf.className=sample.parentElement.className;
  const header=sample.cloneNode(true);
  header.querySelector('[class*="header-title-"]').textContent='Skills';
  const add=header.querySelector('button');
  add.removeAttribute('data-testid');add.setAttribute('aria-haspopup','menu');add.setAttribute('aria-expanded','false');
  add.setAttribute('aria-label','添加技能');
  add.onclick=e=>{e.stopPropagation();shelfMenu(add,project)};
  const list=document.createElement('div');
  const toggle=header.firstElementChild;
  toggle.tabIndex=0;toggle.setAttribute('role','button');
  const expand=show=>{
    list.hidden=!show;
    toggle.setAttribute('aria-expanded',String(show));
    toggle.querySelector('svg').style.transform=show?'rotate(90deg)':'rotate(0deg)';
  };
  expand(true);
  header.onclick=()=>expand(list.hidden);
  toggle.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();expand(list.hidden)}};
  shelf.append(header,list);
  host.append(shelf);
  shelf.refresh=async()=>{
    try{
      const rows=(await skills('list')).filter(s=>s.projects?.includes(project));
      list.replaceChildren();
      for(const s of rows){
        const b=document.createElement('button');
        b.className='flex items-center gap-2 w-full rounded-lg hover:coz-mg-secondary-hovered';b.style.cssText='border:0;padding:6px 12px;cursor:pointer;background-color:transparent;color:inherit';
        b.innerHTML='<img width="16" height="16"><span class="truncate"></span>';
        b.querySelector('img').src=s.icon||skillIcon;b.querySelector('span').textContent=s.name;
        b.onclick=()=>editSkill(s.id);list.append(b);
      }
      if(!rows.length){
        // Reuse the project plugin folder's placeholder, including its themed CSS.
        // When every other folder has resources there is no mounted sample to clone.
        const original=host.querySelector('[class^="empty-title-"]')?.parentElement;
        let empty=original?.querySelector('[class^="empty-card-"]')?original.cloneNode(true):null;
        if(!empty){
          empty=document.createElement('div');
          empty.className='empty-RIYl2e';
          empty.innerHTML='<div class="empty-card-gahwex"><div class="empty-icon-TXAZwQ"></div><div class="empty-skeleton-DONg5h"><span></span><span></span></div></div><div class="empty-title-NilH4m"></div>';
        }
        empty.querySelector('[class^="empty-title-"]').textContent='还未添加技能';
        list.append(empty);
      }
    }catch(e){list.textContent=e.message}
  };
  shelf.refresh();
}
for(const type of ['focus','cf-skills'])window.addEventListener(type,()=>document.getElementById('cf-shelf')?.refresh());
let frame;
new MutationObserver(()=>{
  if(!frame&&projectId())frame=requestAnimationFrame(()=>{frame=null;mountShelf()});
}).observe(document.documentElement,{subtree:true,childList:true});
window.addEventListener('keydown',e=>{
  if(e.key!=='Escape'||e.defaultPrevented||e.isComposing||document.querySelector('dialog[open]')||[...document.querySelectorAll('.semi-select-dropdown')].some(v=>v.getClientRects().length))return;
  const modal=[...document.querySelectorAll('.semi-modal')].filter(el=>el.getClientRects().length).pop();
  const layout=modal?.querySelector('[class*="composition-modal-layout-"]');
  if(!layout)return;
  const close=modal.querySelector('[data-testid=close-icon-button],.semi-modal-close,button[aria-label="close"],button[aria-label="关闭"]');
  if(close){e.preventDefault();e.stopPropagation();close.click()}
},true);
