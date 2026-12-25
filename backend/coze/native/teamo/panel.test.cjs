const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const gpt='gpt-6.3-astra',claude='claude-opus-5-6';
const el=(type,props,...children)=>({type,props:props||{},children});
const api=vm.runInNewContext(readFileSync(join(__dirname,'panel.js'),'utf8')+
  '\n;({teamoProfile,TeamoSettings})',{a:{createElement:el},v:{rs:'toggle',Rn:'number'},u:{Gu0:{Customize:'custom'}}});
function render(name,value={},readonly=false){
  const model={name,endpoint_name:'teamorouter/'+name};
  const changes=[],nodes=[];
  const visit=n=>{if(n?.type){nodes.push(n);n.children.forEach(visit)}};
  visit(api.TeamoSettings({model,profile:api.teamoProfile(model),value,readonly,onChange:v=>changes.push(v)}));
  const label=s=>nodes.find(n=>n.props['aria-label']===s);
  const text=s=>nodes.find(n=>n.children.includes(s));
  return {changes,label,text,nodes};
}
test('settings show only the protocol name',()=>{
  for(const [id,protocol] of [[gpt,'Responses'],[claude,'Messages']]){
    const ui=render(id);
    assert.ok(ui.text(protocol));
    assert.doesNotMatch(JSON.stringify(ui.nodes),/TeamoRouter/);
  }
});
test('the workflow transport marker is required, including for renamed models',()=>{
  assert.equal(api.teamoProfile({name:gpt}),undefined);
  assert.equal(api.teamoProfile({endpoint_name:'other/'+gpt}),undefined);
  const p=api.teamoProfile({name:'Renamed',endpoint_name:'teamorouter/'+gpt,model_quota:{token_resp:999,token_limit:8192}});
  assert.equal(p.name,gpt);
  assert.equal(p.limit,999);
  assert.equal(p.context,8192);
});
test('GPT only bills for fast mode after explicit opt-in, keeps output format and resets stale fields',()=>{
  const ui=render(gpt,{modelType:12,prompt:'test',temperature:0.5,topP:0.5,maxTokens:3210,flashOptions:'{}',responseFormat:2});
  assert.equal(ui.label('快速模式').props.checked,false);
  assert.ok(ui.text('JSON 结构化')&&ui.label('图片精度')&&ui.label('工具调用'));
  assert.equal(ui.label('最大回复长度').props.value,3210);
  ui.text('很高').props.onClick();
  let next=ui.changes[0];
  assert.equal(next.modelType,12);
  assert.equal(next.prompt,'test');
  assert.equal(next.responseFormat,2);
  for(const key of ['temperature','topP','flashOptions','maxTokens'])assert.ok(!(key in next));
  assert.deepEqual(JSON.parse(next.teamoOptions),{model:gpt,max_tokens:3210,effort:'xhigh'});
  const settings=render(gpt,next);
  settings.label('快速模式').props.onChange(true);
  next=settings.changes[0];
  assert.equal(JSON.parse(next.teamoOptions).fast,true);
  const reset=render(gpt,next);
  reset.text('恢复默认值').props.onClick();
  assert.deepEqual(JSON.parse(reset.changes[0].teamoOptions),{model:gpt,max_tokens:4096});
  const switched=render(claude,next);
  assert.equal(switched.label('快速模式'),undefined);
  assert.equal(switched.label('图片精度'),undefined);
  assert.equal(switched.label('提示缓存').props.checked,false);
  switched.label('提示缓存').props.onChange(true);
  assert.deepEqual(JSON.parse(switched.changes[0].teamoOptions),{model:claude,max_tokens:4096,cache:true});
});
test('Claude limits, tool mode and read-only state',()=>{
  const ui=render(claude,{responseFormat:1});
  assert.ok(ui.text('Markdown')&&ui.text('Base64'));
  const limit=ui.label('最大回复长度').props;
  limit.onChange(128001);
  limit.onChange(-5);
  assert.equal(ui.changes.length,0);
  limit.onChange(128000);
  assert.equal(JSON.parse(ui.changes[0].teamoOptions).max_tokens,128000);
  ui.text('逐个调用').props.onClick();
  assert.equal(JSON.parse(ui.changes[1].teamoOptions).serial,true);
  const locked=render(claude,{},true);
  assert.ok(locked.label('提示缓存').props.disabled);
  locked.text('最高').props.onClick();
  assert.equal(locked.changes.length,0);
});
test('legacy GPT models omit fast and reasoning controls',()=>{
  const ui=render('gpt-4o-mini');
  assert.equal(ui.label('快速模式'),undefined);
  assert.equal(ui.label('思考强度'),undefined);
});
