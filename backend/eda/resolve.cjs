// Only the official session helper talks to the installed lceda-pro client.
const fs = require('node:fs');
const api = require('../../upstream/easyeda/easyeda-eprj3-skill/scripts/lib/cli-lib');
const entries=JSON.parse(fs.readFileSync(0,'utf8'));
if (!Array.isArray(entries)||entries.length>40||!entries.every(v=>/^[A-Z0-9_]+$/.test(v.key)&&/^C\d{3,11}$/.test(v.lcsc))) throw Error('invalid lookup');
const reqs=entries.map(({key,lcsc})=>({key,lcsc}));
const rows=api.resolveDevices(reqs,{timeout:130000});
process.stdout.write(JSON.stringify(rows));
