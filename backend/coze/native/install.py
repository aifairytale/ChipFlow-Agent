"""Apply the node to the pinned Coze v0.5.1 source tree; never touch running binaries."""

import sys
from pathlib import Path

base = Path(sys.argv[1]) / "backend/domain/workflow"
path = base / "entity/node_meta.go"
adapter = base / "internal/canvas/adaptor/to_schema.go"
pkg = base / "internal/nodes/externalagent"
pkg.mkdir(exist_ok=True)
for name in ["agent.go", "agent_test.go"]:
    (pkg / name).write_bytes((Path(__file__).parent / name).read_bytes())


def replace_once(s, old, new):
    if s.count(old) != 1:
        raise ValueError("unexpected Coze revision: " + old)
    return s.replace(old, new)


s = path.read_text()
if "NodeTypeExternalAgent" not in s:
    if any(
        line.strip().startswith("ID:") and line.split(":")[1].strip() == "905,"
        for line in s.splitlines()
    ):
        raise ValueError("duplicate node ID")
    s = replace_once(
        s,
        'NodeTypeCodeRunner                 NodeType = "CodeRunner"',
        '''NodeTypeExternalAgent NodeType = "ExternalAgent"
 NodeTypeCodeRunner NodeType = "CodeRunner"''',
    )
    s = replace_once(
        s,
        "NodeTypeCodeRunner: {",
        """NodeTypeExternalAgent: {
 ID:905, Key:NodeTypeExternalAgent, DisplayKey:"ExternalAgent",
 Name:"外部 Agent", Category:"logic", Desc:"调用本机 DSH 或 Codex，返回任务状态和产物",
 Color:"#2166CF", IconURI:"default_icon/workflow_icon/icon-code.jpg",
 ExecutableMeta:ExecutableMeta{PreFillZero:true,PostFillNil:true},
 EnUSName:"External Agent", EnUSDescription:"Run an external agent on the local bridge.",
 },
 NodeTypeCodeRunner: {""",
    )
    path.write_text(s)
s = adapter.read_text()
if "externalagent.IsAgent" not in s:
    line = '"github.com/coze-dev/coze-studio/backend/domain/workflow/internal/nodes/code"'
    s = replace_once(s, line, line + "\n" + line.replace('/code"', '/externalagent"'))
    s = replace_once(
        s,
        "na, ok := nodes.GetNodeAdaptor(et)",
        """if et==entity.NodeTypeCodeRunner && externalagent.IsAgent(n) {
 et=entity.NodeTypeExternalAgent
 }
 na, ok := nodes.GetNodeAdaptor(et)""",
    )
    s = replace_once(
        s,
        "nodes.RegisterNodeAdaptor(entity.NodeTypeCodeRunner,",
        """nodes.RegisterNodeAdaptor(entity.NodeTypeExternalAgent, func() nodes.NodeAdaptor {
 return &externalagent.Config{}
 })
 nodes.RegisterNodeAdaptor(entity.NodeTypeCodeRunner,""",
    )
    adapter.write_text(s)
