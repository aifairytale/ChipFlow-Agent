const defaultIcon='/cf-agent.svg';
const codexIcon='__CODEX_APP_ICON__';
// Official DeepSeek Harness desktop icon, see DSH.md for the pinned upstream file.
const dshIcon='__DSH_APP_ICON__';
function iconFor(a) {
  if(a?.icon)return a.icon;
  if(a?.runtime==='dsh')return dshIcon;
  return a?.name==='Codex'&&a.endpoint?.endsWith(':19094')?codexIcon:defaultIcon;
}
function agentSpace(){
  return new URLSearchParams(location.search).get('space_id')||location.pathname.match(/\/space\/(\d+)/)?.[1];
}
const lookups=new Map();
function NodeLogo({React,jsx,node,formData,css}) {
  const [src,setSrc]=React.useState(defaultIcon);
  React.useEffect(()=>{
    let alive=true,seq=0;
    const space=agentSpace();
    function refresh(){
      const revision=++seq;
      const id=node.getData(formData)?.formModel?.getFormItemValueByPath('/')?.inputs?.externalAgentId;
      if(!id||!space){setSrc(defaultIcon);return}
      if(!lookups.has(space)){
        const promise=resources(space,{}).finally(()=>lookups.delete(space));
        lookups.set(space,promise);
      }
      lookups.get(space).then(rows=>{
        if(alive&&revision===seq)setSrc(rows.find(a=>a.res_id===id)?.icon||defaultIcon);
      }).catch(()=>{if(alive)setSrc(defaultIcon)});
    }
    refresh();
    window.addEventListener('cf-agent-update',refresh);
    window.addEventListener('focus',refresh);
    return ()=>{alive=false;window.removeEventListener('cf-agent-update',refresh);window.removeEventListener('focus',refresh)};
  },[node,formData]);
  return jsx('img',{src,alt:'外部 Agent',className:css,width:24,height:24,style:{borderRadius:6,objectFit:'cover'}});
}

function imagePicker(dialog,notice,save,fallback) {
  const input=dialog.querySelector('#cf-file');
  const preview=dialog.querySelector('#cf-preview');
  const reset=dialog.querySelector('#cf-reset');
  const commit=dialog.querySelector('#cf-save-icon');
  const pick=dialog.querySelector('#cf-upload');
  let icon='',current=null;
  function show(value){
    icon=value;
    preview.src=value||fallback||iconFor(current&&{...current,icon:''});
    reset.hidden=!value;
    commit.hidden=!save||!current||value===(current.icon||'');
  }
  pick.onclick=()=>input.click();
  input.onchange=async()=>{
    const file=input.files?.[0];
    input.value='';
    if(!file)return;
    if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>5*1024*1024){
      notice('请选择不超过 5 MB 的 PNG、JPG 或 WebP 图片',true);return;
    }
    try{
      const bitmap=await createImageBitmap(file);
      const canvas=document.createElement('canvas');
      canvas.width=canvas.height=128;
      const d=Math.min(bitmap.width,bitmap.height);
      canvas.getContext('2d').drawImage(bitmap,(bitmap.width-d)/2,(bitmap.height-d)/2,d,d,0,0,128,128);
      bitmap.close();
      show(canvas.toDataURL('image/png'));notice('');
    }catch{notice('无法读取图片，请重新选择',true)}
  };
  reset.onclick=()=>show('');
  commit.onclick=()=>save(icon);
  return {get:()=>icon,load:a=>{current=a;show(a?.icon||'')}};
}
