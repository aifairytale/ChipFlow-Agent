// Run against the real form formatter with the pinned registry bindings stubbed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, 'node-ui.js'), 'utf8');
const create = vm.runInNewContext(source + '\ncreateExternalAgent;');
const {formMeta} = create({
  llm: {meta:{test:{}},formMeta:{validate:{}}},
  formats: {Text:1,Markdown:2,JSON:3}, nanoid:()=> 'test', stringType:'string'
});
const input = (settings)=>({inputs:{
  externalAgentId:'dsh', externalAgentSettings:settings,externalAgentFormat:'text',
  externalAgentPrompt:'用户 {{part}}',inputParameters:[{name:'part'}]
}});
test('separate DSH prompts and permissions survive save and reload',()=>{
  const settings = {systemPrompt:'规则 {{part}}',profile:'coze-custom',effort:'max',allowWeb:true,
    permissions:{sandbox:"workspace-write",approval:"never",allow:["read","skill","pwsh"],
      additionalWritableRoots:["D:\\Reports"],mcp:{docs:["lookup"]},maxDepth:2,skillScripts:true}};
  const form = formMeta.formatOnInit(input(settings));
  assert.equal(form.$$prompt_decorator$$.prompt, '用户 {{part}}');
  assert.equal(form.$$prompt_decorator$$.systemPrompt, '规则 {{part}}');
  assert.ok(source.includes("name:'$$prompt_decorator$$.systemPrompt'"));
  form.$$prompt_decorator$$.systemPrompt='新规则';
  const saved = formMeta.formatOnSubmit(form);
  assert.equal(saved.inputs.externalAgentPrompt,'用户 {{part}}');
  assert.deepEqual(JSON.parse(JSON.stringify(saved.inputs.externalAgentSettings)),{...settings,systemPrompt:'新规则'});
  assert.equal(formMeta.formatOnInit(saved).$$prompt_decorator$$.systemPrompt,'新规则');
});
test('Codex stays user-only and legacy DSH keeps its permissions',()=>{
  const codex = {model:'codex',effort:'medium'};
  const submit = settings=>formMeta.formatOnSubmit(formMeta.formatOnInit(input(settings))).inputs.externalAgentSettings;
  assert.deepEqual(JSON.parse(JSON.stringify(submit(codex))),codex);
  const old={profile:'coze-custom',permissions:{sandbox:'read-only',approval:'ask',allow:[],disableTools:true}};
  const normalized=submit(old);
  assert.equal(normalized.permissions.approval,'never');
  assert.equal(normalized.permissions.disableTools,true);
  assert.equal(normalized.permissions.allow.length,0);
  assert.equal(old.permissions.approval,'ask');
  for (const profile of ['coze-read','coze-extract','coze-edit','coze-eda']){
    const opts = submit({profile});
    assert.ok(!opts.allowWeb);
    if(['coze-read','coze-extract'].includes(profile))assert.equal(opts.profile,'coze-mini');
    else {
      assert.equal(opts.profile,'coze-custom');
      assert.equal(opts.permissions.terminal,profile==='coze-edit');
      assert.equal(opts.permissions.eda,profile==='coze-eda');
    }
  }
});

// Render the parameter controls with the Coze components stubbed. Exercise their
// actual onChange handlers so tests cover defaults, serialization and reset.
const access=fs.readFileSync(path.join(__dirname,'dsh-permissions.js'),'utf8');
function panel(settings,readonly=false,group='fs') {
  const caps={defaultProfile:'coze-mini',dshEfforts:['off','low','high','max'],
    dshMcp:[{id:'chipflow_eda',tools:['run_eda']},{id:'docs',tools:['lookup','index']}],
    profiles:['coze-mini','coze-standard','coze-full','coze-custom'].map(id=>({id,name:id}))};
  let next;
  const render=vm.runInNewContext(access+'\n'+fs.readFileSync(path.join(__dirname,'agent-panel.js'),'utf8')+'\nAgentParameterPanel;',{
    l:{jsx:(tag,props)=>typeof tag==='function'?tag(props):({tag,props})},a:{useState:x=>[x===null?caps:x==='fs'?group:x,()=>{}],useEffect(){},useLayoutEffect(){},useRef:()=>({})},
    T:'row',p:{Ph:'select',FX:'radio',Y8:'option'},I:'line',E:'number',v:{rs:'switch'},k:{Z:{radioGroup:''}}
  });
  const tree=render({settings,readonly,agent:{runtime:'dsh',name:'DSH'},onChange:v=>{next=JSON.parse(JSON.stringify(v))}});
  const nodes=[];
  function visit(node){
    if(Array.isArray(node))node.forEach(visit);
    else if(node?.props){nodes.push(node.props);visit(node.props.children);visit(node.props.center)}
  }
  visit(tree);
  return {tree,ctrl:label=>nodes.find(p=>p.name===label)||nodes.find(p=>p['aria-label']===label)||nodes.find(p=>p.children===label),result:()=>next};
}

