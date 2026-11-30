/**
 * Purpose: DS-246. One resolver for where hook spawn telemetry lives, shared
 *          by its writers and readers. Hook spawn_start/spawn_complete rows
 *          are written to the PRIMARY checkout's `.agentic/events.jsonl`
 *          (resolveMainRepoRoot), so a SubagentStop whose cwd is a linked
 *          isolation worktree no longer lands in a worktree-local file that
 *          is discarded with the worktree. Readers whose own writes stay at
 *          the cwd root (session totals, capture-gap cursor) merge this
 *          session's primary-root spawn rows back in.
 *
 * Public API (CommonJS):
 *   spawnEventsPath(cwd) -> string
 *     `<resolveMainRepoRoot(cwd).root>/.agentic/events.jsonl`.
 *   readSessionEventsRaw(cwd, sessionId) -> string|null
 *     The cwd-root events.jsonl content plus, when the primary root differs,
 *     the primary root's `data.source === 'hook'` spawn_start/spawn_complete
 *     lines whose `data.session_uuid === sessionId`, stable-sorted by `ts`
 *     (a line with no readable `ts` keeps its predecessor's). null when
 *     neither file has content, matching the "absent file" contract of the
 *     cachedRaw parameters in stop-context.js and capture-gap.js.
 *   streamLines(filePath, startOffset, onLine, opts?) -> {endOffset, size}|null
 *     Reads filePath from startOffset to its size at call time in 1 MiB
 *     chunks, calling onLine(string) per newline-terminated line. With
 *     opts.flushTail a final unterminated line is also delivered. endOffset
 *     is the byte offset after the last delivered terminated line. null
 *     when the file cannot be stat'd or opened.
 *   tierOfModel(model) -> 1|2|3|4|null
 *     The Claude Code tier of a model alias or id by family substring
 *     (haiku 1, sonnet 2, opus 3, fable 4); null for anything else.
 *   requestedTierOf(prompt, model, roleModel) -> {tier, source}
 *     tier 1|2|3|4|null with source 'prompt' | 'model_param' |
 *     'role_default' | null. The first line-anchored `Tier: <N>` declaration
 *     in prompt (a leading `-`/`*`/`+`/`1.` list marker and `**` bold
 *     tolerated; N is 1-4 and not followed by a word character, `+`, `.<digit>`,
 *     `-<word>`, or whitespace then or/and/above/below, so `Tier: 3. Risk`,
 *     `Tier: 3, why` and `Tier: 3 opus` count while `Tier: 3 or above`,
 *     `Tier: 3.5` and `Tier: 2-ish` do not), else tierOfModel(model), else
 *     tierOfModel(roleModel).
 *   agentDefaultModel(agentName, projectDir) -> string|null
 *     The frontmatter `model:` of the agent whose frontmatter `name:` is
 *     agentName, in `<projectDir>/.claude/agents`, then
 *     `<resolveClaudeConfigDir()>/agents` (project first, as Claude Code
 *     resolves agents). Per dir, `<agentName>.md` is tried first; only when
 *     it is absent or names another agent are up to AGENT_SCAN_MAX_FILES
 *     other `*.md` files scanned. Reads at most AGENT_HEAD_BYTES per file and
 *     strips a UTF-8 BOM; a file with no closed frontmatter or no `name:` is
 *     not an agent. null when no agent matches or it has no `model:` line.
 *
 * Upstream deps: Node built-ins (fs, path); ./repo-root.js
 *                (resolveAgenticCwd, resolveMainRepoRoot); ./config-dir.js
 *                (resolveClaudeConfigDir).
 *
 * Downstream consumers: hooks/pre-tool-use-spawn-emit.js and
 *   hooks/subagent-stop-spawn-emit.js (spawnEventsPath; the stop hook also
 *   uses streamLines for transcript scans; requestedTierOf with
 *   agentDefaultModel, and tierOfModel, respectively), hooks/lib/active-ticket.js
 *   (streamLines), hooks/stop-context.js and hooks/lib/capture-gap.js
 *   (readSessionEventsRaw).
 *
 * Failure modes: never throws. Unreadable files are treated as absent;
 *   malformed lines in the primary file are skipped; cwd-root lines are
 *   passed through verbatim.
 *
 * Performance: readSessionEventsRaw reads both files whole (the same cost
 *   the callers already paid for the cwd file) and JSON-parses only
 *   primary-root lines that contain the session id. agentDefaultModel reads
 *   one file head per agents dir on a direct name hit, else up to
 *   AGENT_SCAN_MAX_FILES heads.
 */

'use strict';

const fs = require('fs');
const path = require('path');
const { resolveAgenticCwd, resolveMainRepoRoot } = require('./repo-root.js');
const { resolveClaudeConfigDir } = require('./config-dir.js');

