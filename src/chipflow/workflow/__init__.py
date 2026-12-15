"""芯流 ChipFlow 的 LangGraph 工作流节点。

一个节点 = 一次可验证的设计动作；节点之间的状态通过 `ChipFlowState` 传递。
当前已实现：
- 节点 1：需求获取 + 数据手册 PDF 下载（node1.py）；
- 节点 2：数据手册结构化抽取（node2_extract.py，电子件、无 OCR）；
- 节点 3：recipe 选型 + 参数化（node3_recipe.py，只产出电路级 design.json）；
- 节点 4：单页原理图几何绘制（node4_schematic.py，只写 sch 几何）；
- 节点 5：build.js 构建门禁（node5_build.py，纯脚本，输出 .eprj3 / build_report.json）；
- 节点 6：截图 + 人审核 + Agent 判断回退（node6_review.py，profile `node6`）。
"""
