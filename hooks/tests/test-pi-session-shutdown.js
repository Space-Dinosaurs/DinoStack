#!/usr/bin/env node
'use strict';

/**
 * Behavioral test: the Pi extension's session_shutdown handler in the installed
 * layout, where only index.ts is linked into ~/.pi and Pi's loader (jiti) keeps
 * the link path, against the real hooks/stop-context.js in scratch git projects.
 */

const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const REPO = path.resolve(__dirname, '..', '..');
const scratch = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi-shutdown-')));
const home = path.join(scratch, 'home');
const originalCwd = process.cwd();
const originalPath = process.env.PATH;

function project(name, loopState) {
  const dir = path.join(scratch, name);
  fs.mkdirSync(dir, { recursive: true });
  assert.strictEqual(spawnSync('git', ['init', '-q', dir]).status, 0);
  if (loopState) {
    fs.mkdirSync(path.join(dir, '.agentic'));
    fs.writeFileSync(path.join(dir, '.agentic', 'loop-state.json'), JSON.stringify(loopState));
  }
  return dir;
}

async function shutdown(handlers, cwd, reason) {
  process.chdir(cwd);
  try {
    for (const handler of handlers.session_shutdown || []) await handler({ type: 'session_shutdown', reason }, {});
  } finally {
    process.chdir(originalCwd);
  }
}

function loopStatus(dir) {
  return JSON.parse(fs.readFileSync(path.join(dir, '.agentic', 'loop-state.json'), 'utf8')).status;
}

function wroteContext(dir) {
  return fs.existsSync(path.join(dir, '.agentic', 'context.md'));
}

// A PATH holding only a `node` that logs its call to `marker` and runs the real Node.
function fakeNodePath(marker) {
  const bin = path.join(scratch, 'fake-node-bin');
  fs.mkdirSync(bin, { recursive: true });
  const script = path.join(bin, 'node');
  fs.writeFileSync(script, `#!/bin/sh\necho "$@" >> '${marker}'\nexec '${process.execPath}' "$@"\n`);
  fs.chmodSync(script, 0o755);
  return bin;
}

async function main() {
  process.env.HOME = home;
  const { createJiti } = await import('jiti/static');
  const installed = path.join(home, '.pi', 'agent', 'extensions', 'dinostack');
  fs.mkdirSync(installed, { recursive: true });
  fs.symlinkSync(path.join(REPO, '.pi', 'extensions', 'dinostack', 'index.ts'), path.join(installed, 'index.ts'));
  const factory = await createJiti(__filename, { moduleCache: false }).import(path.join(installed, 'index.ts'), { default: true });
  const handlers = {};
  factory({ on: (event, handler) => (handlers[event] = handlers[event] || []).push(handler), sendMessage() {} });

  const active = { status: 'active', session_id: null };

  const quit = project('quit', active);
  await shutdown(handlers, quit, 'quit');
  assert.ok(wroteContext(quit), 'quit runs hooks/stop-context.js from the checkout');
  assert.strictEqual(loopStatus(quit), 'interrupted', 'quit marks the active loop interrupted');
  console.log('PASS: quit runs stop-context.js from the checkout and marks the loop interrupted');

  const reload = project('reload', active);
  await shutdown(handlers, reload, 'reload');
  assert.strictEqual(loopStatus(reload), 'active', 'reload leaves the active loop active');
  assert.ok(!wroteContext(reload), 'reload does not run stop-context.js');
  console.log('PASS: reload leaves the active loop active');

  for (const reason of ['fork', 'resume']) {
    const dir = project(reason, active);
    await shutdown(handlers, dir, reason);
    assert.ok(wroteContext(dir), `${reason} writes session context`);
    assert.strictEqual(loopStatus(dir), 'active', `${reason} leaves the active loop active`);
  }
  console.log('PASS: fork and resume write context and leave the loop active');

  const marker = path.join(scratch, 'node-calls.log');
  const bun = project('bun');
  const noNode = project('no-node');
  Object.defineProperty(process.versions, 'bun', { value: '1.2.0', configurable: true, enumerable: true });
  try {
    process.env.PATH = fakeNodePath(marker);
    await shutdown(handlers, bun, 'quit');
    assert.ok(fs.existsSync(marker), 'under Bun the handler runs the node found on PATH, not process.execPath');
    assert.ok(wroteContext(bun), 'under Bun stop-context.js still runs');
    console.log('PASS: under Bun stop-context.js runs on the node found on PATH');

    process.env.PATH = path.join(scratch, 'empty-bin');
    await shutdown(handlers, noNode, 'quit');
    assert.ok(!wroteContext(noNode), 'under Bun with no node on PATH nothing runs');
    console.log('PASS: under Bun with no node on PATH the handler runs nothing and does not throw');
  } finally {
    delete process.versions.bun;
    process.env.PATH = originalPath;
  }
}

main()
  .then(() => {
    fs.rmSync(scratch, { recursive: true, force: true });
    console.log('All Pi session_shutdown tests passed.');
  })
  .catch((error) => {
    delete process.versions.bun;
    fs.rmSync(scratch, { recursive: true, force: true });
    console.error('FAIL:', error && error.message ? error.message : error);
    process.exit(1);
  });
