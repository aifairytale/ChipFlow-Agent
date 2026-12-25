// Use Coze's online product rows for binding, never a second copy of the tool list.
function createToolGroups(categories, products = {}) {
  let Context, React;
  function provider(R, child, value) {
    React=R;
    Context ??= R.createContext(null);
    return R.createElement(Context.Provider,{value},child);
  }
  function group(id,rows) {
    const groups=new Map(), names=new Map();
    for(const [title,tools] of Object.entries(categories[id]||{})){
      groups.set(title,[]);
      for(const name of tools) names.set(name,title);
    }
    for(const row of rows){
      const key=names.get(row.name)||'其他工具';
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(row);
    }
    return [...groups].filter(([,items])=>items.length);
  }
  function matches(id, rows, query) {
    const q = query.trim().toLowerCase();
    if (!q) return rows;
    const exact = rows.filter(row => row.name?.toLowerCase() === q);
    if (exact.length) return exact;
    const groups = group(id, rows);
    return groups.flatMap(([label, tools]) => tools.filter(row => {
      const info = products[id]?.tools[row.api_id];
      return [label, row.name, row.description, info?.title, info?.summary]
        .some(text => text?.toLowerCase().includes(q));
    }));
  }
  function merge(list,plugin,items,isDraft){
    const seen=new Set(list.map(i=>String(i.api_id)));
    const next=list.slice();
    for(const api of items){
      if(!api.api_id||seen.has(String(api.api_id)))continue;
      seen.add(String(api.api_id));
      next.push({plugin_id:api.plugin_id||plugin.id,api_id:api.api_id,api_name:api.name,
        plugin_version:plugin.version_ts||"",is_draft:isDraft(plugin.project_id),plugin_from:api.plugin_from??0});
    }
    return next;
  }
  function Panel({plugin,items,render}){
    const ctx=React.useContext(Context), h=React.createElement;
    const [busy,setBusy]=React.useState(false),[error,setError]=React.useState('');
    const [query,setQuery]=React.useState('');
    const latest=React.useRef(ctx);
    latest.current=ctx;
    React.useEffect(()=>()=>{latest.current=null},[]);
    const product=products[plugin.id];
    if(!ctx || (ctx.external && !product))return items.map(render);
    const selected=new Set(ctx.list.map(x=>String(x.api_id)));
    const filtered=matches(plugin.id,items,query);
    const searching=!!query.trim();
    const groups=group(plugin.id,filtered);
    const pending=rows=>rows.filter(x=>!selected.has(String(x.api_id)));
    const update=async(rows,remove)=>{
      if(busy)return;
      setBusy(true);setError('');
      try{
        if(!remove && !await ctx.check(plugin.id,plugin.version_ts))return;
        const current=latest.current;
        if(!current)return;
        const ids=new Set(rows.map(r=>String(r.api_id)));
        const next=remove?current.list.filter(x=>!ids.has(String(x.api_id))):
          merge(current.list,plugin,rows,current.isDraft);
        if(next.length!==current.list.length)current.change(next);
      }catch{setError('未能更新工具，请检查插件版本及节点权限。')}
      finally{setBusy(false)}
    };
    const action=(rows,all=false)=>{
      const remaining=pending(rows),remove=!remaining.length;
      return h('button',{type:'button',disabled:busy,onClick:()=>update(rows,remove),
        style:{cursor:busy?'wait':'pointer',border:0,borderRadius:7,padding:'6px 14px',minWidth:98,
          background:remove?'#eeeef4':all?'#5149da':'#eeedff',color:remove?'#505061':all?'white':'#4841cb',
          fontWeight:600,fontSize:13}},all && searching ? (remove?'移除匹配项':'添加匹配项') :
          remove?(all?'全部移除':'移除本类'):(all?'全部添加':'添加本类'));
    };
    const line={display:'flex',alignItems:'center',gap:10,padding:'10px 16px',borderBottom:'1px solid #e5e5ec'};
    return h('div',{style:{background:'white'}},
      h('div',{style:{...line,background:'#f6f6fb'}},
        h('strong',{style:{fontSize:14}},'工具分类'),
        h('span',{style:{flex:1,color:'#656579',fontSize:12}},'已选 '+(items.length-pending(items).length)+' / '+items.length+' · 运行时按权限过滤'),
        filtered.length ? action(filtered,true) : null),
      error&&h('p',{role:'alert',style:{color:'#b3283c',padding:8}},error),
      ...(product ? [h('div',{key:'filter',style:line},
        h('input',{type:'search',value:query,placeholder:'搜索工具名、用途或类别',
          'aria-label':'搜索 '+product.name+' 工具',onChange:e=>setQuery(e.target.value),
          onKeyDown:e=>e.stopPropagation(),style:{flex:1,minWidth:0,fontSize:13,border:'1px solid #dedee8',
            borderRadius:7,color:'#354052',padding:'7px 10px',background:'transparent'}}),
        h('span',{role:'status',style:{color:'#656579',fontSize:12}},
          filtered.length ? filtered.length+' 个工具' : '没有匹配的工具'))] : []),
      ...groups.map(([name,rows])=>h(Section,{key:name,name,rows,render,line,
        searching,count:rows.length-pending(rows).length,button:action(rows)})));
  }
  function Section({name,rows,render,line,count,button,searching}){
    const h=React.createElement,[open,toggle]=React.useState(searching);
    React.useEffect(()=>toggle(searching),[searching]);
    return h('section',null,h('div',{style:line},
      h('button',{type:'button','aria-expanded':open,onClick:()=>toggle(!open),
        style:{cursor:'pointer',display:'flex',alignItems:'center',gap:10,background:'transparent',border:0,
          textAlign:'left',flex:1,padding:'5px 0',fontWeight:600,color:'#272736'}},
        h('span',{'aria-hidden':true,style:{width:12,color:'#77758a'}},open?'▾':'▸'),name,
        h('span',{style:{fontSize:12,fontWeight:400,color:count?'#5149da':'#77758a'}},count+' / '+rows.length)),
      button),open&&rows.map(render));
  }
  function panel(plugin,items,enabled,render){
    if(!Context||!enabled||!Object.hasOwn(categories,String(plugin.id)))return items.map(render);
    return React.createElement(Panel,{plugin,items,render,key:String(plugin.id)});
  }
  // The workflow form still owns a flat list. Keep its original row objects
  // for native settings, copy, version checks and removal.
  function boundPlugins(rows, details) {
    const plugins = new Map();
    for (const row of rows) {
      const id = String(row.plugin_id);
      const info = details?.plugin_detail_map?.[id];
      if (!plugins.has(id)) {
        plugins.set(id, {
          id, title: info?.name || products[id]?.name || row.plugin_name || '插件 ' + id,
          icon: info?.icon_url, tools: []
        });
      }
      const name = details?.plugin_api_detail_map?.[row.api_id]?.name || row.api_name ||
        products[id]?.tools[row.api_id]?.name || row.name;
      plugins.get(id).tools.push({name: name || '工具 ' + row.api_id, row});
    }
    return Array.from(plugins.values(), ({id, title, icon, tools}) => ({
      id, title, icon, tools, count: tools.length, groups: group(id, tools)
    }));
  }

  function BoundPlugin({R, plugin, render, remove, TrashIcon, Tooltip}) {
    const h = R.createElement;
    const [open, setOpen] = R.useState(false);
    const [expanded, setExpanded] = R.useState(new Set());
    const toggleGroup = name => setExpanded(previous => {
      const next = new Set(previous);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
    function action(scope, name, tools) {
      if (!remove) return null;
      const label = {plugin: '全部移除', category: '移除本类', tool: '移除'}[scope];
      const target = scope === 'plugin' ? name : plugin.title + ' / ' + name;
      const count = scope === 'tool' ? '' : '（' + tools.length + ' 个工具）';
      const description = label + ' ' + target + count;
      // Cached workflow chunks may not yet supply the Coze icon and tooltip.
      const icon = TrashIcon ? h(TrashIcon, {'aria-hidden': true}) :
        h('svg', {width: 16, height: 16, viewBox: '0 0 24 24', 'aria-hidden': true,
          fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round'},
          h('path', {d: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7'}));
      const button = h('button', {
        type: 'button', className: 'cf-bound-remove', 'data-remove': scope,
        'aria-label': description, title: Tooltip ? undefined : description,
        onClick: event => {
          event.stopPropagation();
          remove(tools.map(tool => tool.row));
        }
      }, icon);
      return Tooltip ? h(Tooltip, {content: description, autoAdjustOverflow: true}, button) : button;
    }
    function header(name, tools, visible, toggle, top) {
      const count = tools.length;
      const button = h('button', {
        type: 'button', className: top ? 'cf-bound-plugin' : 'cf-bound-category',
        'aria-expanded': visible, onClick: toggle, title: name
      },
      h('svg', {width: 14, height: 14, viewBox: '0 0 16 16', 'aria-hidden': true},
        h('path', {d: 'M6 3.5 10.5 8 6 12.5', fill: 'none', stroke: 'currentColor',
          strokeWidth: 1.6, strokeLinecap: 'round', strokeLinejoin: 'round'})),
      top && plugin.icon && h('img', {src: plugin.icon, width: 20, height: 20, alt: ''}),
      h('span', {className: 'cf-bound-name'}, name),
      h('span', {className: 'cf-bound-count'}, top ? count + ' 个工具' : count));
      return h('div', {className: top && visible ? 'cf-bound-line cf-bound-open' : 'cf-bound-line'},
        button, action(top ? 'plugin' : 'category', name, tools));
    }
    return h('div', {className: 'cf-bound-tree'},
      header(plugin.title, plugin.tools, open, () => setOpen(v => !v), true),
      open && h('div', {className: 'cf-bound-branches'},
        ...plugin.groups.map(([name, tools]) => {
          const visible = expanded.has(name);
          return h('div', {key: name},
            header(name, tools, visible, () => toggleGroup(name), false),
            visible && h('div', {className: 'cf-bound-leaves'},
              ...tools.map(tool =>
                h('div', {key: String(tool.row.api_id), className: 'cf-bound-leaf'},
                  render(tool.row, tool.name, !!remove), action('tool', tool.name, [tool])))));
        })));
  }

  function BoundList({R, rows, details, render, editor, only}) {
    // Interleaved A1, B1, A2 bindings should still display A above B after
    // removing A1. Keep this order local to the node, never sort stored rows.
    const displayRows = only ? rows.filter(row => String(row.plugin_id) === only) : rows;
    const byId = new Map(boundPlugins(displayRows, details).map(plugin => [plugin.id, plugin]));
    const [order, setOrder] = R.useState([...byId.keys()]);
    const visible = [...new Set([...order, ...byId.keys()])].filter(id => byId.has(id));
    R.useEffect(() => {
      if (visible.length !== order.length || visible.some((id, i) => id !== order[i])) setOrder(visible);
    });

    // Filter the exact rows displayed by this node. One form update preserves
    // the order and settings of siblings, even when two plugins share a name.
    const remove = !editor?.readonly && typeof editor?.onChange === 'function' ? targets => {
      const selected = new Set(targets);
      const pluginList = rows.filter(row => !selected.has(row));
      if (pluginList.length === rows.length) return;
      const value = editor.value;
      editor.onChange({...value, pluginFCParam: {...value.pluginFCParam, pluginList}});
    } : null;
    return visible.map(id =>
      R.createElement(BoundPlugin, {key: id, R, plugin: byId.get(id), render, remove,
        TrashIcon: editor?.TrashIcon, Tooltip: editor?.Tooltip}));
  }

  function bound(R, external, nodeKey, rows, details, render, editor) {
    if (external) {
      // External agents retain their standard cards for every other plugin.
      // Keep all rows in the editor so a category removal preserves siblings.
      const shown = new Set();
      return rows.map(row => {
        const id = String(row.plugin_id);
        if (!products[id]) return render(row);
        if (shown.has(id)) return null;
        shown.add(id);
        return R.createElement(BoundList, {key: nodeKey+'/'+id, R, rows, details, render, editor, only: id});
      });
    }
    return R.createElement(BoundList, {key: nodeKey, R, rows, details, render, editor});
  }

  return {provider, panel, group, matches, merge, bound, boundPlugins};
}

if (typeof document !== 'undefined') {
  const style = document.createElement('style');
  style.textContent = `
    .cf-bound-tree {
      min-width:0; width:100%; box-sizing:border-box;
      border:1px solid var(--coz-stroke-primary,#e6e7ee); border-radius:9px;
      background:var(--coz-bg-primary,#fff); color:var(--coz-fg-primary,#242631);
    }
    .cf-bound-tree + .cf-bound-tree {margin-top:6px}
    .cf-bound-line,.cf-bound-leaf {display:flex;align-items:center;min-width:0;gap:2px;padding-right:4px}
    .cf-bound-tree > .cf-bound-line {padding-right:13px}
    .cf-bound-branches .cf-bound-line {padding-right:7px}
    .cf-bound-open {background:var(--coz-mg-secondary,#f7f8fb);border-radius:8px 8px 0 0}
    .cf-bound-tree .cf-bound-plugin,.cf-bound-tree .cf-bound-category {
      display:flex; align-items:center; gap:7px; padding:0 6px 0 10px;
      flex:1; min-width:0; box-sizing:border-box; border:none; border-radius:8px;
      cursor:pointer; color:inherit; font:inherit; font-size:13px; font-weight:500;
      text-align:left; background:transparent; min-height:40px;
    }
    .cf-bound-tree .cf-bound-category {min-height:32px; padding:0 6px 0 5px; font-size:12px}
    .cf-bound-tree :is(.cf-bound-plugin,.cf-bound-category):hover {background:var(--coz-mg-primary,#f2f3f8)}
    .cf-bound-tree :is(.cf-bound-plugin,.cf-bound-category,.cf-bound-remove):focus-visible {outline:2px solid var(--coz-fg-hglt,#5149ef);outline-offset:-2px}
    .cf-bound-tree .cf-bound-remove {
      display:inline-flex;align-items:center;justify-content:center;flex:none;
      width:28px;height:28px;padding:0;border:none;border-radius:6px;background:transparent;
      font-size:16px;line-height:1;color:var(--coz-fg-secondary,#626678);cursor:pointer;
    }
    .cf-bound-tree .cf-bound-remove svg {width:16px;height:16px;pointer-events:none}
    .cf-bound-tree .cf-bound-remove:is(:hover,:focus-visible) {
      color:var(--coz-fg-hglt-red,#bd3047);background:var(--coz-mg-hglt-red,#c52b440f);
    }
    .cf-bound-tree :is(.cf-bound-plugin,.cf-bound-category)>svg {color:var(--coz-fg-secondary,#72758a);flex:none}
    .cf-bound-tree :is(.cf-bound-plugin,.cf-bound-category)[aria-expanded=true]>svg {transform:rotate(90deg)}
    .cf-bound-tree .cf-bound-plugin img {border-radius:5px;object-fit:contain;flex:none}
    .cf-bound-name {flex:1;min-width:0;text-overflow:ellipsis;white-space:nowrap;overflow:hidden}
    .cf-bound-count {flex:none;white-space:nowrap;font-size:11px;line-height:18px;min-width:18px;padding:0 5px;box-sizing:border-box;
      font-weight:400;font-variant-numeric:tabular-nums;text-align:center;border-radius:6px;
      background:var(--coz-mg-primary,#eff0f6);color:var(--coz-fg-secondary,#626678)}
    .cf-bound-branches {margin:5px 6px 6px 16px;border-left:1px solid var(--coz-stroke-primary,#e6e7ee);padding-left:4px}
    .cf-bound-leaves {display:flex;flex-direction:column;gap:6px;margin:2px 2px 6px 15px;min-width:0}
    .cf-bound-leaf {border:1px solid var(--coz-stroke-primary,#e6e7ee);border-radius:8px;background:var(--coz-mg-card,transparent)}
    .cf-bound-leaf:hover {background:var(--coz-mg-secondary,#f7f8fb)}
    .cf-bound-leaf .cf-bound-card {min-width:0;flex:1;margin:0;padding-right:0;background:transparent;border:0}
  `;
  document.head.append(style);
}