function selectRadio(view,title,value){view.ctrl(title).onChange({target:{value}});return view.result()}
function initial(){
  const start=panel({mode:'persistent'});
  start.ctrl('权限预设').onChange('coze-custom');
  return start.result();
}
test('DSH default low, five permission sections, automatic policy, explicit web opt-in and reset',()=>{
  const start=panel({mode:'persistent'});
  assert.equal(start.ctrl('dsh-reasoning').value,'low');
  assert.equal(start.ctrl('允许联网').checked,false);
  const custom=panel(initial());
  for(const label of ['文件系统','终端','技能','MCP 服务','智能体'])assert.ok(custom.ctrl(label));
  assert.doesNotMatch(JSON.stringify(custom.tree),/本机 EDA|PowerShell/);
  assert.equal(custom.ctrl('沙箱模式').value,'read-only');
  assert.ok(custom.ctrl('写入文件').disabled);
  const writable=selectRadio(custom,'沙箱模式','workspace-write');
  assert.ok(writable.permissions.allow.includes('write'));
  assert.ok(!writable.permissions.allow.includes('pwsh'));
  assert.ok(panel(writable).ctrl('额外授权目录'));
  assert.equal(writable.permissions.approval,'never');
  assert.equal(custom.ctrl('执行审批'),undefined);
  assert.ok(custom.ctrl('自动执行 · 超出权限时拒绝'));
  const saved=panel({...writable,effort:'high',allowWeb:true});
  assert.equal(saved.ctrl('dsh-reasoning').value,'high');
  saved.ctrl('恢复默认值').onClick();
  assert.deepEqual(saved.result(),{mode:'persistent'});
  assert.equal(panel(saved.result()).ctrl('dsh-reasoning').value,'low');
  assert.equal(panel(saved.result()).ctrl('允许联网').checked,false);
});
test('legacy grants are preserved on migration, read-only editor cannot grant',()=>{
  const old={profile:'coze-custom',permissions:{write:true,terminal:false,eda:false}};
  assert.equal(panel(old).ctrl('沙箱模式').value,'workspace-write');
  const next=selectRadio(panel(old),'沙箱模式','danger-full-access');
  assert.equal(next.permissions.approval,'never');
  assert.ok(!next.permissions.nativeRun&&!next.permissions.allow.includes('pwsh'));
  assert.ok(panel(next,true).ctrl('沙箱模式').disabled);
  assert.equal(selectRadio(panel(next,true),'沙箱模式','danger-full-access'),undefined);
});
test('MCP grants are per tool, local runtime and approved scripts are separate',()=>{
  let opts=selectRadio(panel(initial()),'沙箱模式','workspace-write');
  function toggle(section,label,value){
    const view=panel(opts,false,section);
    const ctrl=view.ctrl(label);
    assert.ok(ctrl&&!ctrl.disabled,label);
    ctrl.onChange(ctrl.type==='checkbox'?{target:{checked:value}}:value);
    opts=view.result();
  }
  toggle('mcp','docs',true);
  assert.deepEqual(opts.permissions.mcp.docs,[]);
  toggle('mcp','docs · lookup',true);
  toggle('skills','本机运行',true);
  assert.deepEqual(opts.permissions.mcp,{docs:['lookup'],chipflow_eda:['run_eda']});
  assert.ok(opts.permissions.nativeRun&&!opts.permissions.skillScripts);
  toggle('skills','脚本执行',true);
  toggle('skills','技能加载',false);
  assert.deepEqual(opts.permissions.mcp,{docs:['lookup']});
  assert.ok(!opts.permissions.nativeRun&&!opts.permissions.skillScripts);
  toggle('agent','子智能体',true);
  toggle('agent','并行任务',true);
  toggle('agent','后台任务',true);
  toggle('shell','PowerShell 终端',true);
  toggle('shell','超时后转入后台',true);
  assert.ok(opts.permissions.allow.includes('workflow')&&opts.permissions.promoteOnTimeout);
  toggle('agent','子智能体',false);
  assert.ok(!opts.permissions.allow.includes('workflow'));
  const blocked={...opts,allowWeb:true,permissions:{...opts.permissions,disableTools:true,approval:'ask'}};
  assert.ok(blocked.permissions.disableTools);
  assert.ok(!panel(blocked).ctrl('允许联网').checked&&panel(blocked).ctrl('允许联网').disabled);
  assert.ok(panel(blocked,false,'shell').ctrl('PowerShell 终端').disabled);
  const disabled=panel(blocked);
  disabled.ctrl('恢复原工具权限').onClick();
  const restored=disabled.result();
  assert.equal(restored.permissions.approval,'never');
  assert.ok(!restored.permissions.disableTools&&restored.allowWeb);
  assert.deepEqual(restored.permissions.mcp,{docs:['lookup']});
});
test('extra directory validation rejects ambiguous Windows paths',()=>{
  const parse=vm.runInNewContext(access+'\ndshDirectory;');
  assert.equal(parse('D:/Reports/',[]).path,'D:\\Reports');
  assert.ok(parse('D:/Reports',['d:\\reports']).error);
  for(const p of ['C:\\','D:\\..\\Data','D:\\NUL','//pc/share','~/docs','D:\\data:stream'])assert.ok(parse(p,[]).error);
});
