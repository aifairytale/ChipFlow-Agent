// Read-only catalog lookup. All user strings are data sent via __CLI__.args.
const cli = require('../../upstream/easyeda/easyeda-eprj3-skill/scripts/lib/cli');
const fs = require('node:fs');
const queries = JSON.parse(fs.readFileSync(0, 'utf8'));
if (!Array.isArray(queries) || queries.length > 32 ||
    !queries.every(s=>typeof s==='string' && s.length<=70 && s.trim())) throw Error('bad queries');
const {bin,version} = cli.requireCli();
const session = cli.openProject(bin,null);
try {
 const data = cli.invoke(bin,session,`
 const sys=await eda.lib_LibrariesList.getSystemLibraryUuid();
 await eda.lib_LibrariesList.getAllLibrariesList();
 try {await eda.lib_Device.searchByProperties({supplierId:'C7950'},sys,undefined,undefined,1,1)}catch{}
 const answers=[];
 for(const keyword of __CLI__.args.queries){
   let found=[], failed=true;
   for(let i=0;i<3;i++){
     try{
       found=/^C[0-9]+$/.test(keyword)?
         await eda.lib_Device.searchByProperties({supplierId:keyword},sys,undefined,undefined,12,1):
         await eda.lib_Device.search(keyword,sys,undefined,undefined,12,1);
       failed=false;
       break;
     }catch{await new Promise(resolve=>setTimeout(resolve,400))}
   }
   const rows=(found||[]).map(d=>({
     code:d.otherProperty?.['Supplier Part']||d.supplierId||'',
     model:d.otherProperty?.['Manufacturer Part']||d.manufacturerId||d.name,
     package:d.footprintName||d.footprint?.name||'',
     uuid:d.uuid,
     name:d.name
   })).filter(x=>/^C[0-9]+$/.test(x.code));
   answers.push({keyword,rows,failed});
 }
 return answers;
 `,{args:{queries},timeout:105000});
 process.stdout.write(JSON.stringify({version,data}));
}finally{cli.closeSession(bin,session)}
