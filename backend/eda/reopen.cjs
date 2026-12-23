// Read back the fresh ZIP extraction. No client operation on the original candidate.
const fs = require('node:fs');
const path = require('node:path');
const cli = require('../../upstream/easyeda/easyeda-eprj3-skill/scripts/lib/cli');
const design = JSON.parse(fs.readFileSync('design.json', 'utf8'));
const {bin, version} = cli.requireCli();
const session = cli.openProject(bin, path.resolve('easyeda'));

try {
  const actual = cli.invoke(bin, session, `
    const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
    let boards, pages;
    // On 4.1.126 project readiness can precede the document list.
    for (let i = 0; i < 40; i++) {
      boards = await eda.dmt_Pcb.getAllPcbsInfo();
      pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
      if (!pages?.length) {
        const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
        pages = (schematics || []).flatMap(s => s.page || []);
      }
      if (boards?.length === 1 && pages?.length === __CLI__.args.count) break;
      await delay(500);
    }
    if (boards?.length !== 1 || pages?.length !== __CLI__.args.count)
      throw Error('Missing board or schematic pages');
    await eda.dmt_EditorControl.openDocument(boards[0].uuid);
    let parts = [];
    for (let i = 0; i < 30; i++) {
      await delay(500);
      parts = await eda.pcb_PrimitiveComponent.getAll();
      if (parts?.length === __CLI__.args.parts) break;
    }
    const copper = (await eda.pcb_Layer.getAllLayers()).filter(
      l => (l.id === 1 || l.id === 2 || (l.id >= 15 && l.id <= 44)) && l.layerStatus !== 0
    );
    return {pages: pages.map(p => p.name), pcb: boards[0].name,
            parts: parts.length, copper: copper.map(l => l.name)};
  `, {args: {count: design.sheets, parts: design.parts.length}, timeout: 120000});
  console.log(JSON.stringify({version, ...actual}));
  if (actual.parts !== design.parts.length ||
      actual.copper.length !== design.board.layers ||
      JSON.stringify([...actual.pages].sort()) !== JSON.stringify([...design.sheetNames].sort()))
    throw Error('Extracted project differs from design.json');
  if (design.name === 'PromptBadge-REVIEW' &&
      !['In1 GND', 'In2 5V'].every(name => actual.copper.includes(name)))
    throw Error('Extracted badge stack differs from required stack');
} finally {
  cli.closeSession(bin, session);
}