const CHUNK_BYTES = 1024 * 1024;
const TS_RE = /"ts"\s*:\s*"([^"]+)"/;
const MODEL_FAMILY_TIERS = [['fable', 4], ['opus', 3], ['sonnet', 2], ['haiku', 1]];
const TIER_LINE_RE = /^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?(?:\*\*)?Tier:(?:\*\*)?[ \t]*([1-4])(?![\w+]|\.\d|-\w|[ \t]+(?:[Oo]r|[Aa]nd|[Aa]bove|[Bb]elow)\b)/m;
const AGENT_HEAD_BYTES = 8192;
const AGENT_SCAN_MAX_FILES = 200;
const FRONTMATTER_RE = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/;
const NAME_LINE_RE = /^name:[ \t]*["']?([^"'\s#]+)/m;
const MODEL_LINE_RE = /^model:[ \t]*["']?([^"'\s#]+)/m;

function tierOfModel(model) {
  if (typeof model !== 'string') return null;
  const lower = model.toLowerCase();
  const hit = MODEL_FAMILY_TIERS.find(([family]) => lower.includes(family));
  return hit ? hit[1] : null;
}

function requestedTierOf(prompt, model, roleModel) {
  const line = typeof prompt === 'string' ? TIER_LINE_RE.exec(prompt) : null;
  if (line) return { tier: Number(line[1]), source: 'prompt' };
  const fromParam = tierOfModel(model);
  if (fromParam !== null) return { tier: fromParam, source: 'model_param' };
  const fromRole = tierOfModel(roleModel);
  return fromRole !== null ? { tier: fromRole, source: 'role_default' } : { tier: null, source: null };
}

function readHead(filePath) {
  let fd;
  try {
    fd = fs.openSync(filePath, 'r');
  } catch (_) {
    return null;
  }
  try {
    const buf = Buffer.alloc(AGENT_HEAD_BYTES);
    return buf.toString('utf8', 0, fs.readSync(fd, buf, 0, AGENT_HEAD_BYTES, 0));
  } catch (_) {
    return null;
  } finally {
    try { fs.closeSync(fd); } catch (_) { /* ignore */ }
  }
}

function agentFrontmatter(filePath) {
  const head = readHead(filePath);
  const fm = head === null ? null : FRONTMATTER_RE.exec(head.replace(/^\uFEFF/, ''));
  if (!fm) return null;
  const name = NAME_LINE_RE.exec(fm[1]);
  const model = MODEL_LINE_RE.exec(fm[1]);
  return { name: name ? name[1] : null, model: model ? model[1] : null };
}

function agentInDir(dir, agentName) {
  const direct = agentFrontmatter(path.join(dir, `${agentName}.md`));
  if (direct && direct.name === agentName) return direct;
  let entries;
  try {
    entries = fs.readdirSync(dir).filter((e) => e.endsWith('.md') && e !== `${agentName}.md`).sort();
  } catch (_) {
    return null;
  }
  for (const entry of entries.slice(0, AGENT_SCAN_MAX_FILES)) {
    const fm = agentFrontmatter(path.join(dir, entry));
    if (fm && fm.name === agentName) return fm;
  }
  return null;
}

function agentDefaultModel(agentName, projectDir) {
  if (typeof agentName !== 'string' || !agentName) return null;
  const dirs = [path.join(resolveClaudeConfigDir(), 'agents')];
  if (typeof projectDir === 'string' && projectDir) dirs.unshift(path.join(projectDir, '.claude', 'agents'));
  for (const dir of dirs) {
    const agent = agentInDir(dir, agentName);
    if (agent) return agent.model;
  }
  return null;
}

function spawnEventsPath(cwd) {
  return path.join(resolveMainRepoRoot(cwd).root, '.agentic', 'events.jsonl');
}

function readIfPresent(p) {
  try {
    return fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : null;
  } catch (_) {
    return null;
  }
}

function keyedLines(raw, filter) {
  const out = [];
  let lastKey = '';
  for (const line of raw.split('\n')) {
    if (!line.trim()) continue;
    if (filter && !filter(line)) continue;
    const m = TS_RE.exec(line);
    if (m) lastKey = m[1];
    out.push({ key: lastKey, line });
  }
  return out;
}

function readSessionEventsRaw(cwd, sessionId) {
  const cwdPath = path.join(resolveAgenticCwd(cwd), '.agentic', 'events.jsonl');
  const mainPath = spawnEventsPath(cwd);
  const cwdRaw = readIfPresent(cwdPath);
  if (mainPath === cwdPath || !sessionId) return cwdRaw;
  const mainRaw = readIfPresent(mainPath);
  if (!mainRaw) return cwdRaw;

  const extra = keyedLines(mainRaw, (line) => {
    if (line.indexOf(sessionId) === -1) return false;
    let obj;
    try { obj = JSON.parse(line); } catch (_) { return false; }
    const d = (obj && obj.data) || {};
    return d.source === 'hook'
      && (obj.event === 'spawn_start' || obj.event === 'spawn_complete')
      && d.session_uuid === sessionId;
  });
  if (extra.length === 0) return cwdRaw;

  const merged = keyedLines(cwdRaw || '').concat(extra);
  merged.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  return merged.map((e) => e.line).join('\n') + '\n';
}

function streamLines(filePath, startOffset, onLine, opts) {
  const flushTail = !!(opts && opts.flushTail);
  let fd;
  let size;
  try {
    size = fs.statSync(filePath).size;
    fd = fs.openSync(filePath, 'r');
  } catch (_) {
    return null;
  }
  let pos = Math.max(0, startOffset || 0);
  let endOffset = pos;
  let pending = Buffer.alloc(0);
  const buf = Buffer.alloc(CHUNK_BYTES);
  try {
    while (pos < size) {
      const n = fs.readSync(fd, buf, 0, Math.min(CHUNK_BYTES, size - pos), pos);
      if (n <= 0) break;
      pos += n;
      let data = pending.length ? Buffer.concat([pending, buf.subarray(0, n)]) : buf.subarray(0, n);
      let from = 0;
      let nl;
      while ((nl = data.indexOf(10, from)) !== -1) {
        onLine(data.toString('utf8', from, nl));
        endOffset += nl - from + 1;
        from = nl + 1;
      }
      pending = Buffer.from(data.subarray(from));
      data = null;
    }
  } finally {
    try { fs.closeSync(fd); } catch (_) { /* ignore */ }
  }
  if (flushTail && pending.length) onLine(pending.toString('utf8'));
  return { endOffset, size };
}

module.exports = { spawnEventsPath, readSessionEventsRaw, streamLines, tierOfModel, requestedTierOf, agentDefaultModel };
