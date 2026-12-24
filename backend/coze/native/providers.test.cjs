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
  const api=vm.runInNewContext(source+'\n;({credentialLight,providerDefaults,providerName,providerDefaultURL})',{window:{},fetch});
  return {api,provider,requests,now};
}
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
