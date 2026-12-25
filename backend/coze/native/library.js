(() => {
  /* shared dialog */
  /* agent-icons */
  const path = () => location.pathname.match(/\/space\/(\d+)\/library\/?$/)?.[1];
  function open(space, selected, reload) {
    if (space !== path() || document.getElementById("cf-a2a")) return;
    const dialog = document.createElement('dialog');
    dialog.id = 'cf-a2a';
    dialog.innerHTML = `
      <style>
        #cf-a2a{margin:auto;padding:26px;width:min(650px,90vw);max-height:85vh;border:0;border-radius:18px;color:#202334;background:white;box-shadow:0 18px 72px #15245424;font:14px/1.6 system-ui}
        #cf-a2a::backdrop{background:#19223955}
        #cf-a2a header,#cf-a2a footer{display:flex;align-items:center;gap:10px}
        #cf-a2a h2{font-size:20px;font-weight:600;margin:0 auto 0 0}
        #cf-a2a small{display:block;color:#656d80;margin:6px 0 14px;overflow-wrap:anywhere}
        #cf-a2a footer button{cursor:pointer;border:0;border-radius:8px;padding:7px 13px;background:#f1f3fb;color:#424ccc;font-size:14px}
        #cf-a2a button.primary{background:#4c50df;color:white}
        #cf-a2a button:disabled{opacity:.55}
        #cf-a2a input{border:1px solid #dce0ec;border-radius:8px;margin:4px 0 12px;padding:9px;width:100%;box-sizing:border-box}
        #cf-a2a article{border-top:1px solid #eceef5;padding:13px 0;overflow-wrap:anywhere}
        #cf-a2a output{display:block;margin:10px 0;color:#4254cc;white-space:pre-wrap}
        #cf-a2a output.bad{color:#ba3544}
        #cf-a2a #cf-reset,#cf-a2a #cf-save-icon{border:0;background:transparent;color:#4c50df;cursor:pointer;margin:10px 5px 0}
        #cf-a2a form{background:#f8f9fc;border-radius:12px;padding:16px}
      </style>
      <header><h2>外部 Agent</h2>${closeButton}</header>
      <small>当前空间 · 仅自己可用 · A2A 1.0 HTTP+JSON</small>
      <div style="text-align:center;margin:8px 0 20px">
        <input id="cf-file" type="file" hidden accept="image/png,image/jpeg,image/webp">
        <button type="button" id="cf-upload" aria-label="上传图标" title="上传图标（PNG、JPG、WebP，最大 5 MB）"
          style="position:relative;width:64px;height:64px;padding:0;border:0;background:transparent;cursor:pointer">
          <img id="cf-preview" alt="Agent 图标" src="/cf-agent.svg" width="64" height="64" style="border-radius:16px;object-fit:cover">
          <span style="position:absolute;right:-4px;bottom:-4px;background:white;border:1px solid #e2e5ec;border-radius:50%;padding:4px;display:flex">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 7h4l2-3h4l2 3h4a2 2 0 0 1 2 2v10H2V9a2 2 0 0 1 2-2Z"/><circle cx="12" cy="13" r="4"/></svg>
          </span>
        </button>
        <div><button hidden id="cf-reset" type="button">恢复默认</button><button hidden id="cf-save-icon" type="button">保存图标</button></div>
      </div>
      <form hidden>
        <label>名称<input name="alias" maxlength="40" placeholder="留空使用 Agent Card 名称"></label>
        <label>服务根地址<input name="endpoint" required type="url" placeholder="https://agent.example.com"></label>
        <label>Bearer Token（可选）<input name="token" type="password" autocomplete="new-password" placeholder="留空使用无认证连接"></label>
        <small>验证只读取 Agent Card，不会发送业务任务。请确认服务可信后再填写凭据。</small>
        <footer><button type="button" id="verify">验证连接</button><button class="primary">验证并保存</button><button type="button" id="cancel">取消</button></footer>
      </form>
      <output role="status"></output><section></section>`;
    document.body.append(dialog);
    const $ = selector => dialog.querySelector(selector);
    const form = $('form'), list = $('section'), status = $('output');
    const notice = (value, bad=false) => {status.textContent=value;status.classList.toggle('bad',bad)};
    async function request(op,agent={}) {
      if (space!==path()) throw Error('空间已切换');
      const res=await fetch('/api/chipflow/external_agents',{method:'POST',headers:{'Content-Type':'application/json','X-ChipFlow':'A2A'},body:JSON.stringify({space,op,agent})});
      const result=await res.json().catch(()=>({}));
      if(!res.ok||!('data' in result)) throw Error(result.error||'请求失败，请检查空间权限和登录状态（'+res.status+'）');
      return result.data;
    }
    async function run(fn){
      dialog.querySelectorAll('button:not(#close)').forEach(b=>b.disabled=true);
      notice('处理中…');
      try {await fn()} catch(e){notice(e.message,true)}
      finally{dialog.querySelectorAll('button').forEach(b=>b.disabled=false)}
    }
    const avatar=imagePicker(dialog,notice,selected?icon=>run(async()=>{
      const updated=await request('icon',{id:selected,icon});
      avatar.load(updated);reload();notice('图标已保存');
      window.dispatchEvent(new Event('cf-agent-update'));
    }):null);
    async function refresh(){
      const assets=await request('list');
      list.replaceChildren();
      if(!assets.length)list.textContent='还没有外部 Agent。注册后可在工作流中调用。';
      for(const a of assets.filter(a=>a.id===selected)){
        avatar.load(a);
        const row=document.createElement('article');
        row.innerHTML='<b></b><small></small><footer><button>复制资源 ID</button><button>测试连接</button></footer>';
        row.querySelector('b').textContent=a.name;
        row.querySelector('small').textContent=a.endpoint+' · '+(a.auth?'Bearer':'无认证')+' · '+a.description;
        const [copy,test]=row.querySelectorAll('button');
        copy.onclick=()=>run(async()=>{
          await navigator.clipboard.writeText(a.id);
          notice('已复制资源 ID。请在工作流添加「外部 Agent」节点，直接选择此资源。');
        });
        test.onclick=()=>run(async()=>{await verify(space,a.id);notice('验证通过 · '+a.name)});
        list.append(row);
      }
    }
    const hide=()=>{form.reset();form.hidden=true;notice('')};
    $('#close').onclick=()=>dialog.close();
    dialog.onclose=()=>dialog.remove();
    $('h2').textContent=selected?'外部 Agent':'注册外部 Agent';
    $('#cancel').onclick=()=>dialog.close();
    const submit=op=>{if(form.reportValidity())run(async()=>{
      const a=await request(op,{icon:avatar.get(),name:form.elements.alias.value,endpoint:form.elements.endpoint.value,token:form.elements.token.value});
      if(op==='create'){hide();dialog.close();reload();return}
      notice((op==='create'?'已保存 · ':'验证通过 · ')+a.name);
    })};
    $('#verify').onclick=()=>submit('verify');
    form.onsubmit=e=>{e.preventDefault();submit('create')};
    dialog.dataset.space=space;
    dialog.showModal();
    if(selected)run(async()=>{await refresh();notice('')});
    else { form.hidden=false;form.elements.alias.focus() }
  }

  function config(jsx, Menu, space, reload, TableAction) {
    const detail = row => open(space,row.res_id,reload);
    return {
      target:[905],
      typeFilter:{label:'外部 Agent',value:905},
      renderCreateMenu:()=>jsx(Menu.Item,{
        'data-testid':'workspace.library.header.create.external-agent',
        icon:jsx('svg',{width:'1em',height:'1em',viewBox:'0 0 24 24',fill:'none',stroke:'currentColor',strokeWidth:1.7,strokeLinecap:'round',strokeLinejoin:'round',
          children:jsx('path',{d:'M12 3v4m-2-4h4M6 7h12a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3v-7a3 3 0 0 1 3-3Zm2.5 5v3m7-3v3M1 13h2m18 0h2'})}),
        onClick:()=>open(space,null,reload),
        children:'外部 Agent',
      },'external-agent'),
      onItemClick:detail,
      renderActions:row=>jsx(TableAction,{deleteProps:{
        deleteDesc:'删除「'+row.name+'」后，已绑定的工作流将无法继续调用它，关联的持久会话也会删除。',
        handler:async()=>{
          if(space!==path())return;
          try{
            const r=await fetch('/api/chipflow/external_agents',{method:'POST',
              headers:{'Content-Type':'application/json','X-ChipFlow':'A2A'},
              body:JSON.stringify({space,op:'delete',agent:{id:row.res_id}})});
            const result=await r.json();
            if(!r.ok||!('data' in result))throw Error(result.error||'请检查登录状态');
            reload();
          }catch(e){alert('删除失败 · '+e.message)}
        },
      },actionList:[
        {actionKey:'agent-details',actionText:'管理外部 Agent',handler:()=>detail(row)},
        {actionKey:'agent-test',actionText:'测试连接',handler:()=>verify(space,row.res_id).catch(()=>{})},
        {actionKey:'agent-history',actionText:'持久会话',handler:()=>sessionManager(row.res_id)},
      ]}),
    };
  }

  // List checks and manual tests share a request. Do not infer connection from publication.
  const pending=new Map();
  function verify(space,id){
    const key=space+'/'+id;
    if(pending.has(key))return pending.get(key);
    const notify=state=>window.dispatchEvent(new CustomEvent('cf-agent-check',{detail:{key,state}}));
    notify(null);
    const task=fetch('/api/chipflow/external_agents',{method:'POST',
      headers:{'Content-Type':'application/json','X-ChipFlow':'A2A'},
      body:JSON.stringify({space,op:'test',agent:{id}}),signal:AbortSignal.timeout(35000)})
      .then(async response=>{
        const result=await response.json();
        if(!response.ok||!result.data?.endpoint)throw Error(result.error||'验证失败，请检查登录状态');
        notify({ok:true,label:'连接成功'});
      }).catch(error=>{
        notify({ok:false,label:'验证失败 · '+error.message});
        throw error;
      }).finally(()=>pending.delete(key));
    pending.set(key,task);
    return task;
  }

  function Status({React,jsx,Check,row}){
    const skill=row.res_type===906;
    const [state,setState]=React.useState(skill?{ok:true,label:'技能已保存，可加载说明'}:null);
    const space=row.space, id=row.res_id;
    React.useEffect(()=>{
      if(skill)return;
      const listener=e=>{if(e.detail.key===space+'/'+id)setState(e.detail.state)};
      window.addEventListener('cf-agent-check',listener);
      verify(space,id).catch(()=>{});
      return ()=>window.removeEventListener('cf-agent-check',listener);
    },[space,id]);
    if(!state)return null;
    return jsx('span',{role:'img',title:state.label,'aria-label':state.label,
      className:'flex items-center flex-shrink-0','data-testid':skill?'workspace.library.item.skill.status':'workspace.library.item.agent.status',
      children:state.ok?jsx(Check,{className:'flex-shrink-0 w-[16px] h-[16px] coz-fg-hglt-green'}):
        jsx('svg',{width:16,height:16,viewBox:'0 0 24 24','aria-hidden':true,
          children:[jsx('circle',{cx:12,cy:12,r:11,fill:'#e23b4a'},'circle'),
                    jsx('path',{d:'M8 8l8 8M16 8l-8 8',stroke:'white',strokeWidth:2.4,strokeLinecap:'round'},'cross')]})});
  }

  async function resources(space, filters) {
    const type=filters.res_type_filter?.[0]??-1;
    if(![-1,905].includes(type)||filters.publish_status_filter>0)return [];
    const response=await fetch('/api/chipflow/external_agents',{method:'POST',
      headers:{'Content-Type':'application/json','X-ChipFlow':'A2A'},
      body:JSON.stringify({space,op:'list'})});
    const {data}=await response.json();
    if(!Array.isArray(data))throw Error('请检查登录状态');
    const search=(filters.name||'').trim().toLowerCase();
    return data.filter(a=>a.name.toLowerCase().includes(search)).map(a=>({
      space,res_type:905,res_id:a.id,key:a.id,name:a.name,icon:iconFor(a),runtime:a.runtime,
      desc:a.description||a.endpoint,creator_name:'我',edit_time:a.edit_time,
    }));
  }
  async function agentAction(op,params,space=agentSpace()){
    const r=await fetch('/api/chipflow/external_agents',{method:'POST',
      headers:{'Content-Type':'application/json','X-ChipFlow':'A2A'},body:JSON.stringify({space,op,...params})});
    const data=await r.json().catch(()=>({}));
    if(!r.ok||data.data==null)throw Error(data.error||'无法读取外部 Agent，请检查登录状态');
    return data.data;
  }
  function sessionManager(agentId,workflowId,readonly=false){
    const d=skillDialog('持久会话',`<style>
      .cf-skills.cf-sessions{width:min(720px,90vw);max-height:78vh;overflow:auto}
      .cf-sessions .cf-turn{border:1px solid var(--coz-stroke-primary,#ddd);border-radius:10px;padding:14px;margin-top:10px}
      .cf-sessions .cf-turn pre{font:13px/1.6 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:10px 0 0;max-height:220px;overflow:auto}
      .cf-sessions .cf-turn button{font-size:13px}
      .cf-sessions .cf-turn summary{cursor:pointer;overflow-wrap:anywhere}
    </style>
    <small>仅显示${workflowId?'当前工作流':'此 Agent'}成功保存的会话。每组最多保留 40 轮，合计 64 KB。清空不会删除 Coze 聊天记录。</small>
    <div class="cf-entries" aria-live="polite">正在加载…</div>`);
    d.classList.add('cf-sessions');
    const box=d.querySelector('.cf-entries'),notice=d.querySelector('[role=alert]');
    const params={agentId,workflowId:String(workflowId||'')},space=agentSpace();
    const item=(parent,tag,text)=>{
      const child=document.createElement(tag);child.textContent=text;parent.append(child);return child;
    };
    async function load(){
      try{
        const rows=await agentAction('session_list',params,space);
        box.replaceChildren();
        if(!rows.length){item(box,'p','暂无持久会话').style.cssText='text-align:center;padding:38px 0';return}
        for(const row of rows){
          const el=item(box,'details','');
          el.className='cf-turn';
          const summary=item(el,'summary',(row.group||'默认分组')+' · '+row.count+' 轮 · '+new Date(row.updated*1000).toLocaleString());
          item(summary,'small','工作流 '+row.workflow+' · 会话 '+row.id.slice(0,10));
          const body=item(el,'div','');
          const query={...params,sessionId:row.id};
          el.ontoggle=async()=>{
            if(!el.open||body.childElementCount)return;
            try{
              const entry=await agentAction('session_read',query,space);
              if(!el.open||body.childElementCount)return;
              for(const turn of entry.turns){
                const line=item(body,'div','');line.style.marginTop='16px';
                item(line,'b',turn.title+' · '+turn.node);
                item(line,'pre',turn.user);
                item(line,'pre',JSON.stringify(turn.variables,null,2)).className='coz-fg-secondary';
              }
            }catch(e){notice.textContent=e.message}
          };
          if(!readonly){
            const foot=item(el,'footer','');
            const clear=item(foot,'button','清空此会话');clear.style.color='var(--coz-fg-hglt-red,#cf3040)';
            clear.onclick=async()=>{
              if(!confirm('确定清空此持久会话？已保存的历史将无法恢复。'))return;
              clear.disabled=true;
              try{await agentAction('session_clear',query,space);await load()}
              catch(e){notice.textContent=e.message;clear.disabled=false}
            };
          }
        }
      }catch(e){box.replaceChildren();notice.textContent=e.message}
    }
    load();
  }
  /* external-agent-picker */
  /* skills */
  /* providers */
  /* plugin groups */
  window.ChipFlowLibrary={ToolGroups,ModelGroups,ModelSync,LLMLogo,providerConfig,providerRows,agentAction,sessionManager,skillTabs,SkillPane,SkillBlock,skillConfig,skillRows,config,resources,Status,chooseAgent,iconFor,NodeLogo};
})();
