#!/usr/bin/env node
'use strict';

/**
 * Behavioral test: .opencode/worker-guard-core.mjs, the OpenCode side of the
 * cross-repository worker limits. A stub stands in for hooks/worker-guard.py
 * and records what it receives; the rules themselves are covered by
 * bin/tests/test_worker_guard.py. CI has no OpenCode, so the SQLite query and
 * the event shapes are covered only by the live check.
 *
 * Run with: node hooks/tests/test-opencode-worker-guard.js
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const ADAPTER = path.resolve(__dirname, '../../.opencode');
const ROLE = 'cross-repo-engineer';
const TOKEN = 'a'.repeat(32);
const PROMPT = `Work only in the pre-created worktree /b/one\nDinoStack dispatch ${TOKEN} task t1 risk Low\nBrief`;
const DENY = '{"allow": false, "reason": "plain reason", "conductor_reason": "release TOKEN"}';
const ALLOW = '{"allow": true}';

const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'opencode-worker-guard-')));
const log = path.join(home, 'events.jsonl');
const store = path.join(home, '.agentic/workers/reservations.sqlite3');
const script = path.join(home, 'stub.py');

function stub(body) {
  fs.writeFileSync(script, `import sys, time\nopen(${JSON.stringify(log)}, "a").write(sys.stdin.read() + "\\n")\n${body}\n`);
}
const answer = (line, code = 0) => stub(`print(${JSON.stringify(line)}, flush=True)\nsys.exit(${code})`);

function sent() {
  const lines = fs.existsSync(log) ? fs.readFileSync(log, 'utf8').trim().split('\n') : [];
  fs.rmSync(log, { force: true });
  return lines.map((line) => JSON.parse(line));
}

let nextId = 0;
const id = () => `ses_${++nextId}`;

async function main() {
  process.env.HOME = home;
  const { createGuard, targets, reservationsExist } = await import(pathToFileURL(path.join(ADAPTER, 'worker-guard-core.mjs')));

  /** One chat: `parents` maps a session to its parent; a session it lacks cannot be looked up. */
  function chat(options = {}) {
    const parents = { main: null };
    const lookups = [];
    const client = {
      session: {
        get: async ({ path: { id: session } }) => {
          lookups.push(session);
          return session in parents ? { data: { id: session, ...(parents[session] && { parentID: parents[session] }) } } : { error: {} };
        },
      },
    };
    const hooks = createGuard({ client, directory: '/a', script, readRow: () => ({ 1: 1 }), ...options });
    return {
      parents,
      lookups,
      message: (sessionID, agent, text) =>
        hooks['chat.message']({ sessionID }, { message: { agent }, parts: [{ type: 'file' }, { type: 'text', text }] }),
      async call(sessionID, tool, args) {
        try {
          assert.equal(await hooks['tool.execute.before']({ tool, sessionID, callID: 'c' }, { args }), undefined);
          return '';
        } catch (error) {
          if (error instanceof assert.AssertionError) throw error;
          return error.message;
        }
      },
      async after(args, child) {
        const output = { output: 'done', metadata: { sessionId: child } };
        await hooks['tool.execute.after']({ tool: 'task', sessionID: 'main', args }, output);
        return output.output;
      },
      async env(input) {
        const output = { env: {} };
        await hooks['shell.env'](input, output);
        return output.env;
      },
    };
  }

  async function worker(options) {
    const world = chat(options);
    const child = id();
    world.parents[child] = 'main';
    answer(ALLOW);
    await world.message(child, ROLE, PROMPT);
    return { world, child };
  }

  const cases = {
    async 'the plugin file exports exactly one function'() {
      const source = fs.readFileSync(path.join(ADAPTER, 'worker-guard.js'), 'utf8');
      const copy = path.join(home, 'plugin');
      fs.mkdirSync(copy);
      fs.writeFileSync(path.join(copy, 'package.json'), '{"type": "module"}');
      fs.writeFileSync(path.join(copy, 'worker-guard.js'), source);
      fs.copyFileSync(path.join(ADAPTER, 'worker-guard-core.mjs'), path.join(copy, 'worker-guard-core.mjs'));
      const plugin = await import(pathToFileURL(path.join(copy, 'worker-guard.js')));
      assert.deepEqual(Object.values(plugin).map((value) => typeof value), ['function']);
      const hooks = await Object.values(plugin)[0]({ client: {}, directory: '/a' }, undefined);
      assert.deepEqual(Object.keys(hooks), ['shell.env', 'chat.message', 'tool.execute.before', 'tool.execute.after']);
    },

    async 'targets: every file a call names'() {
      assert.deepEqual(targets('write', { filePath: 'x' }), ['x']);
      assert.deepEqual(targets('edit', { filePath: '/a/link/../x' }), ['/a/link/../x']);
      const patch = [
        '*** Begin Patch', '*** Add File: /w/new', '+*** Add File: /not/a/target', '*** Update File:/w/from ',
        '*** Move to: /outside/to\r', '@@', ' *** Delete File: /context', '-a', '+b', '*** Delete File: \uFEFF/w/gone',
        '*** Add File: /w/a\x01b', '*** End Patch',
      ].join('\n');
      assert.deepEqual(targets('apply_patch', { patchText: patch }), ['/w/new', '/w/from', '/outside/to', '/w/gone', '/w/a\x01b']);
      assert.deepEqual(targets('apply_patch', { patchText: '*** Begin Patch\n*** End Patch' }), []);
      assert.deepEqual(targets('apply_patch', {}), []);
      assert.deepEqual(targets('write', { filePath: '/w/a\ud800b' }), ['/w/a\ufffdb']);
      const malformed = '*** Add File: /junk\ud800\n+x\n*** Update File: /w/a\n*** Move to: /w/\udc80\n*** Delete File: /w/b';
      assert.deepEqual(targets('apply_patch', { patchText: malformed }), ['/junk\ufffd', '/w/a', '/w/\ufffd', '/w/b']);
    },

    async 'the skip decision: no file, no row, a row, unreadable'() {
      const fails = () => { throw new Error('no such module'); };
      fs.rmSync(path.join(home, '.agentic'), { recursive: true, force: true });
      assert.equal(await reservationsExist(fails), false);
      fs.mkdirSync(path.dirname(store), { recursive: true });
      fs.writeFileSync(store, '');
      assert.equal(await reservationsExist(() => null), false);
      assert.equal(await reservationsExist((file) => file === store && { 1: 1 }), true);
      assert.equal(await reservationsExist(fails), true);
    },

    async 'without a reservation an ordinary caller costs no command and no lookup'() {
      const world = chat({ readRow: () => null });
      answer(DENY);
      await world.message('unknown', 'general', 'Do it');
      for (const [tool, args] of [['write', { filePath: '/b/x' }], ['apply_patch', { patchText: '' }], ['mcp_put', {}],
        ['bash', { command: 'x' }], ['task', { subagent_type: 'general', prompt: 'About DinoStack dispatch' }]]) {
        assert.equal(await world.call('unknown', tool, args), '');
      }
      assert.deepEqual([sent(), world.lookups], [[], []]);
    },

    async 'an ordinary caller is refused by the command, and only the main chat sees the hint'() {
      const world = chat();
      world.parents.child = 'main';
      answer(DENY);
      assert.equal(await world.call('main', 'write', { filePath: 'x' }), 'release TOKEN');
      assert.equal(await world.call('child', 'edit', { filePath: 'x' }), 'plain reason');
      assert.equal(await world.call('unknown', 'edit', { filePath: 'x' }), 'plain reason');
      assert.deepEqual(sent()[1], {
        harness: 'opencode', message: null, targets: ['x'], cwd: '/a', phase: 'write', session: null, agent: 'child', worker: false,
      });
      answer(ALLOW);
      assert.equal(await world.call('child', 'edit', { filePath: 'x' }), '');
    },

    async 'a valid launch is claimed once by the main chat'() {
      const world = chat();
      answer(ALLOW);
      assert.equal(await world.call('main', 'task', { subagent_type: ROLE, prompt: PROMPT }), '');
      assert.deepEqual(sent(), [{
        harness: 'opencode', message: PROMPT, targets: [], cwd: '/a', phase: 'launch', session: 'main', agent: null, worker: true,
      }]);
      answer(DENY);
      assert.match(await world.call('main', 'task', { subagent_type: ROLE, prompt: PROMPT }), /launch refused: release TOKEN/);
    },

    async 'launches refused before the command runs'() {
      const world = chat();
      world.parents.child = 'main';
      answer(ALLOW);
      for (const [session, args, reason] of [
        ['main', { subagent_type: ROLE, prompt: PROMPT, task_id: 'ses_old' }, /without task_id/],
        ['main', { subagent_type: 'general', prompt: PROMPT, task_id: 'ses_old' }, /exact subagent_type/],
        ['main', { subagent_type: 'general', prompt: PROMPT }, /exact subagent_type/],
        ['main', { subagent_type: 'Cross_Repo Engineer', prompt: 'x' }, /exact subagent_type/],
        ['child', { subagent_type: ROLE, prompt: PROMPT }, /only the main chat/],
        ['unknown', { subagent_type: ROLE, prompt: PROMPT }, /only the main chat/],
      ]) {
        assert.match(await world.call(session, 'task', args), reason);
      }
      assert.deepEqual(sent(), []);
    },

    async 'the child is bound from its own first prompt'() {
      const { child } = await worker();
      assert.deepEqual(sent(), [{
        harness: 'opencode', message: PROMPT, targets: [], cwd: '/a', phase: 'link', session: 'main', agent: child, worker: true,
      }]);
    },

    async 'a worker uses only its tools, and its writes need the command'() {
      const { world, child } = await worker({ readRow: () => null });
      answer(DENY);
      sent();
      for (const tool of ['mcp_put', 'list', 'task', 'webfetch', 'skill', 'multiedit', 'patch']) {
        assert.match(await world.call(child, tool, { filePath: '/b/one/x' }), /may use only read, grep/);
      }
      for (const tool of ['read', 'grep', 'glob', 'bash', 'todowrite']) {
        assert.equal(await world.call(child, tool, {}), '');
      }
      assert.deepEqual(sent(), []);
      for (const [tool, args] of [['write', { filePath: 'x' }], ['edit', { filePath: 'x' }], ['apply_patch', { patchText: '*** Add File: x' }]]) {
        assert.match(await world.call(child, tool, args), /refused: plain reason/);
        assert.deepEqual(sent(), [{
          harness: 'opencode', message: null, targets: ['x'], cwd: '/a', phase: 'write', session: 'main', agent: child, worker: true,
        }]);
      }
      answer(ALLOW);
      assert.equal(await world.call(child, 'write', { filePath: 'x' }), '');
    },

    async 'a worker stays a worker: another agent type, a failed lookup, a plugin reload'() {
      const { world, child } = await worker();
      await world.message(child, 'general', 'Now do this');
      assert.match(await world.call(child, 'mcp_put', {}), /may use only/);
      assert.match(await chat().call(child, 'mcp_put', {}), /may use only/);
      const lost = chat();
      const orphan = id();
      await lost.message(orphan, ROLE, PROMPT);
      assert.match(await lost.call(orphan, 'mcp_put', {}), /may use only/);
    },

    async 'without a verdict the worker and the launch are refused, others continue'() {
      const { world, child } = await worker();
      for (const [name, body] of [
        ['crash', 'sys.exit(2)'], ['silent', ''], ['text', 'print("ok")'], ['not a verdict', 'print("{}")'],
        ['truthy', 'print(\'{"allow": 1}\')'], ['no reason', 'print(\'{"allow": false}\')'],
      ]) {
        stub(body);
        assert.match(await world.call(child, 'write', { filePath: 'x' }), /gave no answer/, name);
        assert.match(await world.call('main', 'task', { subagent_type: ROLE, prompt: PROMPT }), /gave no answer/, name);
        assert.equal(await world.call('main', 'write', { filePath: 'x' }), '', name);
      }
      answer(DENY, 1);
      assert.equal(await world.call('main', 'write', { filePath: 'x' }), 'release TOKEN');
      fs.rmSync(script);
      assert.match(await world.call(child, 'write', { filePath: 'x' }), /gave no answer/);
      assert.equal(await world.call('main', 'write', { filePath: 'x' }), '');
    },

    async 'a hanging command is killed at the limit, even when its child keeps the pipe open'() {
      const { world, child } = await worker({ limit: 700 });
      const pid = path.join(home, 'pid');
      stub(`import subprocess\np = subprocess.Popen(["sleep", "5"])\nopen(${JSON.stringify(pid)}, "w").write(str(p.pid))\ntime.sleep(5)`);
      const start = Date.now();
      assert.match(await world.call(child, 'write', { filePath: 'x' }), /gave no answer/);
      assert.ok(Date.now() - start < 3000);
      process.kill(Number(fs.readFileSync(pid, 'utf8')));
    },

    async 'the conductor is told when a worker was never linked'() {
      const { world, child } = await worker();
      const failed = id();
      world.parents[failed] = 'main';
      answer(DENY);
      await world.message(failed, ROLE, PROMPT);
      assert.match(await world.after({ subagent_type: ROLE }, failed), /not linked to its reservation/);
      assert.equal(await world.after({ subagent_type: ROLE }, child), 'done');
      assert.equal(await world.after({ subagent_type: 'general' }, 'x'), 'done');
    },

    async 'a background launch is reported unlinked only when its link failed'() {
      const world = chat({ limit: 3000 });
      const launch = { subagent_type: ROLE, prompt: PROMPT, background: true };
      for (const [line, expected] of [[ALLOW, /^done$/], [DENY, /not linked to its reservation/]]) {
        for (const returnsFirst of [true, false]) {
          const child = id();
          world.parents[child] = 'main';
          stub(`time.sleep(0.3)\nprint(${JSON.stringify(line)}, flush=True)`);
          const prompt = () => world.message(child, ROLE, PROMPT);
          const started = returnsFirst ? null : prompt();
          const result = world.after(launch, child);
          await (started ?? prompt());
          assert.match(await result, expected);
        }
      }
      assert.match(await chat({ limit: 100 }).after(launch, id()), /not linked to its reservation/);
    },

    async 'the marker names this session and process'() {
      assert.deepEqual(await chat().env({ sessionID: 'ses_x' }), {
        DINOSTACK_OPENCODE_SESSION: 'ses_x', DINOSTACK_OPENCODE_GUARD: `1:ses_x:${process.pid}`,
      });
      assert.deepEqual(await chat().env({}), {});
    },
  };

  let failed = 0;
  for (const [name, run] of Object.entries(cases)) {
    try {
      sent();
      await run();
      console.log(`  ok - ${name}`);
    } catch (error) {
      failed += 1;
      console.error(`  FAIL - ${name}\n${error.stack}`);
    }
  }
  fs.rmSync(home, { recursive: true, force: true });
  console.log(`${Object.keys(cases).length - failed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}

main();
