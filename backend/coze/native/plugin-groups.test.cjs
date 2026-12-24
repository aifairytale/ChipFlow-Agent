const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path')
const registry=require('./plugin-groups.json')
const model=require('./runtime/cli_tools.json')
const api=Function(fs.readFileSync(path.join(__dirname,'plugin-groups.js'),'utf8')+';return createToolGroups')()(registry)
const items=[...model.map(t=>({api_id:String(t.id),name:t.name})),...['eda_status','eda_docs','eda_validate'].map((name,i)=>({name,api_id:String(9860001+i)}))]
test('all 21 tools belong to exactly one category',()=>{
  assert.deepEqual(Object.values(registry[986]).flat().sort(),items.map(x=>x.name).sort())
  assert.equal(api.group(986,items).length,7)
  assert.equal(api.group(986,[{name:'new'}])[0][0],'其他工具')
})
test('category then full selection retains settings and deduplicates',()=>{
  const plugin={id:'986',version_ts:'123',project_id:'0'},draft=()=>false
  const existing=[{api_id:9860004,fc_setting:{id:1}},{api_id:'other'}]
  const selected=api.merge(existing,plugin,api.group(986,items)[0][1],draft)
  assert.equal(selected.length,4)
  const all=api.merge(selected,plugin,items,draft)
  assert.equal(all.length,22)
  assert.deepEqual(api.merge(all,plugin,items,draft),all)
  assert.equal(all[0],existing[0])
  assert.equal(all[2].plugin_version,'123')
  assert.equal(existing.length,2)
})

test('bulk selection uses a single native update and respects failed preflight',async()=>{
  const mock={createContext:()=>({Provider:'provider'}),createElement:(tag,props,...children)=>({tag,props,children}),
    useContext:()=>ctx,useRef:current=>({current}),useEffect:()=>{},useState:v=>[v,()=>{}]}
  let allowed=false,changes=0
  const ctx={list:[{api_id:'other'}],check:async id=>id==='986'&&allowed,isDraft:()=>false,
    change:rows=>{ctx.list=rows;changes++}}
  api.provider(mock,null,ctx)
  const render=()=>{const panel=api.panel({id:'986'},items,true,x=>x);return panel.tag(panel.props)}
  const all=()=>render().children[0].children[2].props.onClick()
  const first=()=>render().children[2].props.button.props.onClick()
  await all();assert.equal(changes,0)
  allowed=true
  await first();assert.equal(ctx.list.length,4)
  await all();assert.equal(ctx.list.length,22)
  await first();assert.equal(ctx.list.length,19)
  await all();await all();assert.deepEqual(ctx.list,[{api_id:'other'}]);assert.equal(changes,5)
  assert.deepEqual(api.panel({id:'986'},items,false,x=>x),items)
})

test('bound tools group by plugin ID and by the picker categories without modifying rows',()=>{
  const rows=items.map(t=>Object.freeze({plugin_id:'986',api_id:t.api_id,api_name:t.name,fc_setting:{test:true}}))
  const original=Object.freeze([rows[4],{plugin_id:'555',api_id:'72',api_name:'custom'},...rows.filter(t=>t!==rows[4])])
  const info={plugin_detail_map:{986:{name:'EasyEDA CLI'},555:{name:'EasyEDA CLI'}}}
  const plugins=api.boundPlugins(original,info)
  assert.deepEqual(plugins.map(p=>[p.id,p.count]),[['986',21],['555',1]])
  assert.deepEqual(plugins[0].groups.map(([name,x])=>[name,x.length]),[
    ['安装与诊断',3],['命令与文档',5],['工程与会话',4],['格式校验',1],
    ['脚本执行',1],['客户端管理',4],['旧版兼容',3]
  ])
  assert.equal(plugins[1].groups[0][0],'其他工具')
  assert.equal(plugins[0].groups[0][1][0].row,rows[0])
  assert.deepEqual(api.boundPlugins([],null),[])
})

test('partial bindings, missing metadata and delayed API details retain every tool',()=>{
  const row={plugin_id:986,api_id:9860004}
  const fallback=api.boundPlugins([row],undefined)[0]
  assert.equal(fallback.groups[0][1][0].row,row)
  const details={plugin_detail_map:{986:{name:'EasyEDA CLI'}},plugin_api_detail_map:{9860004:{name:'cli_detect'}}}
  const [one]=api.boundPlugins([row],details)
  assert.equal(one.title,'EasyEDA CLI')
  assert.equal(one.groups.length,1)
  assert.equal(one.groups[0][0],'安装与诊断')
  assert.equal(one.groups[0][1][0].name,'cli_detect')
  assert.equal(one.count,1)
  assert.deepEqual(api.bound(null,true,'node',[row],details,(t,title)=>[t,title]),[[row,undefined]])
})

