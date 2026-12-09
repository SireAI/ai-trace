import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';

const ROOT = fileURLToPath(new URL('../', import.meta.url));
const SKILLS = ['perfetto', 'android-startup', 'android-memory'];
const MARKER = '.ai-trace-install.json';
const exists = p => fs.lstatSync(p, { throwIfNoEntry: false });
const json = p => JSON.parse(fs.readFileSync(p, 'utf8'));
const same = (a, b) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());

export function files(folder) {
  const result = {};
  function walk(dir, prefix = '') {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      const name = prefix + entry.name;
      if (entry.isSymbolicLink()) throw new Error(`Symlink is not supported: ${full}`);
      if (entry.isDirectory()) {
        if (entry.name !== '__pycache__') walk(full, name + '/');
      } else if (entry.isFile() && entry.name !== MARKER && !entry.name.endsWith('.pyc')) {
        result[name] = createHash('sha256').update(fs.readFileSync(full)).digest('hex');
      }
    }
  }
  walk(folder);
  return result;
}

export function verifyBundle() {
  if (!same(files(path.join(ROOT, 'skills/perfetto')), json(path.join(ROOT, 'upstream-lock.json')).perfetto.files)) {
    throw new Error('Bundled Perfetto differs from upstream-lock.json');
  }
  const version = fs.readFileSync(path.join(ROOT, 'VERSION'), 'utf8').trim();
  if (version !== json(path.join(ROOT, 'package.json')).version) throw new Error('Package and VERSION disagree');
  for (const name of SKILLS) {
    if (!fs.existsSync(path.join(ROOT, 'skills', name, 'SKILL.md'))) throw new Error(`Missing skill: ${name}`);
  }
}

function managed(folder) {
  const marker = path.join(folder, MARKER);
  if (!exists(marker)) return false;
  if (fs.lstatSync(marker).isSymbolicLink()) throw new Error(`Refusing symlink: ${marker}`);
  const info = json(marker);
  if (info.project !== 'ai-trace') return false;
  if (!same(files(folder), info.files)) throw new Error(`Local changes detected; preserve them before updating/removing ${folder}`);
  return true;
}

function rejectSymlink(folder) {
  if (exists(folder)?.isSymbolicLink()) throw new Error(`Refusing symlink: ${folder}`);
}

export function install(dest, update = false, rename = fs.renameSync) {
  verifyBundle();
  const plan = [];
  for (const name of SKILLS) {
    const folder = path.join(dest, name);
    rejectSymlink(folder);
    if (exists(folder)) {
      if (!managed(folder)) {
        if (name === 'perfetto' && fs.existsSync(path.join(folder, 'SKILL.md')) && fs.existsSync(path.join(folder, 'bin/trace_processor'))) {
          console.log('PRESERVED external Perfetto; run ai-trace check --runtime to verify the tool.');
          continue;
        }
        throw new Error(`Unmanaged skill already exists: ${folder}`);
      }
      if (!update) { console.log(`ALREADY INSTALLED ${name} (use ai-trace update)`); continue; }
    }
    plan.push(name);
  }
  if (!plan.length) return;
  fs.mkdirSync(dest, { recursive: true });
  const stage = fs.mkdtempSync(path.join(dest, '.ai-trace-'));
  const applied = [];
  try {
    for (const name of plan) {
      const target = path.join(stage, name);
      fs.cpSync(path.join(ROOT, 'skills', name), target, {
        recursive: true,
        filter: source => !['__pycache__', MARKER].includes(path.basename(source)) && !source.endsWith('.pyc')
      });
      fs.writeFileSync(path.join(target, MARKER), JSON.stringify({ project: 'ai-trace', version: json(path.join(ROOT, 'package.json')).version, files: files(target) }, null, 2));
    }
    try {
      for (const name of plan) {
        const folder = path.join(dest, name);
        if (exists(folder)) rename(folder, path.join(stage, name + '.backup'));
        applied.push(name);
        rename(path.join(stage, name), folder);
      }
    } catch (error) {
      for (const name of applied.reverse()) {
        const folder = path.join(dest, name);
        fs.rmSync(folder, { recursive: true, force: true });
        const backup = path.join(stage, name + '.backup');
        if (exists(backup)) fs.renameSync(backup, folder);
      }
      throw error;
    }
  } finally { fs.rmSync(stage, { recursive: true, force: true }); }
  for (const name of plan) console.log(`INSTALLED ${path.join(dest, name)}`);
  console.log('Skills will be available to Codex on the next turn. Analysis requires Python 3.7+.');
}

