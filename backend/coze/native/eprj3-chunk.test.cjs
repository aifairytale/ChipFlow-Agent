// Exercise the actual v0.5.1 picker and field callbacks after all bundle patches.
// Supply the assembled workflow chunk on stdin. The component dependencies below
// stand in for Coze's form services and JSX renderer, not the plugin bindings.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const chunk = fs.readFileSync(0, 'utf8');
const start = chunk.indexOf('nF=e=>',chunk.indexOf('nM=n("936526")'));
const end = chunk.indexOf(',nV=n("91598")', start);
assert.ok(start > 0 && end > start);
const noop = () => {};
const empty = () => ({});
const jsx = (type,props) => ({type,props});
const tx = {Plugin:'plugin',Workflow:'workflow',Knowledge:'knowledge'};
const ToolGroups = {
  provider:(R,child,config)=>config,
  bound:(R,external,key,rows,details,render,editor)=>({external,rows,render,editor})
};
const deps = {
  O:{createElement:jsx,useRef:empty,useState:x=>[x,noop],useEffect:noop},
  p:{jsx,jsxs:jsx}, tx, c:{_:Object.assign}, D:{_:Object.assign},
  L:{j1:empty,aQ:empty,oO:empty}, m:{PF:empty,G2:()=>({isFunctionCallModel:()=>true})},
  T:{j:()=>false}, e1:()=>true, eV:{}, eT:{}, e0:'add', ty:{ae:()=>false,Vq:empty},
  t9:{b:()=>({refetch:noop})}, tG:{}, nE:{}, nP:{tx:{}}, nD:{A:empty}, nS:{_:noop},
  nI:{md:empty,wL:{}}, nC:{sD:{}}, nM:{Z:{}}, nT:{}, nN:'card', nf:'settings', nt:{},
  J:()=>noop, _:{o:{t:key=>key}}, window:{ChipFlowLibrary:{ToolGroups}}, setTimeout:noop, V:{}, R:{}
};
const {nR,nF} = vm.runInNewContext('const '+chunk.slice(start,end)+';({nR,nF})',deps);
for (const external of [false,true]) {
  const other = {plugin_id:'986',api_id:'9860001',api_name:'eda_status'};
  const workflows = {workflowList:[]};
  let fc = {pluginFCParam:{pluginList:[other]},workflowFCParam:workflows};
  const field = () => nR({external,value:fc,onChange:next=>fc=next}).props;
  const popup = nF({...field().actionButton.props,visible:true}).props.tabs.tabPanes;
  assert.equal(popup.some(p=>p.tabPaneProps.itemKey===tx.Knowledge),!external);
  assert.equal(popup.some(p=>/eprj3/i.test(p.tabPaneProps.tab)),false);
  const plugins = popup.find(p=>p.tabPaneProps.itemKey===tx.Plugin);
  const picker = plugins.content.props.children[1].props.children[1].props.children;
  assert.equal(!!picker.external,external);
  assert.equal(picker.list[0],other);
  const item = {plugin_id:'987',api_id:'9870011',api_name:'project_init'};
  picker.change([...picker.list,item]);
  assert.equal(fc.pluginFCParam.pluginList.length,2);
  assert.equal(fc.workflowFCParam,workflows);
  const bound = () => field().children.find(c=>c?.rows);
  assert.equal(!!bound().external,external);
  const card = bound().render(item,'project_init',true);
  assert.equal(card.type,'card');
  assert.equal(card.props.title,'project_init');
  assert.equal(card.props.showDeleteBtn,false);
  const settings = {request_params:[{name:'board_w'}]};
  card.props.settingRender.props.onChange(settings);
  assert.equal(fc.pluginFCParam.pluginList[1].fc_setting,settings);
  const {editor} = bound();
  editor.onChange({...editor.value,pluginFCParam:{pluginList:[other]}});
  assert.equal(fc.pluginFCParam.pluginList.length,1);
  assert.equal(fc.pluginFCParam.pluginList[0],other);
  assert.equal(fc.workflowFCParam,workflows);
}
console.log('EasyEDA EPRJ3 native picker and node callbacks OK');