test('toolbar drill-down renders original cards lazily and isolates expansion by node',()=>{
  const rows=items.slice(0,2).map(t=>({...t,plugin_id:'986',api_name:t.name}))
  const states=[]
  let slot=0
  const R={createElement:(tag,props,...children)=>({tag,props,children}),useEffect:()=>{},
    useState:initial=>{
      if(Array.isArray(initial))return [initial,()=>{}]
      const i=slot++
      if(!(i in states))states[i]=initial
      return [states[i],v=>{states[i]=typeof v==='function'?v(states[i]):v}]
    }}
  const seen=[]
  const list=api.bound(R,false,'n1',rows,{},(original,title)=>seen.push([original,title]))
  const [entry]=list.tag(list.props)
  const draw=()=>{slot=0;return entry.tag(entry.props)}
  const header=tree=>tree.children[0].children[0]
  const button=(tree,i)=>header(tree.children[1].children[i])
  const click=btn=>btn.props.onClick()
  let tree=draw()
  assert.equal(header(tree).props['aria-expanded'],false)
  click(header(tree))
  tree=draw()
  assert.equal(button(tree,0).props['aria-expanded'],false)
  assert.equal(seen.length,0)
  click(button(tree,0))
  tree=draw()
  assert.equal(button(tree,0).props['aria-expanded'],true)
  assert.equal(button(tree,1).props['aria-expanded'],false)
  assert.equal(seen.length,1)
  assert.equal(seen[0][0],rows[0])
  assert.equal(seen[0][1],'cli_detect')
  click(header(tree))
  tree=draw()
  assert.equal(tree.children[1],false)
  click(header(tree))
  assert.equal(button(draw(),0).props['aria-expanded'],true)
  assert.notEqual(list.props.key,api.bound(R,false,'n2',rows,{},()=>{}).props.key)
})

const binding=(plugin_id,api_id,api_name)=>Object.freeze({plugin_id,api_id,api_name,fc_setting:{api_id}})
const detect=binding('986','1','cli_detect'),doctor=binding(986,2,'cli_doctor'),help=binding('986','3','cli_help')
const other=binding('42','1','cli_detect')
function sidebar(rows,{readonly=false,external=false,open=true,native=true}={}){
  const form=Object.freeze({
    pluginFCParam:Object.freeze({pluginList:Object.freeze(rows),global_setting:{mode:'auto'}}),
    workflowFCParam:{workflowList:[{workflow_id:'123'}]},knowledgeFCParam:{knowledgeList:[{id:'111'}]}
  })
  const changes=[],cards=[],buttons=[],tips=[]
  const R={createElement:(tag,props,...children)=>({tag,props,children}),useEffect:()=>{},
    useState:initial=>[Array.isArray(initial)?initial:initial instanceof Set?new Set(['安装与诊断','命令与文档','其他工具']):open,()=>{}]}
  const render=(row,title,customRemove)=>{cards.push({row,title,customRemove});return null}
  const details={plugin_detail_map:{986:{name:'同名插件'},42:{name:'同名插件'}}}
  const tree=api.bound(R,external,'workflow/node',rows,details,render,
    {value:form,readonly,onChange:value=>changes.push(value),
      ...(native?{TrashIcon:'IconCozTrashCan',Tooltip:'Tooltip'}:{})})
  function visit(el){
    if(!el)return
    if(el.tag==='Tooltip')tips.push(el.props.content)
    if(el.props?.['data-remove'])buttons.push(el)
    el.children?.forEach(visit)
  }
  if(!external)tree.tag(tree.props).forEach(el=>visit(el.tag(el.props)))
  function click(scope,index=0) {
    const el=buttons.filter(btn=>btn.props['data-remove']===scope)[index]
    assert.ok(el)
    assert.equal(el.props.type,'button')
    let stopped=false
    el.props.onClick({stopPropagation:()=>{stopped=true}})
    assert.ok(stopped)
    assert.equal(changes.length,1)
    const [next]=changes
    assert.equal(next.workflowFCParam,form.workflowFCParam)
    assert.equal(next.knowledgeFCParam,form.knowledgeFCParam)
    assert.equal(next.pluginFCParam.global_setting,form.pluginFCParam.global_setting)
    return next.pluginFCParam.pluginList
  }
  return {buttons,cards,click,changes,tips}
}

