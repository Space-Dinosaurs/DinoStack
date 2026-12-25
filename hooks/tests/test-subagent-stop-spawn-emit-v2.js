#!/usr/bin/env node
/**
 * DS-246 telemetry v2 tests for hooks/subagent-stop-spawn-emit.js and
 * hooks/pre-tool-use-spawn-emit.js. Hook-level cases drive the REAL hooks as
 * subprocesses against temp fixtures; run-boundary cases also call the
 * exported scanTranscript() in-process.
 *
 *   Tier  a `Tier: 4` prompt resolved to opus records requested_tier 4,
 *         resolved_tier 3 and the opus model; with no Tier: line the request
 *         comes from tool_input.model, else null; malformed Tier: values
 *         and an unanchored earlier mention do not count; malformed input
 *         exits 0 and writes nothing.
 *   Role  with neither, the frontmatter `model:` of the agent whose `name:`
 *         is the subagent_type supplies it (each .claude/agents from cwd up to
 *         the repo root, closest first, then the config dir's agents/, with
 *         subfolders scanned); files with no name/description or an invalid
 *         name, inherit, missing, garbage, unreadable and FIFO files are null
 *         and exit 0, files Claude Code loads are read, and crafted 64 KiB
 *         heads read in under 100 ms; a Tier: line and a model param still
 *         win.
 *   QA 1  worktree cwd -> spawn_complete lands in the primary checkout's
 *         events.jsonl, nothing in the worktree's.
 *   QA 2  agent_type '' / absent with no sidecar -> no row, exit 0
 *         (no start consumed); an unresolvable real stop still emits a
 *         spawn_complete whose tokens_note names the tiers tried; a
 *         following engineer stop pairs by tool_use_id.
 *   QA 3  tokens == an independent python per-message.id dedupe with the
 *         5m/1h split; model is the resolved transcript id (not the sidecar
 *         alias, never <synthetic>), under a non-default CLAUDE_CONFIG_DIR
 *         and a worktree cwd resolved through the parent-session path.
 *   QA 4  task_id for architect/skeptic/qa-engineer/engineer spawns from a
 *         Skill invocation, a slash invocation with prose, and batch-state;
 *         veto and expiry notes after a plain-text ticket switch; the stop
 *         copies task_id from its paired start.
 *   QA 7a a resumed agent's 2nd stop: run_index 2, pair_method resume, wall
 *         from the resume boundary, run-only run_tokens; a mid-run
 *         compaction summary leaves run_index 1 with wall from the start; a
 *         qa-engineer FAIL run then PASS run each emit qa_result + task_id.
 *   Step 8 boundary cases (image-only, coordinator message, null-stop
 *         resume, cut-off re-prompt, no transcript), BLOCKED qa result,
 *         indented result lines, readRoundState primary-root fallback.
 *   Race  the final assistant record lands after SubagentStop fires:
 *         tokens wait for it (bounded, else a `partial` tokens_note);
 *         Skeptic/QA parse payload.last_assistant_message first, the
 *         transcript only when it is absent; sign-off drift forms.
 *   Worktree  an isolated agent's row carries the folder's branch, commit and
 *         whether it is unchanged since CLAUDE_BASE; a hanging git does not
 *         cost a Skeptic its row.
 *
 * Run with: node hooks/tests/test-subagent-stop-spawn-emit-v2.js
 */

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn, spawnSync } = require('child_process');

const stopHook = path.resolve(__dirname, '..', 'subagent-stop-spawn-emit.js');
const startHook = path.resolve(__dirname, '..', 'pre-tool-use-spawn-emit.js');
const {
  scanTranscript, scanTranscriptSettled, parseQaResult, parseSkepticSignoff, isInternalAgent,
} = require(stopHook);
const { tierOfModel, requestedTierOf, agentDefaultModel } = require(path.resolve(__dirname, '..', 'lib', 'spawn-events.js'));

let passed = 0;
let failed = 0;

function assert(condition, message) {
  if (condition) {
    console.log(`  PASS: ${message}`);
    passed++;
  } else {
    console.error(`  FAIL: ${message}`);
    failed++;
  }
}

const NOW = Date.now();
const at = (secondsAgo) => new Date(NOW - secondsAgo * 1000).toISOString();

function usage(input, output, cacheRead, c5m, c1h) {
  return {
    input_tokens: input, output_tokens: output, cache_read_input_tokens: cacheRead,
    cache_creation_input_tokens: c5m + c1h,
    cache_creation: { ephemeral_5m_input_tokens: c5m, ephemeral_1h_input_tokens: c1h },
  };
}

/** One assistant chunk. opts: text, tool (bool), stop, u (usage), model. */
function asst(secondsAgo, id, opts = {}) {
  const content = [];
  if (opts.text) content.push({ type: 'text', text: opts.text });
  if (opts.tool) content.push({ type: 'tool_use', id: `tu_${id}`, name: 'Bash', input: {} });
  if (!content.length) content.push({ type: 'thinking', thinking: '' });
  return {
    type: 'assistant', timestamp: at(secondsAgo), attributionAgent: opts.agent,
    message: {
      id, role: 'assistant', model: opts.model || 'claude-opus-5-20260901',
      stop_reason: opts.stop === undefined ? null : opts.stop, content,
      usage: opts.u || usage(1, 1, 0, 0, 0),
    },
  };
}
const userText = (secondsAgo, text, extra = {}) => Object.assign(
  { type: 'user', timestamp: at(secondsAgo), message: { role: 'user', content: text } }, extra);
const toolResult = (secondsAgo) => ({
  type: 'user', timestamp: at(secondsAgo),
  message: { role: 'user', content: [{ type: 'tool_result', tool_use_id: 'x', content: 'ok' }] },
});

function mkdtemp(prefix) {
  return fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), prefix)));
}

function cleanup(dir) {
  try { fs.rmSync(dir, { recursive: true, force: true }); } catch (_) { /* ignore */ }
}

function git(cwd, args) {
  return spawnSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.com', ...args], { cwd, encoding: 'utf8' });
}

/**
 * A sandbox: project root (plain dir, or a main checkout + linked worktree
 * when gitWorktree), a non-default config dir, and a parent-session
 * transcript directory OUTSIDE <config>/projects/<hash(cwd)> so only the
 * parent_session tier can find subagent files.
 */
function sandbox(sessionId, gitWorktree) {
  const tmp = mkdtemp('ae-v2-');
  const configDir = path.join(tmp, 'alt-config');
  const parentDir = path.join(configDir, 'projects', '-somewhere-else');
  fs.mkdirSync(path.join(parentDir, sessionId, 'subagents'), { recursive: true });
  const parentTranscript = path.join(parentDir, `${sessionId}.jsonl`);
  fs.writeFileSync(parentTranscript, '');
  let main = path.join(tmp, 'proj');
  let cwd = main;
  fs.mkdirSync(main);
  if (gitWorktree) {
    git(main, ['init', '-q']);
    git(main, ['commit', '-q', '--allow-empty', '-m', 'init']);
    cwd = path.join(tmp, 'wt');
    git(main, ['worktree', 'add', '-q', cwd, '-b', 'wt']);
  }
  return { tmp, configDir, parentDir, parentTranscript, main, cwd, sessionId };
}

function writeSub(sb, agentId, records, sidecar) {
  const dir = path.join(sb.parentDir, sb.sessionId, 'subagents');
  if (records) {
    fs.writeFileSync(path.join(dir, `agent-${agentId}.jsonl`), records.map((r) => JSON.stringify(r)).join('\n') + '\n');
  }
  if (sidecar) fs.writeFileSync(path.join(dir, `agent-${agentId}.meta.json`), JSON.stringify(sidecar));
  return path.join(dir, `agent-${agentId}.jsonl`);
}

function env(sb) {
  return Object.assign({}, process.env, { CLAUDE_CONFIG_DIR: sb.configDir, AGENTIC_CONFIG_DIR: '' });
}

function runStop(sb, agentId, extra = {}) {
  const payload = Object.assign({
    cwd: sb.cwd, session_id: sb.sessionId, agent_id: agentId, agent_type: 'engineer',
    transcript_path: sb.parentTranscript, hook_event_name: 'SubagentStop',
  }, extra);
  return spawnSync('node', [stopHook], { input: JSON.stringify(payload), cwd: sb.cwd, env: env(sb), encoding: 'utf8', timeout: 15000 });
}

function runStart(sb, toolUseId, subagentType, description, prompt = 'p', model) {
  const payload = {
    tool_name: 'Agent', cwd: sb.cwd, session_id: sb.sessionId, tool_use_id: toolUseId,
    transcript_path: sb.parentTranscript,
    tool_input: { subagent_type: subagentType, description, prompt, ...(model ? { model } : {}) },
  };
  return spawnSync('node', [startHook], { input: JSON.stringify(payload), cwd: sb.cwd, env: env(sb), encoding: 'utf8', timeout: 15000 });
}

