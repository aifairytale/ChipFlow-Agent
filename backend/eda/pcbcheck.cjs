// Operate only on the candidate generated in this worker's private directory.
const fs = require('node:fs');
const path = require('node:path');
const cli = require('../../upstream/easyeda/easyeda-eprj3-skill/scripts/lib/cli');
const layers = Number(process.argv[2]);
const badge = process.argv[3] === 'badge';
if (![2, 4].includes(layers)) throw Error('Unsupported layer count');
const {bin, version} = cli.requireCli();
const project = path.resolve('easyeda');
const session = cli.openProject(bin, project);
try {
  const result = cli.invoke(bin, session, `
    const sleep = ms => new Promise(r => setTimeout(r,ms));
    let boards;
    for (let i=0;i<40;i++) {
      boards=await eda.dmt_Pcb.getAllPcbsInfo();
      if (boards && boards.length) break;
      await sleep(500);
    }
    if (!boards || boards.length!==1) throw Error('Expected one candidate PCB');
    await eda.dmt_EditorControl.openDocument(boards[0].uuid);
    await sleep(1100);
    const api = eda.pcb_Layer;
    const copper = async () => (await api.getAllLayers())
        .filter(l=>[1,2,15,16].includes(l.id)).map(l=>({id:l.id,name:l.name,enabled:l.layerStatus !== 0}));
    const before = await copper();
    const count = __CLI__.args.layers;
    if (before.filter(l=>l.enabled).length!==count) {
      await api.setTheNumberOfCopperLayers(count);
    }
    if (count===4 && __CLI__.args.badge) {
      await api.modifyLayer(15,{name:'In1 GND'});
      await api.modifyLayer(16,{name:'In2 5V'});
    }
    const schs=await eda.dmt_Schematic.getAllSchematicsInfo();
    if(schs.length!==1) throw Error('Cannot identify schematic');
    const synced=await eda.pcb_Document.importChanges(schs[0].uuid,true);
    await sleep(1000);
    const saved = await eda.pcb_Document.save();
    const after = await copper();
    let result = null;
    try {
      result = await eda.pcb_Drc.checkDetailed({includeGroups:true});
    } catch (e) {
      result = {state:'incomplete',reason:String(e).slice(0,180)};
    }
    return {before,after,synced,saved,result};
    `, {args:{layers,badge}, timeout:145000});
  const file=path.join(project,'pcb','PCB1.epcb2');
  const doc=fs.readFileSync(file,'utf8').split(/\r?\n/);
  const start=doc.findIndex(line=>line.includes('\"type\":\"DOCHEAD\"')&&line.includes('\"docType\":\"PCB\"'));
  if (start<0) throw Error('No PCB document');
  const next=doc.findIndex((line,i)=>i>start&&line.includes('\"type\":\"DOCHEAD\"'));
  const records=doc.slice(start,next<0?doc.length:next);
  const persisted=records
      .filter(line=>line.startsWith('{"type":"LAYER",')).map(line=>{
        const [head,data]=line.split('||');
        const layer=JSON.parse(data.replace(/\|$/,''));
        return {id:JSON.parse(JSON.parse(head).id)[1],name:layer.layerName,enabled:layer.use};
      }).filter(l=>l.enabled && (l.id===1 || l.id===2 || (l.id>=15 && l.id<=44)));
  const footprints=records.filter(line=>line.startsWith('{"type":"COMPONENT",')).length;
  process.stdout.write(JSON.stringify({version,...result,persisted,footprints}));
} finally {
  cli.closeSession(bin,session);
}
