// Exercises client-side checks without using a browser session or a provider account.
const test=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const vm=require('node:vm');
const read=file=>readFileSync(join(__dirname,file),'utf8');
const source=read('providers.js')
  .replace('/* cf-catalog */',read('model-catalog.json'))
  .replace('/* cf-compatible */',read('compatible-providers.json'));
const light=()=>({dataset:{},style:{},isConnected:true,setAttribute(){}});
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function syncFixture(){
  const window=new EventTarget(),stored=[];
  window.localStorage={setItem:(key,value)=>stored.push([key,value])};
  const {ModelSync,notifyModelsChanged,LLMLogo}=vm.runInNewContext(
    source+'\n;({ModelSync,notifyModelsChanged,LLMLogo})',{window,Event});
  return {window,stored,sync:ModelSync,save:notifyModelsChanged,LLMLogo};
}
test('all workflow subscribers receive a fresh native list, including across tabs',async()=>{
  const {window,stored,sync,save}=syncFixture(),ctx={};
  let calls=0;
  const service={async load(){this.rows=[{model_type:++calls,model_ability:{function_call:true}}]},getModels(){return this.rows}};
  await sync.load(service,ctx);
  const a=[],b=[];
  const off1=sync.subscribe(service,models=>a.push(models));
  const off2=sync.subscribe(service,models=>b.push(models));
  save();
  await tick();
  assert.equal(calls,2);
  assert.deepEqual(a,b);
  assert.equal(ctx.models,service.rows);
  assert.equal(a.at(-1)[0].model_type,2);
  assert.equal(a.at(-1)[0].model_ability.function_call,true);
  assert.equal(stored.length,1);
  assert.match(stored[0][1],/^[0-9.-]+$/);
  const storage=key=>window.dispatchEvent(Object.assign(new Event('storage'),{key}));
  storage('unrelated');
  assert.equal(calls,2);
  off1();
  storage(stored[0][0]);
  await tick();
  assert.equal(calls,3);
  assert.equal(a.length,2);
  assert.equal(b.length,3);
  assert.equal(stored.length,1,'storage events must not bounce between tabs');
  off2();
  save();
  assert.equal(calls,3);
  const off3=sync.subscribe(service,models=>a.push(models));
  await tick();
  assert.equal(a.at(-1)[0].model_type,4,'reopening after an edit reloads a dormant service');
  off3();
});
test('rapid saves coalesce, ignoring superseded data and retaining the last good state on failure',async()=>{
  const {sync,save,window}=syncFixture(),ctx={},pending=[],updates=[];
  const service={rows:['old'],getModels(){return this.rows},
    async load(reload){if(reload)this.rows=await new Promise((resolve,reject)=>pending.push({resolve,reject}))}};
  await sync.load(service,ctx);
  const dispose=sync.subscribe(service,rows=>updates.push(rows));
  save();save();save();
  assert.equal(pending.length,1);
  pending.shift().resolve(['outdated']);
  await tick();
  assert.deepEqual(updates,[['old']]);
  assert.equal(pending.length,1);
  pending.shift().resolve(['current']);
  await tick();
  assert.deepEqual(updates,[['old'],['current']]);
  save();
  pending.shift().reject(new Error('offline'));
  await tick();
  assert.deepEqual(ctx.models,['current']);
  window.dispatchEvent(new Event('online'));
  sync.refreshPending();
  assert.equal(pending.length,1,'reconnecting and reopening share one retry');
  pending.shift().resolve([]);
  await tick();
  assert.deepEqual(ctx.models,[]);
  assert.deepEqual(updates.at(-1),[]);
  sync.refreshPending();
  assert.equal(pending.length,0,'opening a current list does not refetch');
  dispose();
});
test('LLM headers follow the model type, falling back to Coze for missing or broken icons',()=>{
  const {LLMLogo}=syncFixture(),fallback={native:true};
  let failed='';
  let disposed=0;
  const listen=()=>({dispose:()=>disposed++});
  const React={createElement:(tag,props)=>({tag,...props}),useState:()=>[failed,value=>failed=value],
    useCallback:fn=>fn,useSyncExternalStore:(subscribe,get)=>{const stop=subscribe(()=>{});stop();return get()}};
  const models=[{model_type:1,model_icon:'logo-a'},{model_type:2,model_icon:'logo-b'},{model_type:3}];
  const header=modelType=>LLMLogo({React,fallback,form:{onDataChange:listen,formModel:{
    onInitialized:listen,getFormItemValueByPath:path=>{assert.equal(path,'/');return {model:{modelType}}}
  }},useModels:()=>({models})});
  assert.equal(header(undefined),fallback);
  assert.equal(disposed,2);
  assert.equal(header(99),fallback);
  assert.equal(header(3),fallback);
  assert.equal(header('1').src,'logo-a');
  header(1).onError();
  assert.equal(header(1),fallback);
  assert.equal(header(2).src,'logo-b');
});
function setup(){
  const now=Math.floor(Date.now()/1000);
  const provider={Class:'DeekSeek',Endpoint:'https://example.invalid',Keys:{a:'Primary',b:'Alternate'},
    Models:[{model:'disabled',enabled:false,key:'a'},{model:'enabled',enabled:true,key:'a'}],Verified:{},NextCheck:{}};
  const requests=[];
  const fetch=async(url,params)=>{
    assert.equal(url,'/api/chipflow/providers');
    const body=JSON.parse(params.body);
    if(body.Action==='test'){
      requests.push(body);
      provider.NextCheck[body.Select]=now+(body.Select==='a'?43200:300);
      if(body.Select==='b')return {ok:false,status:400,json:async()=>({error:'拒绝连接'})};
      provider.Verified[body.Select]=now;
    }
    return {ok:true,json:async()=>({data:[provider]})};
  };
  const api=vm.runInNewContext(source+'\n;({credentialLight,providerDefaults,providerName,providerDefaultURL,modelTags,selectedModels,currentKey,selectedCredential})',{window:{},fetch,TextEncoder});
  return {api,provider,requests,now};
}
test('protocol chips omit the gateway and follow the selected credential',()=>{
  const {api}=setup();
  const url='https://api.teamorouter.com';
  const p={Class:'GPT',URLs:{a:url+'/v1'},Models:[{key:'a',model:'gpt-6.3-astra'}]};
  const claude={Class:'Claude',URLs:{a:url},Models:[{model:'claude-opus-5-6',key:'a'}]};
  assert.ok(api.modelTags(claude,'claude-opus-5-6').includes('Messages'));
  const tags=api.modelTags(p,'gpt-6.3-astra');
  assert.ok(tags.includes('工具调用')&&tags.includes('结构化输出')&&tags.includes('Responses'));
  assert.doesNotMatch(source,/TeamoRouter · |使用 TeamoRouter 时填/);
  assert.doesNotMatch(tags.join(' '),/音频/);
  p.URLs.a='https://api.openai.com/v1';
  assert.doesNotMatch(api.modelTags(p,'gpt-6.3-astra').join(' '),/Responses/);
});
test('initial model choices can be deselected, replaced or extended without duplicates',()=>{
  const {api}=setup();
  for(const [Class,first] of [['Claude','claude-opus-5-6'],['GPT','gpt-6.3-astra']]){
    const defaults=api.providerDefaults({Class});
    assert.equal(defaults.length,5);
    assert.equal(defaults[0],first);
    assert.equal(api.selectedModels(defaults,'new-id').length,6);
    assert.deepEqual([...api.selectedModels([first],first+', other，extra')],[first,'other','extra']);
  }
  assert.deepEqual([...api.selectedModels([],'custom')],['custom']);
  assert.throws(()=>api.selectedModels([],''),/勾选/);
  assert.throws(()=>api.selectedModels([],'bad name'),/空白/);
  assert.throws(()=>api.selectedModels([],'a'.repeat(129)),/128/);
  assert.equal(api.currentKey({Models:[],Current:'retained'}),'retained');
  const check=api.selectedCredential((tag,props,...children)=>({tag,props,children}));
  assert.equal(check.props.fill,'none');
  assert.equal(check.children.length,1);
  assert.match(check.children[0].props.stroke,/#5149ef/);
});
test('one enabled-model probe across simultaneous status mounts',async()=>{
  const {api,provider,requests}=setup();
  const a=light(),b=light();
  api.credentialLight(a,structuredClone(provider),'a',true);
  api.credentialLight(b,provider,'a',true);
  assert.equal(a.dataset.state,'loading');
  await tick();
  assert.equal(a.dataset.state,'ok');
  assert.equal(b.dataset.state,'ok');
  assert.equal(requests.length,1);
  assert.equal(requests[0].Auto,true);
  assert.deepEqual(requests[0].Names,['enabled']);
  assert.equal(requests[0].Select,'a');
  api.credentialLight(a,structuredClone(provider),'a',true);
  assert.equal(requests.length,1);
});
test('an old check cannot turn a different key green',async()=>{
  const {api,provider,requests}=setup();
  const node=light();
  api.credentialLight(node,provider,'b',false);
  assert.equal(node.dataset.state,'idle');
  assert.equal(requests.length,0);
  api.credentialLight(node,provider,'a',true);
  api.credentialLight(node,provider,'b',true);
  await tick();
  assert.equal(node.dataset.state,'failed');
  assert.equal(node.title,'拒绝连接');
  assert.equal(requests.length,2);
  api.credentialLight(node,structuredClone(provider),'b',true);
  assert.equal(node.dataset.state,'failed');
  assert.equal(requests.length,2);
});
test('disabled model sets do not trigger automatic requests',()=>{
  const {api,provider,requests}=setup();
  provider.Models=provider.Models.slice(0,1);
  const node=light();
  api.credentialLight(node,provider,'a',true);
  assert.equal(node.dataset.state,'idle');
  assert.equal(requests.length,0);
});
test('admin and library use the same supplier identity and preset catalog',()=>{
  const {api}=setup();
  for(const vendor of JSON.parse(read('compatible-providers.json'))){
    const p={Class:'GPT',Endpoint:vendor.endpoint};
    assert.equal(api.providerName(p),vendor.name);
    assert.equal(api.providerDefaultURL(p),vendor.endpoint);
    assert.equal(api.providerDefaultURL({...p,Endpoint:vendor.endpoint+'/'}),vendor.endpoint);
    const ids=api.providerDefaults(p);
    assert.ok(ids.length>0&&ids.length<=5);
  }
});
