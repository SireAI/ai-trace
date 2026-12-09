import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { install, uninstall, check, files, verifyBundle } from '../src/installer.js';

function workspace(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ai-trace-test-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return path.join(root, 'skills');
}

test('install, update, check and uninstall interoperate with Python ownership markers', t => {
  const dest = workspace(t);
  install(dest);
  assert.equal(check(dest), true);
  assert.ok(fs.existsSync(path.join(dest, 'android-memory/scripts/analyze_heap.py')));
  const marker = JSON.parse(fs.readFileSync(path.join(dest, 'android-startup/.ai-trace-install.json')));
  assert.equal(marker.project, 'ai-trace');
  install(dest, true);
  const python = spawnSync('python3', ['install.py', '--dest', dest, '--check'], { encoding: 'utf8' });
  assert.equal(python.status, 0, python.stderr);
  const source = path.join(dest, 'android-startup/SKILL.md');
  const original = fs.readFileSync(source);
  fs.appendFileSync(source, '\nLocal change');
  assert.throws(() => install(dest, true), /Local changes/);
  assert.throws(() => uninstall(dest), /Local changes/);
  assert.ok(fs.existsSync(path.join(dest, 'perfetto/SKILL.md')));
  fs.writeFileSync(source, original);
  uninstall(dest);
  assert.equal(fs.existsSync(path.join(dest, 'android-startup')), false);
  assert.equal(check(dest), false);
});

test('external Perfetto preserved and unmanaged startup collision refuses all writes', t => {
  const dest = workspace(t);
  fs.mkdirSync(path.join(dest, 'perfetto/bin'), { recursive: true });
  fs.writeFileSync(path.join(dest, 'perfetto/SKILL.md'), 'external');
  fs.writeFileSync(path.join(dest, 'perfetto/bin/trace_processor'), 'external');
  install(dest);
  uninstall(dest);
  assert.equal(fs.readFileSync(path.join(dest, 'perfetto/SKILL.md'), 'utf8'), 'external');
  fs.mkdirSync(path.join(dest, 'android-startup'));
  assert.throws(() => install(dest), /Unmanaged/);
});

test('failed activation restores previous skills', t => {
  const dest = workspace(t);
  install(dest);
  const before = files(path.join(dest, 'android-startup'));
  assert.throws(() => install(dest, true, (from, to) => {
    if (path.basename(from) === 'android-startup' && path.basename(path.dirname(from)).startsWith('.ai-trace-')) throw new Error('injected failure');
    fs.renameSync(from, to);
  }), /injected failure/);
  assert.deepEqual(files(path.join(dest, 'android-startup')), before);
  assert.equal(check(dest), true);
});

test('symlink targets refused and bundle checks pass', t => {
  verifyBundle();
  const dest = workspace(t);
  fs.mkdirSync(dest);
  fs.symlinkSync(path.dirname(dest), path.join(dest, 'android-startup'), 'dir');
  assert.throws(() => install(dest), /symlink/);
  assert.throws(() => uninstall(dest), /symlink/);
});

test('CLI respects CODEX_HOME and rejects invalid arguments', t => {
  const dest = workspace(t);
  const run = args => spawnSync(process.execPath, ['bin/ai-trace.js', ...args], {
    env: { ...process.env, CODEX_HOME: path.dirname(dest) }, encoding: 'utf8'
  });
  assert.equal(run(['install']).status, 0);
  assert.equal(run(['check']).status, 0);
  assert.equal(run(['install', '--runtime']).status, 1);
  assert.equal(run(['install', '--dest']).status, 1);
  assert.equal(run(['uninstall']).status, 0);
});
