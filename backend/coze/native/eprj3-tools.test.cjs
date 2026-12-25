const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {execFileSync}=require('node:child_process');
const source=name=>fs.readFileSync(path.join(__dirname,name),'utf8');
const products=JSON.parse(execFileSync(process.env.PYTHON || (process.platform==='win32'?'python':'python3'),
  ['-B','-c','from eprj3_plugin import picker_config;import json;print(json.dumps(picker_config()))'],{cwd:__dirname}));
const catalog=products[987];
const categories={...require('./plugin-groups.json'),987:catalog.groups};
const create=Function(source('plugin-groups.js')+';return createToolGroups')();
const ui=create(categories,products);
const items=Object.entries(catalog.tools).map(([api_id,t])=>({api_id,name:t.name,description:t.summary}));
const plugin={id:'987',version_ts:'1',project_id:'0'};
const groups=ui.group(plugin.id,items);
const bind=rows=>ui.merge([],plugin,rows,()=>false);
const other={plugin_id:'986',api_id:'9860001',api_name:'eda_status'};
test('EasyEDA EPRJ3 uses one online product with six complete categories',()=>{
  assert.deepEqual(Object.keys(products),['987']);
  assert.equal(catalog.name,'EasyEDA EPRJ3');
  assert.deepEqual(groups.map(([label,rows])=>rows.length),[10,12,8,4,12,8]);
  assert.deepEqual(items.map(x=>+x.api_id),Array.from({length:54},(_,i)=>9870001+i));
  assert.deepEqual(Object.values(catalog.groups).flat().sort(),items.map(t=>t.name).sort());
  assert.deepEqual(ui.matches(987,items,' PCB 编辑 '),groups[3][1]);
  assert.deepEqual(ui.matches(987,items,'无此工具'),[]);
  assert.deepEqual(ui.matches(987,items,' PCB_DRC ').map(t=>t.name),['pcb_drc']);
  assert.ok(ui.matches(987,items,'放置元器件').some(t=>t.name==='sch_place'));
  const rows=bind(items);
  assert.ok(rows.every(t=>t.plugin_id==='987'&&!t.is_draft&&t.plugin_from===0));
  const [bound]=ui.boundPlugins(rows.map(({plugin_id,api_id})=>({plugin_id,api_id})),null);
  assert.equal(bound.title,catalog.name);
  assert.deepEqual(bound.groups.map(([label,tools])=>tools.length),[10,12,8,4,12,8]);
});

test('native picker preserves CLI bindings, settings, search results and external Agent defaults',async()=>{
  const [single]=bind(groups[1][1]);
  single.fc_setting={request_params:[{name:'pcb',required:true}]};
  const ctx={list:[other,single],external:true,isDraft:()=>false,check:async id=>id==='987',
    change:rows=>{ctx.list=rows}};
  let query='';
  const react={createElement:(tag,props,...children)=>({tag,props,children}),createContext:()=>({}),
    useRef:current=>({current}),useEffect:()=>{},useContext:()=>ctx,useState:v=>[v,()=>{}]};
  ui.provider(react,null,ctx);
  const render=()=>{
    let slot=0;
    react.useState=v=>++slot===3?[query,t=>{query=t}]:[v,()=>{}];
    const panel=ui.panel(plugin,items,true,x=>x);
    return panel.tag(panel.props);
  };
  const bulk=()=>render().children[0].children[2].props.onClick();
  const category=i=>render().children[3+i].props.button.props.onClick();
  await category(1);
  assert.equal(ctx.list.length,13);
  assert.equal(ctx.list[1],single);
  render().children[2].children[0].props.onChange({target:{value:'pcb_place'}});
  await bulk();
  assert.equal(ctx.list.length,14);
  assert.equal(ctx.list.at(-1).api_name,'pcb_place');
  await bulk();
  assert.equal(ctx.list.length,13);
  query='';
  await bulk();
  assert.equal(ctx.list.length,55);
  assert.equal(ctx.list[1],single);
  await category(1);
  assert.equal(ctx.list.length,43);
  await bulk();
  await bulk();
  assert.deepEqual(ctx.list,[other]);
  const cli=ui.panel({id:'986'},[other],true,x=>x);
  assert.deepEqual(cli.tag(cli.props),[other]);
});

test('external agent groups only EPRJ3 and removal keeps unrelated tools',()=>{
  const rows=[other,...bind(items)];
  const react={createElement:(tag,props,...children)=>({tag,props,children}),
    useState:v=>[v,()=>{}],useEffect:()=>{}};
  let result;
  const editor={value:{pluginFCParam:{pluginList:rows}},onChange:value=>result=value};
  const children=ui.bound(react,true,'node',rows,{},x=>x,editor).filter(Boolean);
  assert.equal(children.length,2);
  assert.equal(children[0],other);
  const [panel]=children[1].tag(children[1].props);
  assert.equal(panel.props.plugin.count,54);
  panel.props.remove(rows.slice(1));
  assert.deepEqual(result.pluginFCParam.pluginList,[other]);
});
test('external agent persists the same plugin bindings across reload',()=>{
  const create=vm.runInNewContext(source('node-ui.js')+'\ncreateExternalAgent');
  const {formMeta}=create({llm:{meta:{test:{}},formMeta:{validate:{}}},formats:{Text:1,Markdown:2,JSON:3},
    nanoid:()=> 'test',stringType:'string'});
  const fcParam={pluginFCParam:{pluginList:bind(groups[4][1])},
    workflowFCParam:{workflowList:[{workflow_id:'123'}]}};
  const form=formMeta.formatOnInit({inputs:{externalAgentId:'test',externalAgentFormat:'text',fcParam}});
  const saved=JSON.parse(JSON.stringify(formMeta.formatOnSubmit(form)));
  assert.deepEqual(saved.inputs.fcParam,JSON.parse(JSON.stringify(fcParam)));
  assert.deepEqual(formMeta.formatOnInit(saved).fcParam,saved.inputs.fcParam);
});
