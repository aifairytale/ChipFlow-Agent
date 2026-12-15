#!/usr/bin/env node
'use strict';
/**
 * node4 自检工具：把候选 schematic plan 合并进 design.json，调用 easyeda-eprj3
 * 的 build.js --plan（内部使用 scripts/lib/lint.js 的 L001–L011 规则与 ERC/连通性
 * 校验），输出 lint finding 与分数。
 *
 * 用法（在节点 4 工作目录执行）：
 *   node lint.js .selfcheck/plan.json
 *
 * 候选 JSON 必须与节点 4 最终输出一致：
 *   place / frames / wires / flags / ports / notes
 * 这个工具只写 .selfcheck/ 下的临时文件，不修改 design.json 等输入。
 */

const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const EMBEDDED_SKILL_DIR = '__SKILL_DIR__';
const ALLOWED_FIELDS = ['place', 'frames', 'wires', 'flags', 'ports', 'notes'];
const WORK_DIR = process.cwd();
const SELFCHECK_DIR = path.join(WORK_DIR, '.selfcheck');

function fail(message) {
  console.error(`[node4-lint] ${message}`);
  process.exit(2);
}

function readJson(file) {
  let text;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch (error) {
    fail(`读不了 JSON：${file}（${error.message}）`);
  }
  try {
    return JSON.parse(text.replace(/^\uFEFF/, ''));
  } catch (error) {
    fail(`JSON 解析失败：${file}（${error.message}）`);
  }
}

function resolveSkillDir() {
  const candidates = [];
  if (process.env.CHIPFLOW_EPRJ3_SKILL) candidates.push(process.env.CHIPFLOW_EPRJ3_SKILL);
  if (EMBEDDED_SKILL_DIR && EMBEDDED_SKILL_DIR !== '__SKILL_DIR__') {
    candidates.push(EMBEDDED_SKILL_DIR);
  }
  candidates.push(path.resolve(__dirname, '..', 'easyeda-eprj3-skill'));
  for (const candidate of candidates) {
    const root = path.resolve(candidate);
    if (fs.existsSync(path.join(root, 'scripts', 'build.js'))) return root;
  }
  fail(
    '找不到 easyeda-eprj3 skill（需要 scripts/build.js）；' +
      '请设置 CHIPFLOW_EPRJ3_SKILL 或检查 skill 目录。'
  );
}

const planArg = process.argv[2] || path.join('.selfcheck', 'plan.json');
const planPath = path.resolve(WORK_DIR, planArg);
const designPath = path.join(WORK_DIR, 'design.json');
if (!fs.existsSync(designPath)) fail(`找不到工作目录中的 design.json：${designPath}`);
if (!fs.existsSync(planPath)) fail(`找不到候选 plan JSON：${planPath}`);

const design = readJson(designPath);
const plan = readJson(planPath);
if (!plan || typeof plan !== 'object' || Array.isArray(plan)) {
  fail('候选 plan 顶层必须是 JSON 对象。');
}
const unknown = Object.keys(plan).filter((key) => !ALLOWED_FIELDS.includes(key));
if (unknown.length) {
  fail(
    `候选 plan 只能包含 place/frames/wires/flags/ports/notes；多余字段：${unknown.join(', ')}`
  );
}
if (!plan.wires || !Array.isArray(plan.wires)) {
  fail('候选 plan 缺少 wires：布局与走线必须在同一次输出里给出完整的 wires。');
}
if (!plan.place || typeof plan.place !== 'object' || Array.isArray(plan.place)) {
  fail('候选 plan 缺少 place 对象。');
}
if (!plan.frames || typeof plan.frames !== 'object' || Array.isArray(plan.frames)) {
  fail('候选 plan 缺少 frames 对象。');
}

const wires = plan.wires.map((wire) =>
  wire && typeof wire === 'object' ? { ...wire, label: false } : wire
);
const candidate = {
  ...design,
  sch: {
    place: plan.place,
    frames: plan.frames,
    wires,
  },
};
if (plan.flags) candidate.sch.flags = plan.flags;
if (plan.ports) candidate.sch.ports = plan.ports;

const hasSystemLibraryPart = (design.parts || []).some(
  (part) => part && (part.libraryRef || part.ic)
);
if (hasSystemLibraryPart) {
  console.log(
    '[node4-lint] 该 design 含系统库器件（ic/libraryRef），build.js --plan 不执行布局门禁，' +
      '无法离线给出 lint score；请按用户提示词中的 L001–L011 规则人工复核后再输出最终 JSON。'
  );
  process.exit(0);
}

fs.mkdirSync(SELFCHECK_DIR, { recursive: true });
const candidatePath = path.join(SELFCHECK_DIR, 'design.candidate.json');
fs.writeFileSync(candidatePath, JSON.stringify(candidate, null, 2) + '\n', 'utf8');

const skillRoot = resolveSkillDir();
const previewDir = path.join(SELFCHECK_DIR, 'project-preview');
const stdoutPath = path.join(SELFCHECK_DIR, 'lint.stdout.txt');
const stderrPath = path.join(SELFCHECK_DIR, 'lint.stderr.txt');
const outFd = fs.openSync(stdoutPath, 'w');
const errFd = fs.openSync(stderrPath, 'w');
let result;
try {
  result = spawnSync(
    process.execPath,
    [
      path.join(skillRoot, 'scripts', 'build.js'),
      '--design',
      candidatePath,
      '--dir',
      previewDir,
      '--plan',
      '--schematic-only',
      '--allow-lint',
      '--allow-intent',
    ],
    {
      cwd: skillRoot,
      // Windows 沙箱禁止子进程以管道 stdio 捕获输出（EPERM），改用文件重定向。
      stdio: ['ignore', outFd, errFd],
      timeout: 180000,
      env: { ...process.env, FORCE_COLOR: '0' },
    }
  );
} finally {
  fs.closeSync(outFd);
  fs.closeSync(errFd);
}

const stdout = fs.readFileSync(stdoutPath, 'utf8');
const stderr = fs.readFileSync(stderrPath, 'utf8');
if (stdout) process.stdout.write(stdout);
if (stderr) process.stderr.write(stderr);
if (result.error) {
  fail(`运行 build.js 失败：${result.error.message}`);
}

const match = /lint score (\d+)\/100 \((\d+) error\(s\), (\d+) warning\(s\)\)/.exec(stdout);
if (!match && /Client import and gates not run/.test(stdout)) {
  console.log(
    '[node4-lint] 该 design 含系统库器件（ic/libraryRef），build.js --plan 不执行布局门禁，' +
      '无法离线给出 lint score；请按用户提示词中的 L001–L011 规则人工复核后再输出最终 JSON。'
  );
  process.exit(0);
}
if (!match) {
  console.error(
    `[node4-lint] 没有拿到 lint 结果（build.js 退出码 ${result.status}）；` +
      '请按上面的 design/validate/ERC 错误先修正候选 plan。'
  );
  process.exit(result.status || 1);
}
const score = Number(match[1]);
const errors = Number(match[2]);
const warnings = Number(match[3]);
if (errors > 0 || result.status) {
  console.log(
    `[node4-lint] 自检未通过：lint score ${score}/100（${errors} error / ${warnings} warning），` +
      `build.js 退出码 ${result.status}；请按上面的 finding/错误与 fix 修正后重跑。`
  );
  process.exit(1);
}
console.log(
  `[node4-lint] 自检完成：lint score ${score}/100（${errors} error / ${warnings} warning），` +
    '最终仍只输出 place/frames/wires/flags/ports/notes JSON。'
);
process.exit(0);
