// Called inside the Coze Studio 0.5.1 node registry bundle.
// Dependencies are supplied by the version-checked installer.
function createExternalAgent({ React, jsx, Field, settingsUI, useWorkflow, Block, formats, outputTip, Form, Tools, SkillField, Inputs, Vision, Prompt, llm, useForm, Outputs, useReadonly,
  stringType, nanoid, effects, meta, trigger }) {
  const inputPath = '$$input_decorator$$.inputParameters';
  const resourcePath = 'inputs.externalAgentId';

  const settingsPath='inputs.externalAgentSettings';
  const historyKey='session_history';
  function withHistory(outputs,settings,previous){
    if(!settings?.exportHistory)return outputs;
    const extra=previous?.find(v=>v.name===historyKey)||{key:nanoid(),name:historyKey,type:stringType};
    return [...outputs.filter(v=>v.name!==historyKey),extra];
  }
  function SessionField({field}){
    const readonly=useReadonly(), form=useForm(),workflowId=useWorkflow().workflowId;
    const settings=field.value||{};
    const [warning,setWarning]=React.useState('');
    function update(next){
      setWarning('');
      if(!!next.exportHistory!==!!settings.exportHistory){
        const outputs=form.getValueIn('outputs')||[];
        if(next.exportHistory&&outputs.some(v=>v.name===historyKey)){
          setWarning('已有同名输出，请先重命名 session_history');return;
        }
        const regular=outputs.filter(v=>v.name!==historyKey);
        form.setValueIn('outputs',withHistory(regular,next,outputs));
      }
      field.onChange(next);
    }
    return jsx(React.Fragment,{children:[
      jsx(settingsUI().Session,{settings,readonly,onChange:update,Block,
        workflowId,agentId:form.getValueIn(resourcePath),inputs:form.getValueIn(inputPath)||[]}),
      warning&&jsx('small',{className:'coz-fg-hglt-red',children:warning})
    ]});
  }
  function Picker({ field, setRuntime }) {
    const form=useForm();
    const readonly = useReadonly();
    const [rows, setRows] = React.useState([]);
    const [hint, setHint] = React.useState('正在读取资源库…');
    const space = location.pathname.match(/\/space\/(\d+)/)?.[1] || new URLSearchParams(location.search).get('space_id');
    React.useEffect(() => {
      const controller = new AbortController();
      fetch('/api/chipflow/external_agents', {
        method: 'POST', signal: controller.signal,
        headers: {'Content-Type': 'application/json', 'X-ChipFlow': 'A2A'},
        body: JSON.stringify({ space, op: 'list' }),
      }).then(r => r.json()).then(({data}) => {
        if (!Array.isArray(data)) throw Error();
        setRows(data);
        setHint(data.length ? '' : '请先在资源库注册外部 Agent');
      }).catch(() => {
        if (!controller.signal.aborted) setHint('资源加载失败，请检查登录状态');
      });
      return () => controller.abort();
    }, [space,field.value]);
    const selected = rows.find(row=>row.id===field.value);
    React.useEffect(()=>setRuntime(selected?.runtime||''),[selected?.runtime,setRuntime]);
    const change = async()=>{
      const row=await window.ChipFlowLibrary.chooseAgent(space,field.value);
      if(row){
        setRows([{id:row.res_id,name:row.name,description:row.desc,icon:row.icon,runtime:row.runtime}]);
        setHint('');
        if(row.res_id!==field.value){
          const next={...form.getValueIn(settingsPath)};
          for(const key of ['preset','model','effort','profile','allowWeb','permissions','systemPrompt'])delete next[key];
          form.setValueIn('$$prompt_decorator$$.systemPrompt','');
          form.setValueIn(settingsPath,next);
        }
        field.onChange(row.res_id);
        window.dispatchEvent(new Event("cf-agent-update"));
      }
    };
    return jsx('div',{style:{padding:'14px 16px'},children:[
      jsx('div',{style:{display:'flex',alignItems:'center',gap:10},children:[
        jsx('img',{src:window.ChipFlowLibrary.iconFor(selected),alt:'',width:32,height:32}),
        jsx('div',{style:{minWidth:0,flex:1},children:[
          jsx('strong',{style:{fontSize:14,overflowWrap:'anywhere'},children:selected?.name||'外部 Agent'}),
          jsx(Field,{name:settingsPath,children:({field:options})=>jsx('div',{className:'coz-fg-secondary',style:{fontSize:12},children:
            selected?.runtime==='dsh'?'A2A 1.0 · '+({'coze-mini':'精简','coze-standard':'标准','coze-full':'完全权限','coze-custom':'自定义'}[options.value?.profile]||'精简')+' · '+({off:'直觉',low:'低',high:'中',max:'高'}[options.value?.effort]||'低')+(options.value?.permissions?.disableTools?' · 工具已停用':options.value?.allowWeb?' · 联网':''):'A2A 1.0'})}),
        ]}),
        selected&&jsx(Field,{name:settingsPath,deps:['skillIds'],children:({field:options})=>jsx(settingsUI().Button,{
          agent:selected,settings:options.value||{},onChange:options.onChange,readonly,hasSkills:!!form.getValueIn('skillIds')?.length})}),
        !readonly&&jsx('button',{type:'button',className:'semi-button semi-button-light semi-button-size-small',
          onClick:change,children:field.value?'更换':'选择资源'}),
      ]}),
      jsx('div',{style:{marginTop:8,color:'#74798b',lineHeight:1.6,overflowWrap:'anywhere',fontSize:12},
        children:hint||selected?.description||(!selected?(field.value?'资源不可用，请重新选择':'请选择资源库中的 Agent'):'')}),
    ]});
  }
  const modes={text:formats.Text,markdown:formats.Markdown,json:formats.JSON};
  function OutputSettings(){
    const form=useForm();
    return jsx(Field,{name:'outputs',deps:['model','settingOnError',settingsPath],children:({field,fieldState})=>{
      const s=form.getValueIn(settingsPath);
      const visible=s?.exportHistory?field.value?.filter(v=>v.name!==historyKey):field.value;
      return jsx(Outputs,{id:'llm-node-output',value:visible,onChange:next=>{
          if(s?.exportHistory&&next.some(v=>v.name===historyKey))return;
          field.onChange(withHistory(next,s,field.value))
        },
        withDescription:true,showResponseFormat:true,titleTooltip:outputTip,
        needErrorBody:form.getValueIn('settingOnError.settingOnErrorIsOpen'),disabledTypes:[],errors:fieldState?.errors});}});
  }
  function AgentForm() {
    const [runtime,setRuntime]=React.useState('');
    return jsx(Form, {children:[
      jsx(Field,{name:resourcePath,children:({field})=>jsx(Picker,{field,setRuntime})}),
      jsx(Field,{name:settingsPath,deps:[resourcePath,inputPath],children:({field})=>jsx(SessionField,{field})}),
      jsx(Field,{name:'fcParam',children:({field})=>jsx(Tools,{...field,external:true})}),
      jsx('small',{className:'coz-fg-secondary',children:'外部 Agent 可请求执行所选工具并读取结果。支持工具插件和工作流。'}),
      jsx(SkillField,{}),jsx(Inputs,{}),
      jsx(Vision,{external:true}),
      runtime==='dsh'&&jsx(Field,{name:'$$prompt_decorator$$.systemPrompt',deps:[inputPath],defaultValue:'',
        children:({field,fieldState})=>jsx(Prompt,{field,fieldState,cfSystem:true})},'dsh-system'),
      jsx(Field,{name:'$$prompt_decorator$$.prompt',deps:[inputPath,'model'],defaultValue:'',
        children:({field,fieldState})=>jsx(Prompt,{field,fieldState})}),
      jsx(OutputSettings,{}),
    ]});
  }
  return {
    type:'905',
    meta:{...meta,inputParametersPath:llm.meta.inputParametersPath,test:{generateFormInputProperties:llm.meta.test.generateFormInputProperties},nodeDTOType:'905',style:{width:420}},
    formMeta:{
      render:()=>jsx(AgentForm,{}),validateTrigger:trigger,effect:effects,
      validate:{
        nodeMeta:llm.formMeta.validate.nodeMeta,
        ...Object.fromEntries(Object.entries(llm.formMeta.validate).filter(([k])=>k.startsWith(inputPath+'.'))),
        outputs:({value})=>{
        if(!value?.length)return '请至少设置一个输出变量';
        if(value.some(v=>!/^[A-Za-z_][A-Za-z0-9_]*$/.test(v.name||'')))return '请填写有效的输出变量名';
        if(new Set(value.map(v=>v.name)).size!==value.length)return '输出变量名不能重复';
      },[resourcePath]:({value})=>/^[a-f0-9]{32}$/.test(value||'')?undefined:'请选择外部 Agent'},
      formatOnInit(value){
        const inputs=value?.inputs||{};
        const settings={...inputs.externalAgentSettings};
        const systemPrompt=settings.systemPrompt||'';
        delete settings.systemPrompt;
        if(['coze-read','coze-extract'].includes(settings.profile))settings.profile='coze-mini';
        if(['coze-eda','coze-edit'].includes(settings.profile)){
          settings.permissions={write:true,terminal:settings.profile==='coze-edit',eda:settings.profile==='coze-eda'};
          settings.profile='coze-custom';
        }
        if(settings.profile==='coze-custom'&&settings.permissions?.approval==='ask'){
          settings.permissions={...settings.permissions,approval:'never'};
        }
        const format=inputs.externalAgentFormat;
        const legacy=!format||format==='legacy';
        const outputs=value?.outputs||[];
        const images=inputs.externalAgentImages||[];
        let params=(inputs.inputParameters||[]).map(v=>images.includes(v.name)?
          {...v,input:{...v.input,rawMeta:{...v.input?.rawMeta,isVision:true}}}:v);
        let prompt=inputs.externalAgentPrompt??'';
        if(inputs.externalAgentPrompt==null){
          const old=params.find(v=>v.name==='task');
          const arg=old?.input;
          const content=arg?.value?.content??arg?.content;
          if(old&&typeof content==='string'&&!arg?.rawMeta?.isVision){
            prompt=content;
            params=params.filter(v=>v!==old);
          }else if(old&&arg&&content!=null)prompt='{{task}}';
          else if(old&&!content)params=params.filter(v=>v!==old);
          const rest=params.filter(v=>v!==old&&v.name);
          if(rest.length)prompt+=[prompt?'\n':'',rest.map(v=>v.name+': {{'+v.name+'}}').join('\n')].join('');
        }
        return {...value,fcParam:inputs.fcParam,skillIds:inputs.skillIds||[],$$prompt_decorator$$:{prompt,systemPrompt},$$input_decorator$$:{inputParameters:params},batchMode:'single',
          settingOnError:inputs.settingOnError||{processType:1,timeoutMs:1230000,retryTimes:0},
          model:{responseFormat:modes[format]??formats.Text},inputs:{...inputs,externalAgentId:inputs.externalAgentId||'',
          inputParameters:undefined,externalAgentSettings:settings},
          outputs:withHistory(!legacy&&outputs.length?outputs:[
            outputs.find(v=>v.name==='text')||{key:nanoid(),name:'text',type:stringType}
          ],inputs.externalAgentSettings,outputs)};
      },
      formatOnSubmit(value){
        const {model,skillIds,fcParam,$$prompt_decorator$$,$$input_decorator$$,settingOnError,batchMode,...data}=value;
        const {externalAgentId}=data.inputs;
        const externalAgentSettings={...data.inputs.externalAgentSettings};
        if($$prompt_decorator$$.systemPrompt)externalAgentSettings.systemPrompt=$$prompt_decorator$$.systemPrompt;
        data.outputs=withHistory(data.outputs||[],externalAgentSettings,data.outputs);
        const inputParameters=$$input_decorator$$.inputParameters;
        const externalAgentImages=inputParameters.filter(v=>v.input?.rawMeta?.isVision).map(v=>v.name);
        const externalAgentFormat=Object.keys(modes).find(k=>modes[k]===model?.responseFormat)||'text';
        return {...data,inputs:{skillIds,fcParam,externalAgentId,externalAgentSettings,inputParameters,externalAgentFormat,
          externalAgentPrompt:$$prompt_decorator$$.prompt,externalAgentImages,settingOnError}};
      },
    },
  };
}
