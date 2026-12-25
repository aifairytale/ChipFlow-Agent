// Native admin model rows remain responsible for deletion and driver-specific options.
// Compatible suppliers use the same credential and model picker as the resource library.
const driverNames={1:'GPT',2:'SEED',3:'Claude',11:'Gemini',15:'QWen',19:'DeekSeek',20:'Llama'};
function supplierFor(provider){
  if(provider.model_class!==1)return;
  return compatibleProviders.find(v=>v.name===provider.name?.zh_cn);
}
function icon(provider){
  const extra=supplierFor(provider);
  return extra?providerIcon({Class:'GPT',Endpoint:extra.endpoint}):provider.icon_url||provider.icon_uri||'';
}
function controls(provider,models){
  const extra=supplierFor(provider);
  const driver=driverNames[provider.model_class];
  if(!driver)return '';
  const id=String(models[0]?.id??'').replace(/\D/g,'');
  const attrs='data-driver="'+driver+'" data-supplier="'+(extra?.id||'')+'" data-model-id="'+id+'"';
  const config='<button class="cf-admin-config" '+attrs+' onclick="cfAdmin.configure(this)">'+(extra&&!models.length?'添加 API 密钥':'配置供应商')+'</button>';
  if(!extra||!models.length)return config;
  return config+'<button class="cf-admin-config" '+attrs+' onclick="cfAdmin.configure(this,true)">'+t('model.actions.add')+'</button>';
}
async function configure(button,addModel){
  const {driver,supplier,modelId}=button.dataset;
  button.disabled=true;
  try{
    const rows=(await providerRequest()).filter(p=>p.Class===driver);
    const target=rows.find(p=>modelId&&p.Models.some(m=>m.id===modelId))
      ||rows.find(p=>supplier?vendorID(p)===supplier:driver!=='GPT'||vendorID(p)==='openai');
    if(!target)throw Error('暂时无法读取此供应商，请刷新重试。');
    const reload=()=>{if(location.hash==='#model-management')loadModelManagementPage()};
    await openProviders(reload,target,!currentKey(target)?'add':addModel?'model':true);
  }catch(error){alert(error.message)}finally{button.disabled=false}
}
function escape(value){
  const div=document.createElement('div');
  div.textContent=String(value);
  return div.innerHTML.replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}
return {controls,configure,icon,escape,supplierFor,notifyModelsChanged};