export function uninstall(dest) {
  const plan = [];
  for (const name of SKILLS) {
    const folder = path.join(dest, name);
    rejectSymlink(folder);
    if (!exists(folder)) continue;
    if (managed(folder)) plan.push(folder);
    else console.log(`PRESERVED external skill ${folder}`);
  }
  for (const folder of plan) {
    fs.rmSync(folder, { recursive: true });
    console.log(`REMOVED ${folder}`);
  }
}

function runtime(wrapper) {
  const candidates = process.env.AI_TRACE_PYTHON ? [[process.env.AI_TRACE_PYTHON]] :
    process.platform === 'win32' ? [['py', '-3'], ['python3'], ['python']] : [['python3'], ['python']];
  for (const [command, ...prefix] of candidates) {
    const probe = spawnSync(command, [...prefix, '-c', 'import sys; sys.exit(0 if sys.version_info >= (3,7) else 1)']);
    if (probe.status !== 0) continue;
    const result = spawnSync(command, [...prefix, wrapper, '--version'], { stdio: 'inherit' });
    if (result.error) throw result.error;
    return result.status === 0;
  }
  throw new Error('Python 3.7+ is required for runtime checks and trace analysis. Set AI_TRACE_PYTHON to its executable path.');
}

export function check(dest, runRuntime = false) {
  verifyBundle();
  let ok = true;
  for (const name of SKILLS) {
    const folder = path.join(dest, name);
    rejectSymlink(folder);
    if (!fs.existsSync(path.join(folder, 'SKILL.md'))) { console.log(`MISSING ${folder}`); ok = false; continue; }
    console.log(`${managed(folder) ? 'MANAGED' : 'EXTERNAL (preserved)'} ${folder}`);
  }
  const wrapper = path.join(dest, 'perfetto/bin/trace_processor');
  if (!fs.existsSync(wrapper)) { console.log(`MISSING ${wrapper}`); ok = false; }
  else if (runRuntime) ok = runtime(wrapper) && ok;
  return ok;
}

export function main(args) {
  const usage = `Usage: ai-trace <install|check|update|uninstall> [--dest PATH] [--runtime]\n\nInstalls skills into $CODEX_HOME/skills or ~/.codex/skills.\ncheck --runtime runs the official wrapper and may download Trace Processor.\nupdate copies this package's bundled skills; use npx @sireai/ai-trace@latest update for the latest version.\nInstallation needs Node.js 18+; trace analysis needs Python 3.7+.`;
  if (!args.length || args[0] === '--help' || args[0] === 'help') { console.log(usage); return 0; }
  if (args.length === 1 && args[0] === '--version') { console.log(json(path.join(ROOT, 'package.json')).version); return 0; }
  const [command, ...options] = args;
  if (!['install', 'check', 'update', 'uninstall'].includes(command)) throw new Error(usage);
  let dest = path.join(process.env.CODEX_HOME || path.join(os.homedir(), '.codex'), 'skills');
  let runRuntime = false;
  for (let i = 0; i < options.length; i++) {
    if (options[i] === '--dest' && options[i + 1] && !options[i + 1].startsWith('--')) dest = options[++i];
    else if (options[i] === '--runtime') runRuntime = true;
    else throw new Error(`Unknown or incomplete option: ${options[i]}`);
  }
  if (runRuntime && command !== 'check') throw new Error('--runtime requires check');
  dest = path.resolve(dest);
  if (command === 'check') return check(dest, runRuntime) ? 0 : 1;
  if (command === 'uninstall') uninstall(dest);
  else install(dest, command === 'update');
  return 0;
}