function eventsAt(root) {
  const p = path.join(root, '.agentic', 'events.jsonl');
  if (!fs.existsSync(p)) return [];
  return fs.readFileSync(p, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
}

function seed(root, rows) {
  fs.mkdirSync(path.join(root, '.agentic'), { recursive: true });
  fs.appendFileSync(path.join(root, '.agentic', 'events.jsonl'), rows.map((r) => JSON.stringify(r)).join('\n') + '\n');
}

function hookStart(sessionId, spawnId, agent, secondsAgo, toolUseId, taskId = null) {
  return {
    ts: at(secondsAgo), phase: 'hook', event: 'spawn_start', agent, task_id: taskId,
    data: { source: 'hook', telemetry_v: 2, session_uuid: sessionId, spawn_id: spawnId, tool_use_id: toolUseId },
  };
}

function hookComplete(sessionId, spawnId, agent, secondsAgo) {
  return {
    ts: at(secondsAgo), phase: 'hook', event: 'spawn_complete', agent, task_id: null,
    data: { source: 'hook', telemetry_v: 2, session_uuid: sessionId, paired_spawn_id: spawnId, run_index: 1 },
  };
}

const last = (rows, event) => rows.filter((e) => e.event === event).pop();
// The stop hook times a run on its own clock, so the expected wall is the
// fixture's at() offset plus the time this file ran before the hook did:
// bound it by Date.now() taken just before and after the hook call.
const wallFrom = (x, secondsAgo, beforeMs, afterMs) => typeof x === 'number'
  && x >= secondsAgo + (beforeMs - NOW) / 1000 - 1 && x <= secondsAgo + (afterMs - NOW) / 1000 + 1;

// ---------------------------------------------------------------------------
console.log('\nQA 1: a worktree SubagentStop lands in the primary checkout');
{
  const sb = sandbox('sess-qa1', true);
  seed(sb.main, [hookStart(sb.sessionId, 'sp1', 'engineer', 30, 'toolu_qa1')]);
  writeSub(sb, 'aqa1', [asst(20, 'm1', { text: 'done', stop: 'end_turn' })], { agentType: 'engineer', toolUseId: 'toolu_qa1' });
  const mainBefore = eventsAt(sb.main).length;
  const wtBefore = eventsAt(sb.cwd).length;
  runStop(sb, 'aqa1');
  const mainAfter = eventsAt(sb.main);
  console.log(`    evidence: main events.jsonl lines ${mainBefore} -> ${mainAfter.length}; worktree ${wtBefore} -> ${eventsAt(sb.cwd).length}`);
  assert(mainAfter.length === mainBefore + 1 && mainAfter[mainAfter.length - 1].event === 'spawn_complete',
    'exactly one spawn_complete appended to the MAIN checkout events.jsonl');
  assert(!fs.existsSync(path.join(sb.cwd, '.agentic', 'events.jsonl')), "nothing written to the worktree's events.jsonl");
  const c = last(mainAfter, 'spawn_complete');
  assert(c.data.paired_spawn_id === 'sp1' && c.data.pair_method === 'tool_use_id',
    `pairs to the main-root start by tool_use_id (got ${c.data.paired_spawn_id}/${c.data.pair_method})`);
  assert(c.data.telemetry_v === 2, 'row is telemetry_v 2');
  cleanup(sb.tmp);
}

// ---------------------------------------------------------------------------
console.log('\nTier: a Tier 4 request that resolved to opus');
{
  const sb = sandbox('sess-tier', false);
  runStart(sb, 'toolu_tier', 'skeptic', 'review', 'Risk: Elevated - auth\nTier: 4 (resolved: opus - fable not allowed)\nReview the diff.');
  writeSub(sb, 'atier', [asst(5, 'm1', { text: 'done', stop: 'end_turn', model: 'claude-opus-4-8' })],
    { agentType: 'skeptic', toolUseId: 'toolu_tier' });
  runStop(sb, 'atier', { agent_type: 'skeptic' });
  const rows = eventsAt(sb.main);
  const s = last(rows, 'spawn_start');
  const c = last(rows, 'spawn_complete');
  assert(s.data.requested_tier === 4, `spawn_start records requested_tier 4 (got ${s.data.requested_tier})`);
  assert(c.data.paired_spawn_id === s.data.spawn_id && c.data.requested_tier === 4 && c.data.resolved_tier === 3
    && c.data.model === 'claude-opus-4-8',
  `spawn_complete records requested_tier 4, resolved_tier 3, model opus (got ${JSON.stringify([c.data.requested_tier, c.data.resolved_tier, c.data.model])})`);
  runStart(sb, 'toolu_fable', 'skeptic', 'review', 'Review the diff.', 'fable');
  writeSub(sb, 'afable', [asst(4, 'm2', { text: 'done', stop: 'end_turn', model: 'claude-opus-4-8' })],
    { agentType: 'skeptic', toolUseId: 'toolu_fable' });
  runStop(sb, 'afable', { agent_type: 'skeptic' });
  const f = last(eventsAt(sb.main), 'spawn_complete');
  assert(f.data.requested_tier === 4 && f.data.resolved_tier === 3 && f.data.model === 'claude-opus-4-8',
    `no Tier: line, model fable, resolved opus -> 4/3/opus (got ${JSON.stringify([f.data.requested_tier, f.data.resolved_tier, f.data.model])})`);
  runStart(sb, 'toolu_notier', 'engineer', 'impl', 'no tier line here');
  writeSub(sb, 'anotier', [asst(3, 'm3', { text: 'done', stop: 'end_turn', model: 'claude-opus-4-8' })],
    { agentType: 'engineer', toolUseId: 'toolu_notier' });
  runStop(sb, 'anotier', { agent_type: 'engineer' });
  const n = last(eventsAt(sb.main), 'spawn_complete');
  assert(last(eventsAt(sb.main), 'spawn_start').data.requested_tier === null && n.data.requested_tier === null
    && n.data.resolved_tier === 3,
  `no Tier: line and no model -> requested_tier null, resolved_tier 3 (got ${JSON.stringify([n.data.requested_tier, n.data.resolved_tier])})`);

  const before = eventsAt(sb.main).length;
  const badStart = spawnSync('node', [startHook], { input: '{not json', cwd: sb.cwd, env: env(sb), encoding: 'utf8', timeout: 15000 });
  const badStop = spawnSync('node', [stopHook], { input: '{not json', cwd: sb.cwd, env: env(sb), encoding: 'utf8', timeout: 15000 });
  assert(badStart.status === 0 && badStop.status === 0 && badStart.stdout === '' && eventsAt(sb.main).length === before,
    `malformed stdin: both hooks exit 0, no stdout, no row (status ${badStart.status}/${badStop.status})`);
  runStart(sb, 'toolu_badtier', 'engineer', 'impl', 'Tier: four', 42);
  const b = last(eventsAt(sb.main), 'spawn_start');
  const keys = Object.keys(s.data).sort().join(',');
  assert(b.data.requested_tier === null && Object.keys(b.data).sort().join(',') === keys && b.data.tokens_note === 'unavailable (harness)',
    `non-string model and unparseable Tier: -> requested_tier null, same field set as a normal start (got ${b.data.requested_tier})`);
  cleanup(sb.tmp);
}
assert(tierOfModel('claude-fable-5-1') === 4 && tierOfModel('sonnet') === 2 && tierOfModel('claude-haiku-4-5') === 1
  && tierOfModel('gpt-5') === null && tierOfModel(null) === null, 'tierOfModel maps model families and nulls the rest');
for (const [prompt, model, want, label] of [
  ['Tier: 44', null, null, 'Tier: 44'], ['Tier: 0', null, null, 'Tier: 0'], ['Tier: 3.5', null, null, 'Tier: 3.5'],
  ['Tier: 44', 'opus', 3, 'Tier: 44 falls through to the model'],
  ['Risk: Elevated\n**Tier:** 4 (role default)', null, 4, '**Tier:** 4'],
  ['- Tier: 2 (small-unit nudge)', null, 2, '- Tier: 2'],
  ['  Tier: 3', 'haiku', 3, 'indented Tier: 3 beats the model param'],
  ['The old brief said `Tier: 2` here.\nTier: 4 (resolved: opus)', null, 4, 'an unanchored earlier Tier: 2 loses to the anchored line'],
  ['Tier: 1\nTier: 4', null, 1, 'the first anchored line wins'],
  ['Tier:3', null, 3, 'Tier:3 without a space'],
  ['NotTier: 4', null, null, 'NotTier: 4 is not a declaration'],
  ['1. Tier: 4', null, 4, 'a numbered-list 1. Tier: 4'],
  ['2) Tier: 2 - small unit', null, 2, 'a 2) marker with a ` -` annotation'],
  ['Tier: 3 or above is required for this review.', null, null, 'prose Tier: 3 or above'],
  ['Tier: 3 or above is required.\nTier: 4 (resolved: opus - fable not allowed)', null, 4, 'prose then a declaration -> the declaration'],
  ['Tier: 2-ish', null, null, 'Tier: 2-ish is not a declaration'],
  ['Tier: 2   \nrest', null, 2, 'trailing spaces then end of line'],
  ['Tier: 3\r\nrest', null, 3, 'a CRLF line end'],
  ['Tier: 3. Risk: Elevated - auth', null, 3, 'Tier: 3. followed by more text'],
  ['Tier: 3.', null, 3, 'Tier: 3. at end of line'],
  ['**Tier: 3**', null, 3, '**Tier: 3** bold around the whole declaration'],
  ['Tier: 3, mandated review', null, 3, 'Tier: 3, with a comma'],
  ['Tier: 3; why', null, 3, 'Tier: 3; with a semicolon'],
  ['Tier: 3: why', null, 3, 'Tier: 3: with a colon'],
  ['Tier: 3(why)', null, 3, 'Tier: 3( with no space'],
  ['Tier: 3 opus', null, 3, 'Tier: 3 followed by a model word'],
  ['Tier: 3 \u2014 reason', null, 3, 'an em-dash annotation'],
  ['Tier: 3\u2014reason', null, 3, 'an em dash with no space'],
  ['Tier: 3 \u2013 reason', null, 3, 'an en-dash annotation'],
  ['Tier: 3-', null, 3, 'a trailing hyphen'],
  ['Tier: 3 Or above', null, null, 'capitalized Or above'],
  ['Tier: 3 and above', null, null, 'Tier: 3 and above'],
  ['Tier: 3 above', null, null, 'Tier: 3 above'],
  ['Tier: 3 below', null, null, 'Tier: 3 below'],
  ['Tier: 3+', null, null, 'Tier: 3+ is a floor'],
  ['Tier: 3-4', null, null, 'Tier: 3-4 is a range'],
  ['Tier: 3x', null, null, 'Tier: 3x'],
  ['Tier: 3 OR above', null, null, 'upper-case OR above'],
  ['Tier: 3 AND ABOVE', null, null, 'upper-case AND ABOVE'],
  ['Tier: 3 BELOW', null, null, 'upper-case BELOW'],
  ['Tier: 3 and Risk: Elevated', null, 3, 'and starting a Risk: field'],
  ['Tier: 3 and risk-class: high', null, 3, 'and starting a hyphenated field'],
  ['Tier: 3 and above: required', null, null, 'and above followed by a colon'],
  ['Tier: 3 and Above: x', null, null, 'and Above followed by a colon'],
  ['Tier: 3 AND BELOW: x', null, null, 'AND BELOW followed by a colon'],
  ['Tier: 3 and higher: x', null, null, 'and higher followed by a colon'],
  ['Tier: 3 and LOWER: x', null, null, 'and LOWER followed by a colon'],
  ['Tier: 3 and aboveboard: x', null, 3, 'and starting a field that only begins with a floor word'],
  ['Tier: 3-opus', null, 3, 'Tier: 3-opus'],
  ['Tier: 4-Fable', null, 4, 'Tier: 4-Fable'],
  ['Tier: 2-sonnet (role default)', null, 2, 'Tier: 2-sonnet with an annotation'],
  ['Tier: 1-HAIKU', null, 1, 'Tier: 1-HAIKU'],
  ['Tier: 3-opusx', null, null, 'Tier: 3-opusx is not a model word'],
]) {
  const got = requestedTierOf(prompt, model).tier;
  assert(got === want, `requestedTierOf ${label} -> ${want} (got ${got})`);
}
for (const [args, want, label] of [
  [['Tier: 2', 'opus', 'haiku'], { tier: 2, source: 'prompt' }, 'a Tier: line beats the model param and the role default'],
  [['p', 'haiku', 'opus'], { tier: 1, source: 'model_param' }, 'the model param beats the role default'],
  [['p', 'inherit', 'opus'], { tier: 3, source: 'role_default' }, 'an unmapped model param falls to the role default'],
  [['p', undefined, 'sonnet'], { tier: 2, source: 'role_default' }, 'the role default alone'],
  [['p', undefined, 'inherit'], { tier: null, source: null }, 'role default inherit -> null'],
  [['p', undefined, null], { tier: null, source: null }, 'no source -> null'],
]) {
  const got = requestedTierOf(...args);
  assert(got.tier === want.tier && got.source === want.source, `requestedTierOf ${label} (got ${JSON.stringify(got)})`);
}

// ---------------------------------------------------------------------------
console.log('\nQA 2: internal agents, unresolvable stops, then a real pairing');
{
  const sb = sandbox('sess-qa2', false);
  seed(sb.main, [hookStart(sb.sessionId, 'spE', 'engineer', 60, 'toolu_eng')]);
  const before = eventsAt(sb.main).length;
  const int1 = runStop(sb, 'internal1', { agent_type: '' });
  const afterInt1 = eventsAt(sb.main).length;
  const int2 = runStop(sb, 'internal2', { agent_type: undefined });
  const afterInt2 = eventsAt(sb.main).length;
  assert(int1.status === 0 && afterInt1 === before, `agent_type '' with no sidecar -> exit 0, no row (status ${int1.status}, lines ${before} -> ${afterInt1})`);
  assert(int2.status === 0 && afterInt2 === before, `absent agent_type with no sidecar -> exit 0, no row (status ${int2.status}, lines ${before} -> ${afterInt2})`);
  runStop(sb, 'lost1', { agent_type: 'investigator' });
  writeSub(sb, 'eng1', [asst(10, 'm1', { text: 'ok', stop: 'end_turn' })], { agentType: 'engineer', toolUseId: 'toolu_eng' });
  runStop(sb, 'eng1', { agent_type: 'engineer' });
  const rows = eventsAt(sb.main).slice(1);
  console.log(`    evidence: ${JSON.stringify(rows.map((r) => [r.event, r.agent, r.data.reason || r.data.tokens_note || r.data.paired_spawn_id]))}`);
  assert(rows.length === 2, `two rows appended (got ${rows.length})`);
  assert(rows[0].event === 'spawn_complete' && rows[0].agent === 'investigator' && rows[0].data.paired_spawn_id === null
    && /transcript not found; tried: parent_session, cwd_hash, scan/.test(rows[0].data.tokens_note)
    && /tried:/.test(rows[0].data.model_note),
  `unresolvable real stop still emits spawn_complete with the tiers tried (got ${rows[0].data.tokens_note})`);
  assert(rows[1].event === 'spawn_complete' && rows[1].data.paired_spawn_id === 'spE' && rows[1].data.pair_method === 'tool_use_id',
    'the following engineer stop pairs by tool_use_id - the internal stops consumed no start');
  cleanup(sb.tmp);
}
assert(isInternalAgent({ agent_type: null }, null) === true, 'isInternalAgent: null agent_type counts as empty');
assert(isInternalAgent({ agent_type: '' }, '/x/agent-a.meta.json') === false, 'isInternalAgent: a sidecar makes it real');

// ---------------------------------------------------------------------------
console.log('\nQA 3: deduped tokens, 5m/1h split and resolved model');
{
  const sb = sandbox('sess-qa3', true);
  seed(sb.main, [hookStart(sb.sessionId, 'sp3', 'engineer', 120, 'toolu_qa3')]);
  const transcript = writeSub(sb, 'aqa3', [
    asst(110, 'msg_a', { model: '<synthetic>', u: usage(0, 0, 0, 0, 0) }),
    asst(100, 'msg_b', { u: usage(3, 5, 1000, 200, 300) }),
    asst(99, 'msg_b', { tool: true, u: usage(3, 5, 1000, 200, 300) }),
    asst(98, 'msg_b', { tool: true, stop: 'tool_use', u: usage(3, 405, 1000, 200, 300) }),
    toolResult(97),
    asst(90, 'msg_c', { text: 'done', stop: 'end_turn', u: usage(2, 50, 1500, 40, 0) }),
  ], { agentType: 'engineer', toolUseId: 'toolu_qa3', model: 'opus' });
  runStop(sb, 'aqa3');
  const c = last(eventsAt(sb.main), 'spawn_complete');
  const py = spawnSync('python3', ['-c', `
import json,sys
last={}
for line in open(sys.argv[1]):
    r=json.loads(line)
    if r.get('type')!='assistant': continue
    m=r['message']; u=m.get('usage')
    if u: last[m['id']]=u
t=dict(input=0,output=0,cache_creation=0,cache_read=0,cache_creation_5m=0,cache_creation_1h=0)
for u in last.values():
    t['input']+=u['input_tokens']; t['output']+=u['output_tokens']
    t['cache_read']+=u['cache_read_input_tokens']; t['cache_creation']+=u['cache_creation_input_tokens']
    t['cache_creation_5m']+=u['cache_creation']['ephemeral_5m_input_tokens']
    t['cache_creation_1h']+=u['cache_creation']['ephemeral_1h_input_tokens']
print(json.dumps(t,sort_keys=True))`, transcript], { encoding: 'utf8' });
  const expected = JSON.parse(py.stdout);
  const got = c.data.tokens || {};
  const gotSorted = JSON.stringify(Object.keys(got).sort().reduce((o, k) => { o[k] = got[k]; return o; }, {}));
  console.log(`    evidence: hook tokens ${gotSorted}; python ${JSON.stringify(expected)}; model ${c.data.model} (${c.data.model_source}); transcript_source ${c.data.transcript_source}`);
  assert(gotSorted === JSON.stringify(expected), 'hook tokens equal the independent python per-message.id recomputation');
  assert(got.output === 455 && got.cache_read === 2500, 'the repeated msg_b usage counted once (output 405 + 50)');
  assert(c.data.model === 'claude-opus-5-20260901' && c.data.model_source === 'transcript',
    'model is the resolved transcript id, not the sidecar alias "opus" or <synthetic>');
  assert(c.data.transcript_source === 'parent_session', 'transcript found via the parent-session path under a worktree cwd');
  cleanup(sb.tmp);
}

// ---------------------------------------------------------------------------
console.log('\nQA 4: task_id for every spawn type, and the staleness guards');
{
  const sb = sandbox('sess-qa4', false);
  const tr = (records) => fs.appendFileSync(sb.parentTranscript, records.map((r) => JSON.stringify(r)).join('\n') + '\n');
  const agentUse = (id, description) => ({
    type: 'assistant', timestamp: at(1),
    message: { role: 'assistant', content: [{ type: 'tool_use', id, name: 'Agent', input: { description } }] },
  });
  tr([{ type: 'assistant', timestamp: at(50), message: { role: 'assistant', content: [
    { type: 'tool_use', id: 'toolu_skill', name: 'Skill', input: { skill: 'ds-implement-ticket', args: 'AUT-983' } }] } }]);
  const types = ['architect', 'skeptic', 'qa-engineer', 'engineer'];
  for (const t of types) {
    tr([agentUse(`tu_${t}`, `${t} pass`)]);
    runStart(sb, `tu_${t}`, t, `${t} pass`);
  }
  let starts = eventsAt(sb.main).filter((e) => e.event === 'spawn_start');
  console.log(`    evidence (Skill): ${JSON.stringify(starts.map((e) => [e.agent, e.task_id, e.data.task_id_source]))}`);
  assert(starts.length === 4 && starts.every((e) => e.task_id === 'AUT-983' && e.data.task_id_source === 'invocation'
    && e.data.telemetry_v === 2), 'Skill invocation: all four spawn types carry task_id AUT-983 (invocation)');

  tr([userText(40, '<command-name>/ds-implement-ticket</command-name>\n<command-args>AUT-990 and keep the diff small</command-args>')]);
  runStart(sb, 'tu_slash', 'engineer', 'implement');
  tr([agentUse('tu_switch', 'AUT-991 architect')]);
  runStart(sb, 'tu_switch', 'architect', 'AUT-991 architect');
  tr([agentUse('tu_after', 'Skeptic review')]);
  runStart(sb, 'tu_after', 'skeptic', 'Skeptic review');
  fs.writeFileSync(path.join(sb.main, '.agentic', 'batch-state.json'), JSON.stringify({
    session_id: sb.sessionId, status: 'active', tickets: [{ ticket_id: 'AUT-995', status: 'in_progress' }],
  }));
  runStart(sb, 'tu_batch', 'qa-engineer', 'QA');
  starts = eventsAt(sb.main).filter((e) => e.event === 'spawn_start').slice(4);
  console.log(`    evidence (slash/veto/expiry/batch): ${JSON.stringify(starts.map((e) => [e.agent, e.task_id, e.data.task_id_source, e.data.task_id_note || null]))}`);
  assert(starts[0].task_id === 'AUT-990' && starts[0].data.task_id_source === 'invocation', 'slash invocation with trailing prose resolves');
  assert(starts[1].task_id === null && starts[1].data.task_id_note === 'invocation_vetoed:AUT-991', 'a spawn naming only another key is vetoed');
  assert(starts[2].task_id === null && starts[2].data.task_id_note === 'invocation_expired:AUT-991', 'a later keyless spawn is expired');
  assert(starts[3].task_id === 'AUT-995' && starts[3].data.task_id_source === 'batch_state', 'active batch-state wins');

  writeSub(sb, 'aarch', [asst(5, 'm1', { text: 'plan', stop: 'end_turn' })], { agentType: 'architect', toolUseId: 'tu_architect', description: 'architect pass' });
  runStop(sb, 'aarch', { agent_type: 'architect' });
  const c = last(eventsAt(sb.main), 'spawn_complete');
  assert(c.task_id === 'AUT-983' && c.data.task_id_source === 'paired_start', 'the stop copies task_id from its paired start');
  cleanup(sb.tmp);
}

// ---------------------------------------------------------------------------
console.log('\nQA 7a: resumed runs, compaction, and per-run QA results');
{
  const sb = sandbox('sess-qa7', false);
  // Run 1: start 300s ago, first stop recorded 200s ago. Run 2 resumes at
  // 60s ago; idle time 200s..60s must not count toward run 2's wall.
  seed(sb.main, [
    hookStart(sb.sessionId, 'spR', 'engineer', 300, 'toolu_res', 'AUT-7'),
    hookComplete(sb.sessionId, 'spR', 'engineer', 200),
  ]);
  writeSub(sb, 'ares', [
    userText(299, 'initial brief'),
    asst(290, 'r1a', { tool: true, stop: 'tool_use', u: usage(10, 10, 100, 50, 0) }),
    toolResult(285),
    asst(205, 'r1b', { text: 'run 1 done', stop: 'end_turn', u: usage(10, 20, 200, 0, 0) }),
    userText(60, 'please also fix X', { isMeta: true }),
    asst(40, 'r2a', { text: 'run 2 done', stop: 'end_turn', u: usage(5, 7, 300, 0, 25) }),
  ], { agentType: 'engineer', toolUseId: 'toolu_res' });
  const beforeRes = Date.now();
  runStop(sb, 'ares');
  const afterRes = Date.now();
  const c = last(eventsAt(sb.main), 'spawn_complete');
  console.log(`    evidence: run_index ${c.data.run_index}, pair_method ${c.data.pair_method}, run_start_ts ${c.data.run_start_ts}, wall ${c.data.wall_seconds}, run_tokens ${JSON.stringify(c.data.run_tokens)}, task_id ${c.task_id}`);
  assert(c.data.run_index === 2 && c.data.pair_method === 'resume', 'second stop: run_index 2, pair_method resume');
  assert(c.data.run_start_ts === at(60), 'run_start_ts is the resume boundary');
  assert(wallFrom(c.data.wall_seconds, 60, beforeRes, afterRes),
    `wall measured from the resume boundary (60s + ${(beforeRes - NOW) / 1000}s elapsed, got ${c.data.wall_seconds})`);
  assert(c.data.run_tokens && c.data.run_tokens.output === 7 && c.data.run_tokens.cache_creation_1h === 25
    && c.data.tokens.output === 37, 'run_tokens holds run 2 only; tokens stays cumulative');
  assert(c.task_id === 'AUT-7', 'task_id copied from the paired start');
  cleanup(sb.tmp);
}
{
  const sb = sandbox('sess-qa7c', false);
  seed(sb.main, [hookStart(sb.sessionId, 'spC', 'engineer', 120, 'toolu_cmp')]);
  writeSub(sb, 'acmp', [
    userText(119, 'brief'),
    asst(110, 'c1', { tool: true, stop: 'tool_use' }),
    toolResult(100),
    userText(95, 'This session is being continued from a previous conversation...', { isCompactSummary: true }),
    asst(80, 'c2', { text: 'done', stop: 'end_turn' }),
  ], { agentType: 'engineer', toolUseId: 'toolu_cmp' });
  const beforeCmp = Date.now();
  runStop(sb, 'acmp');
  const afterCmp = Date.now();
  const c = last(eventsAt(sb.main), 'spawn_complete');
  console.log(`    evidence (compaction): run_index ${c.data.run_index}, run_start_ts ${c.data.run_start_ts}, wall ${c.data.wall_seconds}`);
  assert(c.data.run_index === 1 && c.data.run_start_ts === at(120) && wallFrom(c.data.wall_seconds, 120, beforeCmp, afterCmp),
    'a mid-run compaction summary does not start a run: run_index 1, wall from the start');
  cleanup(sb.tmp);
}
{
  const sb = sandbox('sess-qa7q', false);
  fs.appendFileSync(sb.parentTranscript, JSON.stringify(userText(400,
    '<command-name>/ds-implement-ticket</command-name><command-args>AUT-42</command-args>')) + '\n');
  runStart(sb, 'toolu_qa', 'qa-engineer', 'QA pass');
  const sub = writeSub(sb, 'aqa', [
    userText(300, 'verify'),
    asst(250, 'q1', { stop: 'end_turn', text: 'Report.\n```yaml\nresult: FAIL\ncriteria:\n  - id: 1\n    result: PASS\nblocking_count: 2\n```' }),
  ], { agentType: 'qa-engineer', toolUseId: 'toolu_qa' });
  runStop(sb, 'aqa', { agent_type: 'qa-engineer' });
  // The resume happens after the first stop was recorded, in real time.
  const later = (ms) => ({ timestamp: new Date(Date.now() + ms).toISOString() });
  fs.appendFileSync(sub, [
    Object.assign(userText(0, 'fixed, re-verify', { isMeta: true }), later(0)),
    Object.assign(asst(0, 'q2', { stop: 'end_turn', text: '```yaml\nresult: PASS\ncriteria:\n  - id: 1\n    result: FAIL\nblocking_count: 0\n```' }), later(1)),
  ].map((r) => JSON.stringify(r)).join('\n') + '\n');
  runStop(sb, 'aqa', { agent_type: 'qa-engineer' });
  const qa = eventsAt(sb.main).filter((e) => e.event === 'spawn_complete');
  console.log(`    evidence: ${JSON.stringify(qa.map((e) => [e.agent, e.task_id, e.data.run_index, e.data.qa_result, e.data.qa_blocking_count]))}`);
  assert(qa.length === 2, 'two qa-engineer runs, two spawn_complete rows');
  assert(qa[0].data.qa_result === 'FAIL' && qa[0].data.qa_blocking_count === 2 && qa[0].data.run_index === 1,
    'run 1 records FAIL with blocking_count 2 (indented criteria results ignored)');
  assert(qa[1].data.qa_result === 'PASS' && qa[1].data.qa_blocking_count === 0 && qa[1].data.run_index === 2,
    "run 2 records PASS from its own text, not run 1's");
  assert(qa.every((e) => e.task_id === 'AUT-42'), 'both runs carry task_id AUT-42');
  cleanup(sb.tmp);
}

// ---------------------------------------------------------------------------
console.log('\nStep 8: run-boundary edge cases (scanTranscript)');
function scanOf(records, priorSecondsAgo) {
  const dir = mkdtemp('ae-v2-scan-');
  const p = path.join(dir, 'agent-x.jsonl');
  fs.writeFileSync(p, records.map((r) => JSON.stringify(r)).join('\n') + '\n');
  const out = scanTranscript(p, priorSecondsAgo === null ? null : at(priorSecondsAgo));
  cleanup(dir);
  return out;
}
{
  const img = scanOf([
    userText(100, 'brief'), asst(90, 'a', { tool: true, stop: 'tool_use' }), toolResult(85),
    userText(84, '[Image: original 100x100, displayed at 100x100.]', { isMeta: true }),
    { type: 'user', timestamp: at(83), message: { role: 'user', content: [{ type: 'image', source: {} }] } },
    asst(70, 'b', { text: 'done', stop: 'end_turn' }),
  ], null);
  assert(img.runStartTs === null && img.lastText === 'done', 'image-only records never start a run');

  const coord = scanOf([
    userText(100, 'brief'), asst(90, 'a', { text: 'finished', stop: 'end_turn' }),
    userText(89, 'The coordinator sent a message while you were working: ...', { isMeta: true }),
    asst(80, 'b', { text: 'ack', stop: 'end_turn' }),
  ], null);
  assert(coord.runStartTs === null && coord.lastText === 'ack', 'end_turn + coordinator message with no prior completion: still run 1');

  const nullStop = scanOf([
    userText(100, 'brief'), asst(90, 'a', { tool: true, stop: 'tool_use' }), toolResult(88),
    asst(80, 'b', { text: 'final answer', stop: null }),
    userText(30, 'resume please', { isMeta: true }),
    asst(20, 'c', { text: 'run 2 answer', stop: 'end_turn', u: usage(1, 9, 0, 0, 0) }),
  ], 70);
  assert(nullStop.runStartTs === at(30) && nullStop.lastText === 'run 2 answer' && nullStop.runTokens.output === 9,
    `a null-stop final text followed by a resume starts run 2 at the resume (got ${nullStop.runStartTs})`);

  const cutOff = scanOf([
    userText(100, 'brief'), asst(90, 'a', { text: 'partial', stop: null }),
    userText(89, 'Your response above was cut off mid-stream. Continue.', { isMeta: true }),
    asst(80, 'b', { text: 'complete', stop: 'end_turn' }),
  ], null);
  assert(cutOff.runStartTs === null && cutOff.lastText === 'complete', 'a cut-off re-prompt does not start a run');

  const compactOnResume = scanOf([
    userText(100, 'brief'), asst(90, 'a', { text: 'done', stop: 'end_turn' }),
    userText(40, 'Summary of earlier work', { isCompactSummary: true }),
    userText(39, 'resume', { isMeta: true }),
    asst(20, 'b', { text: 'again', stop: 'end_turn' }),
  ], 60);
  assert(compactOnResume.runStartTs === at(39), 'a compaction record before the resume is transparent; the resume is the boundary');

  const noBoundary = scanOf([userText(100, 'brief'), asst(90, 'a', { tool: true, stop: 'tool_use' }), toolResult(80)], 50);
  assert(noBoundary.runStartTs === null && noBoundary.runTokens === null, 'no boundary after the prior completion: runStartTs and runTokens null');
}
{
  const sb = sandbox('sess-s8', false);
  seed(sb.main, [
    hookStart(sb.sessionId, 'spN', 'engineer', 300, 'toolu_n'),
    hookComplete(sb.sessionId, 'spN', 'engineer', 200),
  ]);
  writeSub(sb, 'an', null, { agentType: 'engineer', toolUseId: 'toolu_n' });
  runStop(sb, 'an');
  const c = last(eventsAt(sb.main), 'spawn_complete');
  assert(c.data.run_index === 2 && c.data.wall_seconds === null && c.data.wall_note === 'unavailable (transcript not found)',
    `no transcript, one prior completion: run_index 2, wall null with a note (got ${c.data.run_index}/${c.data.wall_seconds})`);
  cleanup(sb.tmp);
}

// ---------------------------------------------------------------------------
console.log('\nQA result parsing and Skeptic round-state fallback');
{
  const blocked = parseQaResult('```yaml\nresult: BLOCKED\nblocking_count: 1\n```');
  assert(blocked.qaResult === 'BLOCKED', 'BLOCKED is recorded (an overall result per qa-engineer.md)');
  assert(parseQaResult('```yaml\nresult: PARTIAL\n```').qaResult === 'PARTIAL', 'PARTIAL is recorded');
  assert(parseQaResult('  result: PASS\n').qaResultNote !== undefined, 'an indented result line alone is not a run result');
  assert(parseQaResult('result: PASS\nlater:\nresult: FAIL\n').qaResult === 'FAIL', 'the last top-level result line wins');
  assert(parseQaResult('Done.\n\n## Result: PASS on all three criteria\n\n## Acceptance Criteria Results\n').qaResult === 'PASS',
    'a "## Result:" heading with trailing text is a run result');
  assert(parseQaResult('**Result:** FAIL\n').qaResult === 'FAIL', 'a bold "**Result:**" line is a run result');
  assert(parseQaResult('result: partial\n').qaResult === 'PARTIAL', 'a lowercase result line is recorded uppercased');
  assert(parseQaResult('## Result: PARTIAL\n...\n## Result: PASS. All baselines captured\n').qaResult === 'PASS',
    'the last heading result wins');
  assert(parseQaResult('## Results summary\n## Result: Baseline captured\n- **Result:** PASS\n').qaResultNote !== undefined,
    'a "Results" heading, a non-enum value, and a per-criterion bullet are not run results');
  assert(parseQaResult('## Result: PARTIAL\n\n**Result: PASS**\n**Result:** INCONCLUSIVE\nresult: FAIL\n').qaResult === 'PARTIAL',
    'an overall heading outranks later bare and bold criterion lines');
  assert(parseQaResult('result: FAIL\n**Result:** PASS\n').qaResult === 'FAIL', 'a bare result line outranks a later bold one');
  assert(parseQaResult('## Result: **FAIL**\n\n**Result:** PASS\n').qaResult === 'FAIL', 'a bold heading value is a run result');
  assert(parseQaResult('## QA Result: PASS\n').qaResult === 'PASS' && parseQaResult('# QA Result: FAIL\n').qaResult === 'FAIL',
    'a "QA Result" heading is a run result');
  assert(parseQaResult('## Overall verdict: FAIL\n').qaResult === 'FAIL', 'an "Overall verdict" heading is a run result');
  assert(parseQaResult('**Overall verdict:** PASS\nQA result: PASS\n').qaResultNote !== undefined,
    'QA Result / Overall verdict labels count only as headings');
  assert(parseQaResult('result: PASS | FAIL | PARTIAL | INCONCLUSIVE\n').qaResultNote !== undefined,
    'the pointer-return enum template is not a run result');
  assert(parseQaResult('## Result: PASS | FAIL | PARTIAL | BLOCKED\n').qaResultNote !== undefined,
    'the report-heading enum template is not a run result');
  assert(parseQaResult('Result: pass-through\n## Result: PASSED\n').qaResultNote !== undefined,
    'a value continued by "-" or a word character is not a run result');
}
{
  const sb = sandbox('sess-rs', true);
  fs.mkdirSync(path.join(sb.main, '.agentic'), { recursive: true });
  fs.writeFileSync(path.join(sb.main, '.agentic', 'skeptic-tuid-index.json'),
    JSON.stringify({ toolu_sk: { unit_key: 'DS-1-u1', iteration: 2 } }));
  writeSub(sb, 'ask', [asst(5, 'm', { text: 'Findings: No findings.\nSign-off granted.', stop: 'end_turn' })],
    { agentType: 'skeptic', toolUseId: 'toolu_sk' });
  runStop(sb, 'ask', { agent_type: 'skeptic' });
  const c = last(eventsAt(sb.main), 'spawn_complete');
  assert(c.data.unit_key === 'DS-1-u1' && c.data.iteration === 2,
    'readRoundState falls back to the primary root when the worktree root has no index');
  assert(c.data.signed_off === true, 'Skeptic sign-off parsed from the run text');
  cleanup(sb.tmp);
}

// ---------------------------------------------------------------------------
console.log('\nRace: Skeptic and QA parse payload.last_assistant_message first');
function skepticSandbox(id, finalText) {
  const sb = sandbox(`sess-${id}`, false);
  writeSub(sb, id, [userText(30, 'review'), asst(5, 'm', { text: finalText, stop: 'end_turn' })],
    { agentType: 'skeptic', toolUseId: `toolu_${id}` });
  return sb;
}
{
  const sb = skepticSandbox('skp', 'Findings: No findings.\nNo unresolved Critical or Major findings. Sign-off granted.');
  runStop(sb, 'skp', {
    agent_type: 'skeptic',
    last_assistant_message: 'Findings: Critical: 1, Major: 2, Minor: 0\nSign-off withheld. The following must be resolved:',
  });
  const c = last(eventsAt(sb.main), 'spawn_complete');
  assert(c.data.signed_off === false && c.data.findings_count && c.data.findings_count.major === 2,
    `payload last_assistant_message outranks the transcript tail (got ${JSON.stringify([c.data.findings_count, c.data.signed_off])})`);
  cleanup(sb.tmp);
}
{
  const sb = skepticSandbox('ske', 'Findings: Critical: 0, Major: 0, Minor: 3\nNo unresolved Critical or Major findings. Sign-off granted.');
  runStop(sb, 'ske', { agent_type: 'skeptic', last_assistant_message: '' });
  const c = last(eventsAt(sb.main), 'spawn_complete');
  assert(c.data.signed_off === true && c.data.findings_count && c.data.findings_count.minor === 3,
    `an empty last_assistant_message falls back to the transcript (got ${JSON.stringify([c.data.findings_count, c.data.signed_off])})`);
  cleanup(sb.tmp);
}
{
  const sb = sandbox('sess-qap', false);
  writeSub(sb, 'aqp', [userText(30, 'verify'), asst(5, 'q', { text: 'result: FAIL\nblocking_count: 3', stop: 'end_turn' })],
    { agentType: 'qa-engineer', toolUseId: 'toolu_qap' });
  runStop(sb, 'aqp', { agent_type: 'qa-engineer', last_assistant_message: '```yaml\nresult: PASS\nblocking_count: 0\n```' });
  const c = last(eventsAt(sb.main), 'spawn_complete');
  assert(c.data.qa_result === 'PASS' && c.data.qa_blocking_count === 0,
    `qa_result parses last_assistant_message first (got ${c.data.qa_result}/${c.data.qa_blocking_count})`);
  cleanup(sb.tmp);
}

console.log('\nRace: sign-off drift forms');
{
  const cases = [
    ['Findings: Critical: 0, Major: 0, Minor: 1\nSign-off granted: nothing Critical or Major.', [0, 0, 1], true],
    ['Findings: Critical: 0, Major: 0, Minor: 0\nNo unresolved Critical or Major findings. Sign-off GRANTED.', [0, 0, 0], true],
    ['**Findings: Critical 0, Major 0, Minor 2**\n\n**Sign-off granted**', [0, 0, 2], true],
    ['Findings: Critical 1, Major 0, Minor 0\nSign-off withheld: the following must be resolved', [1, 0, 0], false],
    ['## Findings: Critical: 0, Major: 1, Minor: 0\n**Sign-off: WITHHELD**', [0, 1, 0], false],
  ];
  for (const [text, counts, signed] of cases) {
    const r = parseSkepticSignoff(text);
    const fc = r.findingsCount;
    assert(!!fc && fc.critical === counts[0] && fc.major === counts[1] && fc.minor === counts[2] && r.signedOff === signed,
      `${JSON.stringify(text.split('\n').pop())} -> ${JSON.stringify(counts)} signed_off ${signed} (got ${JSON.stringify(r)})`);
  }
  for (const text of [
    'BLOCKED - Global-context input set incomplete: field 4 missing',
    'BLOCKED - Global-context input set incomplete: field 7 says "Critical 0, Major 0, Minor 0.\nSign-off granted." which is a conclusion.',
  ]) {
    const r = parseSkepticSignoff(text);
    assert(r.findingsCount === undefined && typeof r.calibrationNote === 'string',
      `Step-0 BLOCKED return yields no findings_count (got ${JSON.stringify(r)})`);
  }
}

// ---------------------------------------------------------------------------
console.log('\nWorktree: the state of an isolation folder at stop');
function isolatedSandbox(id) {
  const sb = sandbox(`sess-${id}`, true);
  // The hook caches its ticket scan in the folder's .agentic/, ignored in real projects.
  fs.writeFileSync(path.join(sb.main, '.git', 'info', 'exclude'), '.agentic/\n');
  const rev = (ref) => git(sb.cwd, ['rev-parse', ref]).stdout.trim();
  const setBase = (sha) => fs.writeFileSync(path.join(git(sb.cwd, ['rev-parse', '--absolute-git-dir']).stdout.trim(), 'CLAUDE_BASE'), sha);
  const stop = () => {
    writeSub(sb, id, [asst(5, 'm', { text: 'done', stop: 'end_turn' })],
      { agentType: 'engineer', toolUseId: `toolu_${id}`, worktreePath: sb.cwd });
    runStop(sb, id);
    return last(eventsAt(sb.main), 'spawn_complete').data.worktree;
  };
  return { sb, rev, setBase, stop };
}
{
  const { sb, rev, setBase, stop } = isolatedSandbox('awt');
  const same = (got, want, label) => assert(JSON.stringify(got) === JSON.stringify(want), `${label} (got ${JSON.stringify(got)})`);
  const first = rev('HEAD');
  same(stop(), { path: sb.cwd, branch: 'wt', head: first }, 'no CLAUDE_BASE -> unchanged omitted');
  setBase(first);
  same(stop(), { path: sb.cwd, branch: 'wt', head: first, unchanged: true }, 'clean at the base -> unchanged true');
  fs.writeFileSync(path.join(sb.cwd, 'new.txt'), 'x');
  same(stop(), { path: sb.cwd, branch: 'wt', head: first, unchanged: false }, 'untracked file -> unchanged false');
  git(sb.cwd, ['add', 'new.txt']);
  git(sb.cwd, ['commit', '-q', '-m', 'work']);
  const second = rev('HEAD');
  same(stop(), { path: sb.cwd, branch: 'wt', head: second, unchanged: false }, 'new commit -> unchanged false');
  setBase(second);
  git(sb.cwd, ['checkout', '-q', '--detach', first]);
  same(stop(), { path: sb.cwd, head: first, unchanged: true }, 'detached on a commit older than the base -> unchanged true, no branch');
  cleanup(sb.tmp);
}

function runStopAsync(sb, agentId, extra, duringRun) {
  const payload = Object.assign({
    cwd: sb.cwd, session_id: sb.sessionId, agent_id: agentId, agent_type: 'engineer',
    transcript_path: sb.parentTranscript, hook_event_name: 'SubagentStop',
  }, extra);
  return new Promise((resolve) => {
    const started = Date.now();
    const child = spawn('node', [stopHook], { cwd: sb.cwd, env: env(sb), stdio: ['pipe', 'ignore', 'ignore'] });
    child.on('close', (code) => resolve({ code, ms: Date.now() - started }));
    child.stdin.end(JSON.stringify(payload));
    if (duringRun) duringRun();
  });
}

(async () => {
  console.log('\nRace: tokens wait for the final assistant record');
  {
    const sb = sandbox('sess-late', false);
    const sub = writeSub(sb, 'alate', [
      userText(30, 'brief'), asst(20, 'm1', { tool: true, stop: 'tool_use', u: usage(5, 7, 0, 0, 0) }), toolResult(15),
    ], { agentType: 'engineer', toolUseId: 'toolu_late' });
    const r = await runStopAsync(sb, 'alate', {}, () => setTimeout(() => {
      fs.appendFileSync(sub, [
        asst(1, 'm2', { text: 'done', stop: 'end_turn', u: usage(3, 11, 0, 0, 0) }),
        { type: 'attachment', timestamp: at(0), attachment: {} },
      ].map((x) => JSON.stringify(x)).join('\n') + '\n');
    }, 400));
    const c = last(eventsAt(sb.main), 'spawn_complete');
    assert(r.code === 0 && c.data.tokens && c.data.tokens.output === 18 && c.data.tokens.input === 8
      && c.data.tokens_note === undefined,
      `a final record flushed 400 ms into the hook is counted (got ${JSON.stringify([c.data.tokens, c.data.tokens_note])})`);
    cleanup(sb.tmp);
  }
  {
    const sb = sandbox('sess-never', false);
    writeSub(sb, 'anever', [
      userText(30, 'brief'), asst(20, 'm1', { tool: true, stop: 'tool_use', u: usage(5, 7, 0, 0, 0) }), toolResult(15),
    ], { agentType: 'engineer', toolUseId: 'toolu_never' });
    const r = await runStopAsync(sb, 'anever', {});
    const c = last(eventsAt(sb.main), 'spawn_complete');
    assert(r.code === 0 && c.data.tokens && c.data.tokens.output === 7
      && c.data.tokens_note === 'partial (final assistant record not on disk after 1000 ms)',
      `still incomplete at the bound: tokens plus a partial tokens_note (got ${JSON.stringify([c.data.tokens, c.data.tokens_note])})`);
    assert(r.ms < 4000, `bounded: hook exits 0 within 4 s (took ${r.ms} ms)`);
    cleanup(sb.tmp);
  }
  {
    const dir = mkdtemp('ae-v2-settle-');
    const p = path.join(dir, 'agent-x.jsonl');
    fs.writeFileSync(p, [
      userText(30, 'brief'), asst(20, 'a', { text: 'done', stop: 'end_turn' }),
      { type: 'attachment', timestamp: at(19), attachment: {} },
      userText(18, 'Summary', { isCompactSummary: true }),
    ].map((x) => JSON.stringify(x)).join('\n') + '\n');
    const started = Date.now();
    const s = await scanTranscriptSettled(p, null);
    const ms = Date.now() - started;
    assert(s.complete === true && s.settleNote === null && ms < 500,
      `a trailing attachment or compaction summary does not hold a complete transcript open (${ms} ms)`);
    fs.writeFileSync(p, [userText(30, 'brief'), asst(20, 'a', { text: 'x', stop: 'end_turn' }), userText(10, 'more')]
      .map((x) => JSON.stringify(x)).join('\n') + '\n');
    const u = await scanTranscriptSettled(p, null, { budgetMs: 100 });
    assert(u.complete === false && u.settleNote === 'partial (final assistant record not on disk after 100 ms)',
      'a trailing real user record leaves the transcript incomplete');
    cleanup(dir);
  }

  console.log('\nWorktree: a hanging git leaves the Skeptic row intact');
  {
    const { sb } = isolatedSandbox('askhang');
    writeSub(sb, 'askhang', [
      userText(30, 'Diff under review: HEAD~1..HEAD'), asst(20, 'm1', { tool: true, stop: 'tool_use' }), toolResult(15),
    ], { agentType: 'skeptic', toolUseId: 'toolu_askhang', worktreePath: sb.cwd });
    const bin = path.join(sb.tmp, 'bin');
    fs.mkdirSync(bin);
    fs.writeFileSync(path.join(bin, 'git'), '#!/bin/sh\nexec sleep 30\n', { mode: 0o755 });
    const savedPath = process.env.PATH;
    process.env.PATH = `${bin}${path.delimiter}${savedPath}`;
    const r = await runStopAsync(sb, 'askhang', { agent_type: 'skeptic' });
    process.env.PATH = savedPath;
    const c = last(eventsAt(sb.main), 'spawn_complete');
    assert(!!c && JSON.stringify(c.data.worktree) === JSON.stringify({ path: sb.cwd }) && r.ms < 5000,
      `row written within 5 s, worktree has only its path (took ${r.ms} ms, got ${JSON.stringify(c && c.data.worktree)})`);
    assert(!!c && /git diff resolution failed/.test(c.data.calibration_note),
      `the diff_lines git call also hung (got ${JSON.stringify(c && c.data.calibration_note)})`);
    cleanup(sb.tmp);
  }

  console.log('\nRole: the spawned agent\'s frontmatter model default');
  {
    const sb = sandbox('sess-role', false);
    const projAgents = path.join(sb.cwd, '.claude', 'agents');
    const userAgents = path.join(sb.configDir, 'agents');
    fs.mkdirSync(projAgents, { recursive: true });
    fs.mkdirSync(userAgents, { recursive: true });
    const agentFile = (dir, file, body) => fs.writeFileSync(path.join(dir, `${file}.md`), body);
    const fm = (name, model) => `---\nname: ${name}\n${model ? `model: ${model}\n` : ''}description: "x"\n---\nbody\n`;
    agentFile(projAgents, 'roleop', fm('roleop', 'opus'));
    agentFile(userAgents, 'both', fm('both', 'haiku'));
    agentFile(projAgents, 'both', fm('both', '"sonnet"'));
    agentFile(userAgents, 'nodesc', fm('nodesc', 'opus'));
    agentFile(projAgents, 'nodesc', '---\nname: nodesc\nmodel: sonnet\n---\n');
    agentFile(userAgents, 'useronly', fm('useronly', 'haiku'));
    agentFile(userAgents, 'inh', fm('inh', 'opus'));
    agentFile(projAgents, 'inh', fm('inh', 'inherit'));
    agentFile(userAgents, 'nomodel', fm('nomodel', 'opus'));
    agentFile(projAgents, 'nomodel', fm('nomodel', null));
    agentFile(projAgents, 'garbage', '\u0000\u00FF---\nname: garbage\nmodel: opus\ndescription: "x"\n---\n');
    agentFile(projAgents, 'unclosed', '---\nname: unclosed\nmodel: opus\ndescription: "x"\n');
    agentFile(projAgents, 'bodymodel', '---\nname: bodymodel\ndescription: "x"\n---\nmodel: opus\n');
    agentFile(projAgents, 'noname', '---\nmodel: opus\ndescription: "x"\n---\n');
    agentFile(projAgents, 'badcolon', fm('bad:colon', 'opus'));
    agentFile(projAgents, 'dash', fm('-dash', 'opus'));
    agentFile(projAgents, 'longname', fm('n'.repeat(257), 'opus'));
    agentFile(projAgents, 'bigfm', `---\nname: bigfm\ndescription: "${'x'.repeat(20000)}"\nmodel: sonnet\n---\n`);
    agentFile(projAgents, 'bombig', `\uFEFF---\nname: bombig\ndescription: "${'x'.repeat(20000)}"\nmodel: sonnet\n---\n`);
    fs.mkdirSync(path.join(projAgents, 'review'));
    agentFile(path.join(projAgents, 'review'), 'deep', fm('deepone', 'haiku'));
    const tooDeep = path.join(projAgents, 'a', 'b', 'c', 'd', 'e', 'f');
    fs.mkdirSync(tooDeep, { recursive: true });
    agentFile(tooDeep, 'toodeep', fm('toodeep', 'opus'));
    fs.symlinkSync(projAgents, path.join(projAgents, 'loop'));
    fs.writeFileSync(path.join(sb.tmp, 'real-agent.md'), fm('linked', 'sonnet'));
    fs.symlinkSync(path.join(sb.tmp, 'real-agent.md'), path.join(projAgents, 'linkfile.md'));
    const fifo = spawnSync('mkfifo', [path.join(projAgents, 'fifoagent.md')]);
    assert(fifo.status === 0, `mkfifo fixture created (status ${fifo.status})`);
    agentFile(projAgents, 'bom', `\uFEFF${fm('bom', 'sonnet')}`);
    agentFile(projAgents, 'renamed-file', fm('reviewer', 'sonnet'));
    agentFile(projAgents, 'alias', fm('other-agent', 'opus'));
    agentFile(projAgents, 'zz-real', fm('alias', 'haiku'));
    agentFile(projAgents, 'shadow', fm('not-shadow', 'haiku'));
    agentFile(userAgents, 'shadow', fm('shadow', 'opus'));
    agentFile(userAgents, 'u-file', fm('uscan', 'haiku'));
    for (const [file, body] of [
      ['toplist', 'tools:\n- Read\n- Grep\n'],
      ['bracket', 'description: [draft] thing\n'],
      ['quotemid', 'description: "Quoted" start: then more\n'],
      ['starval', 'description: *bold* thing\n'],
      ['excl', 'description: !important thing\n'],
      ['endcolonsp', 'description: Use when: \n'],
      ['docend', '...\n'],
      ['commentquote', 'description: "a"# x\n'],
    ]) {
      const desc = body.startsWith('description:') ? '' : 'description: d\n';
      agentFile(projAgents, `cc-${file}`, `---\nname: cc-${file}\n${desc}model: opus\n${body}---\n`);
    }
    agentFile(projAgents, 'cc-indentedfirst', '---\n  name: cc-indentedfirst\n  description: d\n  model: opus\n---\n');
    for (const [file, head] of [
      ['nestname', 'name: nestname # c\ndescription: d\nmodel: haiku\nmcp:\n  name: other\n  model: opus\n'],
      ['contdesc', 'name: contdesc\ndescription:\n\n  continued text\nmodel: haiku\n'],
      ['sq', "name: 'sq''s'\ndescription: d\nmodel: haiku\n"],
      ['dq', 'name: "dq\\u0065nd"\ndescription: d\nmodel: haiku\n'],
      ['qname', 'name: "qname" # c\ndescription: d\nmodel: haiku\n'],
      ['escq', 'name: "a\\"b"\ndescription: d\nmodel: haiku\n'],
      ['nospace', 'name:nospace\ndescription: d\nmodel: opus\n'],
      ['casekey', 'Name: casekey\ndescription: d\nmodel: opus\n'],
      ['spacecolon', 'name : spacecolon\ndescription : d\nmodel : haiku\n'],
      ['numcont', 'name: numcont\ndescription: 42\n  agents for you\nmodel: haiku\n'],
      ['cmtcont', 'name: cmtcont\ndescription:\n# c\n  text\nmodel: haiku\n'],
      ['namecont', 'name: y8\n  more\ndescription: d\nmodel: haiku\n'],
      ['cmtfirst', '  # note\nname: cmtfirst\ndescription: d\nmodel: haiku\n'],
      ['crlfcont', 'name: crlfcont\r\ndescription:\r\n  text\r\nmodel: haiku\r\n'],
      ['bracketend', 'name: bracketend\ndescription: [draft] x]\nmodel: opus\n'],
      ['qmodelsp', 'name: qmodelsp\ndescription: d\nmodel: " opus "\n'],
      ['flowseq', 'name: flowseq\ndescription: [a, b]\nmodel: opus\n'],
      ['flowmap', 'name: flowmap\ndescription: {a: b}\nmodel: opus\n'],
      ['blockmap', 'name: blockmap\ndescription:\n  key: v\nmodel: opus\n'],
      ['tildedesc', 'name: tildedesc\ndescription: ~\nmodel: opus\n'],
      ['nulldesc', 'name: nulldesc\ndescription: null\nmodel: opus\n'],
      ['hashonly', 'name: hashonly\ndescription: #only comment\nmodel: opus\n'],
      ['cmtonly', 'name: cmtonly\ndescription:\n  # c\nmodel: opus\n'],
      ['nlnull', 'name: nlnull\ndescription:\n  null\nmodel: opus\n'],
      ['nlnum', 'name: nlnum\ndescription:\n  42\nmodel: opus\n'],
      ['nlflow', 'name: nlflow\ndescription:\n  [a, b]\nmodel: opus\n'],
      ['nlquote', 'name:\n  "nlq"\ndescription: d\nmodel: haiku\n'],
      ['nlnumcont', 'name: nlnumcont\ndescription:\n  42\n  agents\nmodel: haiku\n'],
      ['contcmt', 'name: y7\n  more # c\ndescription: d\nmodel: haiku\n'],
      ['nldqkey', 'name: nldqkey\ndescription:\n  "a\\"": b\nmodel: opus\n'],
      ['nlsqkey', "name: nlsqkey\ndescription:\n  'a''' :\nmodel: opus\n"],
    ]) agentFile(projAgents, file, `---\n${head}---\n`);
    agentFile(userAgents, 'dashdesc', fm('dashdesc', 'haiku'));
    agentFile(projAgents, 'dashdesc', '---\nname: dashdesc\ndescription: - leading dash\nmodel: opus\n---\n');
    agentFile(projAgents, 'yamlok', '---\nname: yamlok\ndescription: "a\n  b" # c: d\ntools:\n  - Read\nhooks:\n  Stop:\n    - matcher: x\nnotes: |\n  k: v\nmodel: sonnet\n---\n');
    agentFile(projAgents, 'quotedkey', '---\n"name": quotedkey\ndescription: d\nmodel: haiku\n---\n');
    agentFile(projAgents, 'blockdesc', '---\nname: blockdesc\ndescription: >-\n  folded\n  text\nmodel: haiku\n---\n');
    agentFile(projAgents, 'listdesc', '---\nname: listdesc\ndescription:\n  - x\nmodel: opus\n---\n');
    agentFile(projAgents, 'triple', '---\ndescription: d\nmodel: haiku\nname: tri---ple\n---\n');
    agentFile(userAgents, 'cutdesc', fm('cutdesc', 'haiku'));
    agentFile(projAgents, 'cutdesc', '---\nname: cutdesc\ndescription: a---b\nmodel: opus\n---\n');
    agentFile(userAgents, 'emptydesc', fm('emptydesc', 'haiku'));
    agentFile(projAgents, 'emptydesc', '---\nname: emptydesc\ndescription:\nmodel: opus\n---\n');
    agentFile(projAgents, 'quoteddesc', '---\nname: quoteddesc\ndescription: ""\nmodel: opus\n---\n');
    agentFile(projAgents, 'spaced', fm('y9 extra', 'opus'));
    agentFile(projAgents, 'numname', fm('123', 'opus'));
    agentFile(projAgents, 'fullcolon', fm('wide\uFF1Acolon', 'opus'));
    fs.mkdirSync(path.join(projAgents, 'unreadable.md'));

    const startOf = (toolUseId, agent, prompt, model) => {
      const r = runStart(sb, toolUseId, agent, 'd', prompt, model);
      return { r, s: last(eventsAt(sb.main), 'spawn_start') };
    };
    const role = startOf('toolu_role', 'roleop', 'no tier line');
    assert(role.s.data.requested_tier === 3 && role.s.data.requested_tier_source === 'role_default',
      `role default opus, no Tier line or model -> 3 role_default (got ${role.s.data.requested_tier}/${role.s.data.requested_tier_source})`);
    writeSub(sb, 'arole', [asst(5, 'm1', { text: 'done', stop: 'end_turn', model: 'claude-opus-4-8' })],
      { agentType: 'roleop', toolUseId: 'toolu_role' });
    const stop = runStop(sb, 'arole', { agent_type: 'roleop' });
    assert(stop.status === 0 && stop.stdout === '', `the role stop exits 0 with empty stdout (status ${stop.status})`);
    const rc = last(eventsAt(sb.main), 'spawn_complete');
    assert(rc.data.requested_tier === 3 && rc.data.requested_tier_source === 'role_default' && rc.data.resolved_tier === 3,
      `spawn_complete copies requested_tier 3 role_default (got ${JSON.stringify([rc.data.requested_tier, rc.data.requested_tier_source])})`);

    for (const [agent, want, label] of [
      ['both', 2, 'a project agent overrides the user agent'],
      ['useronly', 1, 'a user-level agent is read when no project agent exists'],
      ['inh', null, 'project model: inherit wins over the user agent\'s opus -> null'],
      ['nomodel', null, 'a project agent with no model: line wins over the user agent\'s opus -> null'],
      ['missing', null, 'a missing agent file -> null'],
      ['nodesc', 3, 'a project file with no description: is skipped, so the user agent wins'],
      ['bad:colon', null, 'a name: containing : is skipped'],
      ['-dash', null, 'a name: starting with - is skipped'],
      ['n'.repeat(257), null, 'a name: over 256 characters is skipped'],
      ['bigfm', 2, 'a frontmatter longer than 8 KiB is read'],
      ['bombig', 2, 'a BOM-prefixed frontmatter longer than 8 KiB is read'],
      ['deepone', 1, 'an agent in a subfolder is found'],
      ['toodeep', null, 'an agent below the depth cap is not scanned'],
      ['linked', 2, 'a symlinked agent file is read'],
      ['fifoagent', null, 'a FIFO named <type>.md is skipped without blocking'],
      ['garbage', null, 'garbage before the frontmatter -> null'],
      ['unclosed', null, 'unclosed frontmatter -> null'],
      ['bodymodel', null, 'a model: line outside the frontmatter -> null'],
      ['noname', null, 'frontmatter with no name: is not an agent -> null'],
      ['unreadable', null, 'an unreadable agent file -> null'],
      ['../agents/roleop', null, 'a path-shaped subagent_type -> null'],
      ['bom', 2, 'a UTF-8 BOM before the frontmatter is stripped'],
      ['reviewer', 2, 'resolved by frontmatter name: when no file has that name'],
      ['alias', 1, 'a name: match beats a same-named file whose name: is another agent'],
      ['other-agent', 3, 'a file is found by its name: even when its filename is another agent\'s'],
      ['shadow', 3, 'a project file naming another agent does not hide the user agent'],
      ['uscan', 1, 'the user dir is also resolved by name:'],
      ...['toplist', 'bracket', 'quotemid', 'starval', 'excl', 'endcolonsp', 'docend', 'commentquote', 'indentedfirst']
        .map((f) => [`cc-${f}`, 3, `a ${f} file Claude Code loads is read`]),
      ['nestname', 1, 'only top-level name: and model: lines are read, and a trailing comment is dropped'],
      ['contdesc', 1, 'an empty description: continued on a later indented line is read'],
      ["sq's", 1, "a single-quoted name unescapes ''"],
      ['dqend', 1, 'a double-quoted name unescapes \\u escapes'],
      ['qname', 1, 'a double-quoted name ends at its closing quote'],
      ['a"b', 1, 'an escaped quote does not end a double-quoted name'],
      ['nospace', null, 'name: with no space after the colon is not a name key'],
      ['casekey', null, 'a Name: key is not name:'],
      ['spacecolon', 1, 'spaces before a key colon are allowed'],
      ['numcont', 1, 'a plain value continued on an indented line is one string'],
      ['cmtcont', 1, 'a comment line between an empty value and its indented text is skipped'],
      ['y8 more', 1, 'a plain name continued on an indented line is read whole'],
      ['cmtfirst', 1, 'an indented comment line before the first key does not set the indentation'],
      ['crlfcont', 1, 'CRLF line endings are split off before keys and continuations are read'],
      ['bracketend', 3, 'a value that starts with [ but does not close there is a string'],
      ['qmodelsp', 3, 'a quoted model is read'],
      ['flowseq', null, 'a flow sequence description: is not a string'],
      ['flowmap', null, 'a flow mapping description: is not a string'],
      ['blockmap', null, 'a block mapping description: is not a string'],
      ['tildedesc', null, 'a ~ description: is null'],
      ['nulldesc', null, 'a null description: is null'],
      ['hashonly', null, 'a description: holding only a comment is empty'],
      ['cmtonly', null, 'an empty description: followed only by an indented comment is empty'],
      ['nlnull', null, 'a null description: on the next indented line is null'],
      ['nlnum', null, 'a number description: on the next indented line is not a string'],
      ['nlflow', null, 'a flow sequence description: on the next indented line is not a string'],
      ['nlq', 1, 'a quoted name on the next indented line is unquoted'],
      ['nlnumcont', 1, 'a number continued past the next indented line is one string'],
      ['y7 more', 1, 'a comment is dropped from a continuation line'],
      ['nldqkey', null, 'a double-quoted key on the next indented line is a mapping, not a string'],
      ['nlsqkey', null, 'a single-quoted key on the next indented line is a mapping, not a string'],
      ['dashdesc', 1, 'a description: that is a - list item is skipped, so the user agent wins'],
      ['yamlok', 2, 'an indented quoted continuation, a list, a map and a block scalar are read'],
      ['quotedkey', 1, 'a quoted name key is read'],
      ['blockdesc', 1, 'a block scalar description is read'],
      ['listdesc', null, 'a list description: is not a string and is skipped'],
      ['tri', 1, 'a --- inside a value ends the frontmatter there, as in Claude Code'],
      ['tri---ple', null, 'a name: cut short by --- does not match its full text'],
      ['cutdesc', null, 'a --- inside a description line drops the later model: line'],
      ['emptydesc', 1, 'an empty description: is skipped, so the user agent wins'],
      ['quoteddesc', null, 'an empty quoted description: is skipped'],
      ['y9 extra', 3, 'a name with spaces is read whole'],
      ['y9', null, 'the first word of a spaced name does not match'],
      ['123', null, 'a numeric name: is not a string and is skipped'],
      ['wide\uFF1Acolon', null, 'a name: whose NFKC form contains : is skipped'],
    ]) {
      const { r, s } = startOf(`toolu_${agent}`, agent, 'p');
      assert(r.status === 0 && r.stdout === '' && s.agent === agent && s.data.requested_tier === want
        && s.data.requested_tier_source === (want === null ? null : 'role_default'),
      `${label} -> ${want} (got ${s.data.requested_tier}/${s.data.requested_tier_source}, status ${r.status})`);
    }
    const p = startOf('toolu_prompt', 'roleop', 'Tier: 1 (cheap)');
    assert(p.s.data.requested_tier === 1 && p.s.data.requested_tier_source === 'prompt',
      `a Tier: line beats the role default (got ${p.s.data.requested_tier}/${p.s.data.requested_tier_source})`);
    const m = startOf('toolu_param', 'roleop', 'p', 'haiku');
    assert(m.s.data.requested_tier === 1 && m.s.data.requested_tier_source === 'model_param',
      `a model param beats the role default (got ${m.s.data.requested_tier}/${m.s.data.requested_tier_source})`);
    assert(agentDefaultModel('qmodelsp', sb.cwd) === 'opus', 'a quoted model value is trimmed');
    assert(agentDefaultModel('roleop', sb.cwd) === 'opus' && agentDefaultModel('', sb.cwd) === null
      && agentDefaultModel(42, sb.cwd) === null, 'agentDefaultModel reads the project file and nulls bad input');
    cleanup(sb.tmp);
  }
  {
    const sb = sandbox('sess-walk', false);
    git(sb.main, ['init', '-q']);
    sb.cwd = path.join(sb.main, 'pkg', 'sub');
    fs.mkdirSync(sb.cwd, { recursive: true });
    const agentsAt = (dir) => {
      const d = path.join(dir, '.claude', 'agents');
      fs.mkdirSync(d, { recursive: true });
      return d;
    };
    const fm = (name, model) => `---\nname: ${name}\nmodel: ${model}\ndescription: "x"\n---\n`;
    fs.writeFileSync(path.join(agentsAt(sb.main), 'rootonly.md'), fm('rootonly', 'haiku'));
    fs.writeFileSync(path.join(agentsAt(sb.main), 'c.md'), fm('closest', 'opus'));
    fs.writeFileSync(path.join(agentsAt(path.join(sb.main, 'pkg')), 'c.md'), fm('closest', 'sonnet'));
    fs.writeFileSync(path.join(agentsAt(sb.tmp), 'above.md'), fm('aboveroot', 'opus'));
    for (const [agent, want, label] of [
      ['closest', 2, 'the .claude/agents closest to cwd wins over the repo root\'s'],
      ['rootonly', 1, 'an agent at the repo root is found from a subdirectory cwd'],
      ['aboveroot', null, 'no .claude/agents above the repo root is read'],
    ]) {
      const r = runStart(sb, `toolu_walk_${agent}`, agent, 'd', 'p');
      const s = last(eventsAt(sb.main), 'spawn_start');
      assert(r.status === 0 && s.agent === agent && s.data.requested_tier === want,
        `walk-up: ${label} -> ${want} (got ${s.data.requested_tier}, status ${r.status})`);
    }
    const dotCwd = path.join(sb.main, '..x', 'deep');
    fs.mkdirSync(dotCwd, { recursive: true });
    assert(agentDefaultModel('rootonly', dotCwd, sb.main) === 'haiku',
      'walk-up passes a directory whose name starts with .. and reaches the repo root');
    cleanup(sb.tmp);
  }
  {
    const dir = mkdtemp('ds-fm-timing-');
    const emptyConfig = mkdtemp('ds-fm-timing-cfg-');
    const savedEnv = { AGENTIC_CONFIG_DIR: process.env.AGENTIC_CONFIG_DIR, CLAUDE_CONFIG_DIR: process.env.CLAUDE_CONFIG_DIR };
    process.env.AGENTIC_CONFIG_DIR = emptyConfig;
    process.env.CLAUDE_CONFIG_DIR = emptyConfig;
    const agentsDir = path.join(dir, '.claude', 'agents');
    fs.mkdirSync(agentsDir, { recursive: true });
    const pad = ' '.repeat(65000);
    for (const [file, body] of [
      ['spaces-value', `---\nname: tspace\ndescription:${pad}x\nmodel: opus\n---\n`],
      ['spaces-open', `---\nname: ${pad}`],
      ['spaces-dashes', `---${pad}`],
      ['spaces-lines', `---\n${' \n'.repeat(32000)}---\n`],
      ['digits', `---\nname: digits\ndescription: ${'1'.repeat(65000)}x\n---\n`],
      ['escapes', `---\nname: escapes\ndescription: "${'\\'.repeat(65000)}\n---\n`],
      ['brackets', `---\nname: brackets\ndescription: ${'['.repeat(65000)}\n---\n`],
      ['continued', `---\nname: continued\ndescription: x\n${'  y\n'.repeat(16000)}---\n`],
    ]) fs.writeFileSync(path.join(agentsDir, `${file}.md`), body);
    const t0 = process.hrtime.bigint();
    for (const name of ['spaces-value', 'spaces-open', 'spaces-dashes', 'spaces-lines', 'tspace', 'digits', 'escapes', 'brackets', 'continued']) agentDefaultModel(name, dir, dir);
    const ms = Number(process.hrtime.bigint() - t0) / 1e6;
    assert(agentDefaultModel('tspace', dir, dir) === 'opus', 'the 65,000-space description value is read');
    assert(ms < 100, `65,000-space frontmatter heads are read in under 100 ms (took ${ms.toFixed(1)} ms)`);
    for (const [k, v] of Object.entries(savedEnv)) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    cleanup(emptyConfig);
    cleanup(dir);
  }
  {
    const sb = sandbox('sess-budget', false);
    const projAgents = path.join(sb.cwd, '.claude', 'agents');
    const userAgents = path.join(sb.configDir, 'agents');
    fs.mkdirSync(projAgents, { recursive: true });
    fs.mkdirSync(userAgents, { recursive: true });
    for (let i = 0; i < 250; i += 1) {
      fs.writeFileSync(path.join(projAgents, `p${String(i).padStart(3, '0')}.md`),
        `---\nname: proj${i}\ndescription: "x"\nmodel: sonnet\n---\n`);
    }
    fs.writeFileSync(path.join(userAgents, 'renamed.md'), '---\nname: userscan\ndescription: "x"\nmodel: haiku\n---\n');
    const r = runStart(sb, 'toolu_budget', 'userscan', 'd', 'p');
    const s = last(eventsAt(sb.main), 'spawn_start');
    assert(r.status === 0 && s.agent === 'userscan' && s.data.requested_tier === 1,
      `250 project agent files do not use up the user dir's scan budget (got ${s.data.requested_tier}, status ${r.status})`);
    cleanup(sb.tmp);
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed > 0 ? 1 : 0);
})();
