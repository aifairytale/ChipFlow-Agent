// Run the two patched Coze 0.5.1 modules with a fake network and a persistent
// cache. The cache key, response conversion and service methods are production code.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const window = new EventTarget(), self = {};
vm.runInNewContext(readFileSync(0,'utf8')+'\nwindow.ChipFlowLibrary={ModelSync,notifyModelsChanged};',
  {self,window,Event});
const {ModelSync,notifyModelsChanged} = window.ChipFlowLibrary;
const modules = Object.assign({},...self.webpackChunk_coze_studio_app.map(chunk=>chunk[1]));
const tick = ()=>new Promise(resolve=>setImmediate(resolve));
let rows=[], offline=false, requests=0;
class QueryClient {
  cache = new Map();
  async fetchQuery({queryKey,queryFn}){
    const key=JSON.stringify(queryKey);
    if(!this.cache.has(key))this.cache.set(key,await queryFn());
    return this.cache.get(key);
  }
}
function asyncGenerator(fn){
  return async(...args)=>{
    const it=fn(...args);
    let step=it.next();
    while(!step.done){
      let next;
      try{next=await step.value}catch(e){step=it.throw(e);continue}
      step=it.next(next);
    }
    return step.value;
  };
}
const deps={
  825955:{_:asyncGenerator},130001:{gn:(_,target)=>target,w6:()=>{}},
  771531:{f:()=>{}},435946:{b:()=>{}},686436:{},497744:{},
  178621:{S:QueryClient},450562:{SMH:'response_format',B5l:{JSON:2,Text:0,Markdown:1},Tbq(){}},
  297158:{kg:{error(){}}},336205:{o:{t:key=>key}},286518:{},
  382534:{nA:{async GetTypeList(){
    requests++;
    if(offline)throw Error('offline');
    return {data:{model_list:structuredClone(rows)}};
  }}}
};
function load(id){
  if(!deps[id]){
    assert.ok([286993,503655].includes(Number(id)),'unexpected dependency '+id);
    const exports={};
    modules[id]({},exports,load);
    deps[id]=exports;
  }
  return deps[id];
}
load.d=(obj,fields)=>{
  for(const [key,get] of Object.entries(fields))Object.defineProperty(obj,key,{get});
};
async function check(){
  const Service=load(286993).w;
  const service=new Service(), context={};
  service.globalState={spaceId:'test-space',info:{workflow_id:'test',schema_json:'{"nodes":[]}'}};
  await ModelSync.load(service,context);
  const updates=[];
  const dispose=ModelSync.subscribe(service,list=>updates.push(list));
  assert.equal(context.models.length,0);
  rows=[{name:'New model',model_type:27,model_icon:'vendor.svg',model_params:[],
    model_ability:{function_call:true,image_understanding:true}}];
  notifyModelsChanged();
  await tick();
  assert.equal(requests,2,'a save must bypass a still-fresh query');
  assert.equal(service.getModels(),context.models);
  assert.equal(updates.at(-1),context.models);
  assert.equal(service.isFunctionCallModel(27),true);
  assert.equal(service.getModelAbility(27).image_understanding,true);
  assert.equal(service.getModelByType(27).model_icon,'vendor.svg');
  assert.ok(service.getModelByType(27).model_params.some(p=>p.name==='response_format'));
  offline=true;
  notifyModelsChanged();
  await tick();
  assert.equal(service.getModels().length,1,'transient failure erased the current selection');
  offline=false;
  rows=[];
  window.dispatchEvent(new Event('online'));
  await tick();
  assert.equal(service.getModels().length,0);
  assert.equal(updates.at(-1).length,0);
  assert.equal(requests,4);
  dispose();
  console.log('native workflow model refresh OK');
}
check().catch(error=>{console.error(error);process.exitCode=1});
