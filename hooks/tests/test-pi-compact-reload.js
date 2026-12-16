#!/usr/bin/env node
'use strict';

/**
 * Behavioral test: .pi/extensions/dinostack/compact-reload.js against a fake
 * `pi` and the real hooks/compact-skill-reload.py, in a scratch HOME and a
 * scratch git project. The last case loads the installed layout, where only
 * index.ts is linked into ~/.pi, through jiti/static, and checks both the
 * compact reload and session_shutdown's hooks/stop-context.js run. Pi loads extensions with
 * `jiti` on a normal Node runtime and `jiti/static` in bundled builds; both
 * load this layout.
 */

const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const REPO = path.resolve(__dirname, '..', '..');
const { registerCompactReload } = require(path.join(REPO, '.pi', 'extensions', 'dinostack', 'compact-reload.js'));

const scratch = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi-compact-')));
const home = path.join(scratch, 'home');
const skill = path.join(home, '.pi', 'agent', 'skills', 'dinostack', 'SKILL.md');
const originalCwd = process.cwd();

function project(name, agentsMd) {
  const dir = path.join(scratch, name);
  fs.mkdirSync(dir, { recursive: true });
  assert.strictEqual(spawnSync('git', ['init', '-q', dir]).status, 0);
  if (agentsMd !== undefined) fs.writeFileSync(path.join(dir, 'AGENTS.md'), agentsMd);
  return dir;
}

function fakePi() {
  const handlers = {};
  const sent = [];
  return {
    handlers,
    sent,
    on(event, handler) {
      (handlers[event] = handlers[event] || []).push(handler);
    },
    sendMessage(message, options) {
      sent.push({ message, options });
    },
    async emit(event) {
      for (const handler of handlers[event] || []) await handler({}, {});
    },
  };
}

async function fire(cwd, events) {
  const pi = fakePi();
  registerCompactReload(pi, REPO);
  process.chdir(cwd);
  try {
    for (const event of events) await pi.emit(event);
  } finally {
    process.chdir(originalCwd);
  }
  return pi;
}

async function main() {
  fs.mkdirSync(path.dirname(skill), { recursive: true });
  fs.writeFileSync(skill, '# skill\n');
  process.env.HOME = home;
  delete process.env.AGENTIC_CONFIG_DIR;
  delete process.env.PI_CODING_AGENT_DIR;
  const active = project('active');
  const optOut = project('opt-out', '- agentic-engineering: opt-out\n');

  let pi = await fire(active, ['session_compact']);
  assert.strictEqual(pi.sent.length, 1, 'session_compact in an active project sends one message');
  const { message, options } = pi.sent[0];
  assert.strictEqual(message.customType, 'dinostack-compact-reload');
  assert.strictEqual(message.display, false);
  assert.ok(message.content.startsWith('DINOSTACK COMPACT RELOAD'), message.content);
  assert.ok(message.content.includes('read ' + skill), message.content);
  assert.deepStrictEqual(options, { deliverAs: 'steer' });
  console.log('PASS: session_compact in an active project sends one steer message');

  pi = await fire(optOut, ['session_compact']);
  assert.strictEqual(pi.sent.length, 0, 'opt-out project sends nothing');
  console.log('PASS: opt-out project sends nothing');

  pi = await fire(active, ['session_start', 'before_agent_start', 'session_shutdown', 'session_before_compact']);
  assert.strictEqual(pi.sent.length, 0, 'other events send nothing');
  assert.deepStrictEqual(Object.keys(pi.handlers), ['session_compact']);
  console.log('PASS: other events send nothing');

  const { createJiti } = await import('jiti/static');
  const installed = path.join(home, '.pi', 'agent', 'extensions', 'dinostack');
  fs.mkdirSync(installed, { recursive: true });
  fs.symlinkSync(path.join(REPO, '.pi', 'extensions', 'dinostack', 'index.ts'), path.join(installed, 'index.ts'));
  const factory = await createJiti(__filename, { moduleCache: false }).import(path.join(installed, 'index.ts'), { default: true });
  assert.strictEqual(typeof factory, 'function', 'installed index.ts loads with only index.ts linked');
  pi = fakePi();
  factory(pi);
  assert.deepStrictEqual(Object.keys(pi.handlers).sort(), ['before_agent_start', 'session_compact', 'session_shutdown']);
  process.chdir(active);
  try {
    await pi.emit('session_compact');
  } finally {
    process.chdir(originalCwd);
  }
  assert.strictEqual(pi.sent.length, 1, 'the installed extension queues one reload');
  assert.deepStrictEqual(pi.sent[0].options, { deliverAs: 'steer' });
  console.log('PASS: installed layout with only index.ts linked loads under jiti and queues the reload');

  const shutdown = project('shutdown');
  process.chdir(shutdown);
  try {
    await pi.emit('session_shutdown');
  } finally {
    process.chdir(originalCwd);
  }
  assert.ok(fs.existsSync(path.join(shutdown, '.agentic', 'context.md')), 'session_shutdown runs hooks/stop-context.js from the checkout');
  console.log('PASS: installed layout session_shutdown runs stop-context.js from the checkout');
}

main()
  .then(() => {
    fs.rmSync(scratch, { recursive: true, force: true });
    console.log('All Pi compact reload tests passed.');
  })
  .catch((error) => {
    fs.rmSync(scratch, { recursive: true, force: true });
    console.error('FAIL:', error && error.message ? error.message : error);
    process.exit(1);
  });
