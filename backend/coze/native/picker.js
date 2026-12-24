// Shared selection dialog for node creation and rebinding.
function chooseAgent(space,currentId) {
  if (!space || document.querySelector('#cf-select-agent')) return Promise.resolve(null);
  return new Promise(resolve=>{
    const modal=document.createElement('dialog');
    modal.id='cf-select-agent';
    modal.setAttribute('aria-labelledby','cf-picker-title');
    modal.innerHTML=`
      <style>
        #cf-select-agent{margin:auto;padding:24px;width:min(720px,92vw);max-height:86vh;box-sizing:border-box;border:0;border-radius:16px;background:var(--coz-bg-plus,#fff);color:var(--coz-fg-primary,#1d2335);box-shadow:0 12px 48px #10235925;font:14px/1.5 system-ui}
        #cf-select-agent::backdrop{background:rgba(15,23,48,.32)}
        #cf-select-agent header,#cf-select-agent .cf-tools,#cf-select-agent .cf-item{display:flex;align-items:center;gap:12px}
        #cf-select-agent h2{font-size:18px;font-weight:600;margin:0 auto 0 0}
        #cf-select-agent .cf-tools{margin:20px 0 12px}
        #cf-select-agent input{margin-left:auto;min-width:0;width:210px;padding:6px 10px;border:1px solid #dce0ec;border-radius:8px;background:transparent}
        #cf-select-agent a,#cf-select-agent .cf-action{color:var(--coz-fg-hglt,#4d53ec);text-decoration:none}
        #cf-select-agent section{min-height:200px;max-height:50vh;overflow:auto}
        #cf-select-agent .cf-item{padding:14px 10px;width:100%;text-align:left;border:0;border-top:1px solid #e9ebf3;background:transparent;cursor:pointer;color:inherit;font:inherit}
        #cf-select-agent .cf-item:hover,#cf-select-agent .cf-item:focus-visible{background:#eef0ff;border-radius:8px;outline-offset:-2px}
        #cf-select-agent .cf-item b,#cf-select-agent .cf-item small{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
        #cf-select-agent small{color:#737a91;margin-top:4px;font-size:12px}
        #cf-select-agent .cf-action{margin-left:auto;white-space:nowrap}
        #cf-select-agent output{display:block;color:#72788c;text-align:center;padding:52px 0}
      </style>
      <header><h2 id="cf-picker-title">选择外部 Agent</h2>${closeButton}</header>
      <div class="cf-tools"><b>资源库</b><a target="_blank" rel="noopener noreferrer">管理资源 ↗</a>
        <input type="search" placeholder="搜索外部 Agent" aria-label="搜索外部 Agent" autofocus>
        <button type="button" class="semi-button semi-button-borderless" data-refresh>刷新</button>
      </div>
      <section><output>正在读取资源库…</output></section>`;
    document.body.append(modal);
    modal.querySelector('a').href='/space/'+encodeURIComponent(space)+'/library';
    const list=modal.querySelector('section'), search=modal.querySelector('input');
    let rows=[],selected=null,version=0;
    function message(text) {
      const label=document.createElement('output');
      label.textContent=text; list.replaceChildren(label);
    }
    function render(){
      list.replaceChildren();
      const query=search.value.trim().toLowerCase();
      for (const row of rows.filter(r=>r.name.toLowerCase().includes(query))) {
        const button=document.createElement('button');
        button.type='button';button.className='cf-item';
        button.innerHTML='<img src="/cf-agent.svg" width="40" height="40" alt=""><span style="min-width:0"><b></b><small></small></span><span class="cf-action"></span>';
        button.querySelector('img').src=row.icon;
        button.querySelector('img').style.borderRadius='10px';
        button.querySelector('b').textContent=row.name;
        button.querySelector('small').textContent=row.desc;
        button.querySelector('.cf-action').textContent=row.res_id===currentId?'当前选择':currentId?'选择':'添加';
        button.onclick=()=>{selected=row;modal.close()};
        list.append(button);
      }
      if(!list.childElementCount)message(query?'未找到匹配的外部 Agent':'请先在资源库注册外部 Agent，再刷新列表。');
    }
    async function load(){
      const generation=++version;
      try{
        const items=await resources(space,{});
        if(generation!==version)return;
        rows=items;render();
      }catch(e){if(generation===version)message('资源加载失败，请检查登录状态并刷新。')}
    }
    search.oninput=render;
    modal.querySelector('[data-refresh]').onclick=load;
    modal.querySelector('#close').onclick=()=>modal.close();
    modal.onclose=()=>{modal.remove();resolve(selected)};
    modal.addEventListener('keydown',event=>event.stopPropagation());
    modal.showModal();load();
  });
}