test('all three removal levels use the native trash icon and describe their exact scope',()=>{
  const {buttons,tips}=sidebar([detect,doctor])
  assert.deepEqual(buttons.map(el=>el.props['data-remove']),['plugin','category','tool','tool'])
  assert.deepEqual(tips,['全部移除 同名插件（2 个工具）','移除本类 同名插件 / 安装与诊断（2 个工具）',
    '移除 同名插件 / cli_detect','移除 同名插件 / cli_doctor'])
  assert.deepEqual(buttons.map(el=>el.props['aria-label']),tips)
  for(const button of buttons){
    assert.equal(button.children.length,1)
    assert.equal(button.children[0].tag,'IconCozTrashCan')
    assert.equal(button.children[0].props['aria-hidden'],true)
    assert.equal(button.props.title,undefined)
  }
})

test('cached chunks keep an icon and native title even before Coze components load',()=>{
  const panel=sidebar([detect],{native:false})
  assert.equal(panel.buttons.length,3)
  for(const button of panel.buttons){
    assert.equal(button.children[0].tag,'svg')
    assert.equal(button.props.title,button.props['aria-label'])
  }
  assert.deepEqual(panel.click('tool'),[])
})

test('collapsed plugin removes only its own tools, even with shared names and API IDs',()=>{
  const panel=sidebar([detect,other,help,doctor],{open:false})
  assert.deepEqual(panel.buttons.map(el=>el.props['data-remove']),['plugin','plugin'])
  assert.equal(panel.cards.length,0)
  assert.deepEqual(panel.click('plugin'),[other])
})

test('category removal targets the bound subset and retains order and settings',()=>{
  const panel=sidebar([detect,other,help,doctor])
  const button=panel.buttons.find(el=>el.props['data-remove']==='category')
  assert.match(button.props['aria-label'],/^移除本类 /)
  assert.match(button.props['aria-label'],/安装与诊断.*2 个工具/)
  const next=panel.click('category')
  assert.deepEqual(next,[other,help])
  assert.equal(next[1],help)
  assert.equal(next[1].fc_setting,help.fc_setting)
  assert.deepEqual(api.boundPlugins(next,{}).map(p=>p.groups[0][0]),['其他工具','命令与文档'])
})

test('single removal keeps siblings, then empty groups and plugins disappear',()=>{
  const panel=sidebar([detect,other,help,doctor])
  assert.equal(panel.cards.length,4)
  assert.ok(panel.cards.every(card=>card.customRemove))
  assert.equal(panel.buttons.filter(b=>b.props['data-remove']==='tool').length,4)
  assert.deepEqual(panel.click('tool',1),[detect,other,help])
  assert.deepEqual(sidebar([detect,other]).click('category',1),[detect])
  const none=sidebar([other]).click('tool')
  assert.deepEqual(none,[])
  assert.equal(sidebar(none).buttons.length,0)
})

test('readonly nodes expose no removal controls and external agents keep native rows',()=>{
  for (const options of [{readonly:true},{external:true}]){
    const panel=sidebar([detect,other],options)
    assert.equal(panel.buttons.length,0)
    assert.deepEqual(panel.cards.map(card=>card.row),[detect,other])
    assert.ok(panel.cards.every(card=>!card.customRemove))
    assert.equal(panel.changes.length,0)
  }
})

test('interleaved tools keep plugin positions until the last tool is removed',()=>{
  let order
  const R={createElement:(tag,props)=>({tag,props}),useEffect:fn=>fn(),
    useState:initial=>[order??=initial,v=>{order=v}]}
  const draw=rows=>{
    const tree=api.bound(R,false,'node',rows,{},()=>{})
    return tree.tag(tree.props).map(entry=>entry.props.plugin.id)
  }
  assert.deepEqual(draw([detect,other,help]),['986','42'])
  assert.deepEqual(draw([other,help]),['986','42'])
  assert.deepEqual(draw([other]),['42'])
  assert.deepEqual(draw([other,doctor]),['42','986'])
})
