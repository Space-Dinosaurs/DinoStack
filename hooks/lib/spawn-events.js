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
 *     tolerated; N is 1-4 and not followed by a word character, `+`,
 *     `.<digit>`, `-<word>` other than a model family, or whitespace then
 *     or/above/below or an `and` that does not start a `Word:` field (a
 *     floor word above/below/higher/lower never does), all
 *     case-insensitive; so `Tier: 3. Risk`, `Tier: 3, why`, `Tier: 3-opus`
 *     and `Tier: 3 and Risk: Elevated` count while `Tier: 3 or above`,
 *     `Tier: 3 AND ABOVE`, `Tier: 3 and above: required`, `Tier: 3.5` and
 *     `Tier: 2-ish` do not), else
 *     tierOfModel(model), else tierOfModel(roleModel).
 *   agentDefaultModel(agentName, cwd, projectRoot) -> string|null
 *     The frontmatter `model:` of the agent whose frontmatter `name:` is
 *     agentName, read only from the project agents dirs (`.claude/agents`
 *     in cwd and each parent up to projectRoot, closest first) and then the
 *     user agents dir (`<resolveClaudeConfigDir()>/agents`). Managed-settings
 *     agents, `--agents` JSON, plugin agents and `--add-dir` agents are not
 *     read, so an agent defined only there, or overridden by a managed or
 *     `--agents` definition, resolves wrongly or to null. Per dir,
 *     `<agentName>.md` is tried first, then a recursive scan (depth
 *     AGENT_SCAN_MAX_DEPTH, symlinked dirs not followed) with its own budget
 *     of AGENT_SCAN_MAX_FILES files, so one crowded dir cannot hide a later
 *     dir's agent; a call visits at most AGENT_WALK_MAX_LEVELS + 1 dirs.
 *     Only regular files are read,
 *     up to AGENT_HEAD_MAX_BYTES each (in AGENT_HEAD_CHUNK_BYTES steps until
 *     the frontmatter closes), with a UTF-8 BOM stripped. As in Claude Code,
 *     the frontmatter ends at the first `---` after its opening line, even
 *     mid-line, and a file is skipped when it is missing or not on line 1,
 *     has no non-empty string top-level `name:` or `description:` (null,
 *     boolean, number, list and mapping values are not strings), or its
 *     name starts with `-`, contains `:` after NFKC normalization or
 *     exceeds 256 characters; a name may contain spaces. Known gaps, all
 *     in frontmatterFields: frontmatter that is not valid YAML is not
 *     detected, so a file Claude Code skips for that reason can still
 *     supply a model here; a quoted value, on the key's line or the next
 *     indented one, is read from its first line only; a block scalar reads
 *     as a plain value continued from its indicator onto its content lines
 *     (`|` then `text` reads `| text`), so a block-scalar name never
 *     matches the name Claude Code reads and an empty block-scalar
 *     description counts as present; a `[`/`{` value that does not close
 *     at the end of its line is read as a string; a tag is read as part of
 *     the value (`!!str 42` reads `!!str 42`, where YAML gives `42`); an
 *     explicit `? key` entry is not read as a key, and a `? k` value on the
 *     next indented line reads as a string where YAML gives a mapping.
 *     null when no agent matches or it has no string `model:`.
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
 *   one file head on a direct name hit in the closest dir, else up to
 *   AGENT_SCAN_MAX_FILES + 1 heads per existing agents dir (usually one
 *   8 KiB chunk each).
 */

'use strict';

const fs = require('fs');
const path = require('path');
const { resolveAgenticCwd, resolveMainRepoRoot } = require('./repo-root.js');
const { resolveClaudeConfigDir } = require('./config-dir.js');

const CHUNK_BYTES = 1024 * 1024;
const TS_RE = /"ts"\s*:\s*"([^"]+)"/;
const MODEL_FAMILY_TIERS = [['fable', 4], ['opus', 3], ['sonnet', 2], ['haiku', 1]];
const anyCase = (word) => word.replace(/[a-z]/g, (c) => `[${c}${c.toUpperCase()}]`);
const MODEL_WORDS = MODEL_FAMILY_TIERS.map(([family]) => anyCase(family)).join('|');
const FLOOR_WORDS = ['above', 'below', 'higher', 'lower'].map(anyCase).join('|');
const TIER_NOT_DECLARATION = [
  '[\\w+]',
  '\\.\\d',
  `-(?!(?:${MODEL_WORDS})\\b)\\w`,
  `[ \\t]+(?:${['or', 'above', 'below'].map(anyCase).join('|')})\\b`,
  `[ \\t]+${anyCase('and')}\\b(?![ \\t]+(?!(?:${FLOOR_WORDS})\\b)[A-Za-z][\\w-]*:)`,
].join('|');
const TIER_LINE_RE = new RegExp(
  `^[ \\t]*(?:(?:[-*+]|\\d+[.)])[ \\t]+)?(?:\\*\\*)?Tier:(?:\\*\\*)?[ \\t]*([1-4])(?!${TIER_NOT_DECLARATION})`, 'm');
const AGENT_HEAD_CHUNK_BYTES = 8192;
const AGENT_HEAD_MAX_BYTES = 65536;
const AGENT_SCAN_MAX_FILES = 200;
const AGENT_SCAN_MAX_DEPTH = 5;
const AGENT_WALK_MAX_LEVELS = 32;
const AGENT_NAME_MAX_CHARS = 256;
const FRONTMATTER_OPEN_RE = /^\uFEFF?---/;
const FRONTMATTER_RE = /^\uFEFF?---[^\S\n]*\n([\s\S]*?)---/;
const FIELD_KEYS = ['name', 'description', 'model'];
const MAPPING_KEY_RE = /^(?:[^\s#'"\-?][^:]*|"(?:[^"\\]|\\.)*"[ \t]*|'(?:[^']|'')*'[ \t]*):(?:[ \t]|$)/;
const YAML_NULL_RE = /^(?:~|null|Null|NULL)?$/;
const YAML_NON_STRING_RE = new RegExp([
  '(?:true|True|TRUE|false|False|FALSE)',
  '[-+]?[0-9]+', '0o[0-7]+', '0x[0-9a-fA-F]+',
  '[-+]?(?:\\.[0-9]+|[0-9]+(?:\\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?',
  '[-+]?\\.(?:inf|Inf|INF)', '\\.(?:nan|NaN|NAN)',
].map((alt) => `^${alt}$`).join('|'));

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

// O_NONBLOCK so a FIFO named *.md cannot block the open; fstat then rejects
// anything that is not a regular file.
function readHead(filePath) {
  let fd;
  try {
    fd = fs.openSync(filePath, fs.constants.O_RDONLY | (fs.constants.O_NONBLOCK || 0));
  } catch (_) {
    return null;
  }
  try {
    if (!fs.fstatSync(fd).isFile()) return null;
    const buf = Buffer.alloc(AGENT_HEAD_MAX_BYTES);
    let total = 0;
    while (total < AGENT_HEAD_MAX_BYTES) {
      const n = fs.readSync(fd, buf, total, Math.min(AGENT_HEAD_CHUNK_BYTES, AGENT_HEAD_MAX_BYTES - total), total);
      if (n <= 0) break;
      total += n;
      const text = buf.toString('utf8', 0, total);
      if (!FRONTMATTER_OPEN_RE.test(text) || FRONTMATTER_RE.test(text)) break;
    }
    return buf.toString('utf8', 0, total);
  } catch (_) {
    return null;
  } finally {
    try { fs.closeSync(fd); } catch (_) { /* ignore */ }
  }
}

function leadingWidth(line) {
  let i = 0;
  while (i < line.length && (line[i] === ' ' || line[i] === '\t')) i += 1;
  return i;
}

// The `{key, rest}` of a `key: value` line for one of FIELD_KEYS (bare or
// quoted key, optionally followed by spaces before the colon), else null.
function fieldOf(line) {
  for (const key of FIELD_KEYS) {
    for (const spelled of [key, `"${key}"`, `'${key}'`]) {
      if (!line.startsWith(spelled)) continue;
      const colon = spelled.length + leadingWidth(line.slice(spelled.length));
      if (line[colon] !== ':') continue;
      const rest = line.slice(colon + 1);
      if (rest === '' || rest[0] === ' ' || rest[0] === '\t') return { key, rest: rest.trim() };
    }
  }
  return null;
}

function unquote(rest) {
  const q = rest[0];
  let end = -1;
  for (let i = 1; i < rest.length && end === -1; i += 1) {
    if (q === '"' && rest[i] === '\\') i += 1;
    else if (q === "'" && rest[i] === "'" && rest[i + 1] === "'") i += 1;
    else if (rest[i] === q) end = i;
  }
  const inner = end === -1 ? rest.slice(1) : rest.slice(1, end);
  if (q === "'") return inner.replace(/''/g, "'");
  try {
    return JSON.parse(`"${inner}"`);
  } catch (_) {
    return inner;
  }
}

// True when text opens with `[` or `{` and that bracket closes at its end.
function isFlowCollection(text) {
  if (text[0] !== '[' && text[0] !== '{') return false;
  let depth = 0;
  for (let i = 0; i < text.length; i += 1) {
    if (text[i] === '[' || text[i] === '{') depth += 1;
    else if ((text[i] === ']' || text[i] === '}') && --depth === 0) return i === text.length - 1;
  }
  return false;
}

function dropComment(text) {
  const comment = text.search(/[ \t]#/);
  return (comment === -1 ? text : text.slice(0, comment)).trim();
}

// The string a field's value resolves to, or null when it is absent, empty,
// null, a boolean, a number, a list or a mapping under the YAML 1.2 core
// schema. more holds the trimmed lines indented deeper than the key that
// follow it (comment lines dropped): an empty value reads its first line by
// these same rules, and a plain value continued on them is one string, with
// a ` #` comment dropped from each line. A block scalar reads as a plain
// value continued from its indicator (`|`, `>-`) onto its content lines.
function scalarOf(rest, more) {
  if (rest === '' || rest[0] === '#') {
    if (!more.length || MAPPING_KEY_RE.test(more[0])) return null;
    return scalarOf(more[0], more.slice(1));
  }
  if (rest[0] === '"' || rest[0] === "'") return unquote(rest);
  const plain = dropComment(rest);
  if (plain === '-' || plain.startsWith('- ')) return null;
  if (more.length) return [plain, ...more.map(dropComment)].join(' ');
  return YAML_NULL_RE.test(plain) || YAML_NON_STRING_RE.test(plain) || isFlowCollection(plain) ? null : plain;
}

// The name, description and model values of the frontmatter's top-level
// lines (those at the first content line's indentation). This is not a YAML
// parser and does not check that the frontmatter parses: a file Claude Code
// skips because its YAML is invalid is still read here. A quoted value is
// read from its own line only.
function frontmatterFields(text) {
  const lines = text.split(/\r?\n/);
  const fields = new Map();
  let indent = -1;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const width = leadingWidth(line);
    if (width === line.length || line[width] === '#') continue;
    if (indent === -1) indent = width;
    const field = width === indent ? fieldOf(line.slice(width)) : null;
    if (!field) continue;
    const more = [];
    while (i + 1 < lines.length) {
      const next = lines[i + 1];
      const w = leadingWidth(next);
      if (w < next.length && next[w] !== '#' && w <= indent) break;
      if (w < next.length && next[w] !== '#') more.push(next.trim());
      i += 1;
    }
    fields.set(field.key, scalarOf(field.rest, more));
  }
  return fields;
}

function agentFrontmatter(filePath) {
  const head = readHead(filePath);
  const fm = head === null ? null : FRONTMATTER_RE.exec(head);
  if (!fm) return null;
  const fields = frontmatterFields(fm[1]);
  const name = fields.get('name');
  if (!name || !fields.get('description')) return null;
  if (name.startsWith('-') || name.normalize('NFKC').includes(':') || name.length > AGENT_NAME_MAX_CHARS) return null;
  const model = fields.get('model');
  return { name, model: model && model.trim() ? model.trim() : null };
}

// Recursive, as Claude Code scans agents dirs; symlinked directories are not
// descended (Dirent.isDirectory() is false for a link), so a link loop cannot
// recurse.
function scanAgents(dir, agentName, budget, depth, skipFile) {
  let entries;
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch (_) {
    return null;
  }
  entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  const subdirs = [];
  for (const entry of entries) {
    if (entry.isDirectory()) {
      subdirs.push(entry.name);
      continue;
    }
    if (!entry.name.endsWith('.md') || entry.name === skipFile) continue;
    if (budget.left <= 0) return null;
    budget.left -= 1;
    const fm = agentFrontmatter(path.join(dir, entry.name));
    if (fm && fm.name === agentName) return fm;
  }
  if (depth >= AGENT_SCAN_MAX_DEPTH) return null;
  for (const sub of subdirs) {
    const hit = scanAgents(path.join(dir, sub), agentName, budget, depth + 1, null);
    if (hit || budget.left <= 0) return hit;
  }
  return null;
}

function agentInDir(dir, agentName, budget) {
  const directFile = `${agentName}.md`;
  const direct = agentFrontmatter(path.join(dir, directFile));
  if (direct && direct.name === agentName) return direct;
  return scanAgents(dir, agentName, budget, 0, directFile);
}

function projectAgentDirs(cwd, projectRoot) {
  let dir;
  try {
    dir = fs.realpathSync(cwd);
  } catch (_) {
    dir = cwd;
  }
  const root = typeof projectRoot === 'string' && projectRoot ? projectRoot : dir;
  const dirs = [];
  for (let i = 0; i < AGENT_WALK_MAX_LEVELS; i += 1) {
    dirs.push(path.join(dir, '.claude', 'agents'));
    const parent = path.dirname(dir);
    const rel = path.relative(root, parent);
    if (dir === root || parent === dir || rel === '..' || rel.startsWith(`..${path.sep}`) || path.isAbsolute(rel)) break;
    dir = parent;
  }
  return dirs;
}

function agentDefaultModel(agentName, cwd, projectRoot) {
  if (typeof agentName !== 'string' || !agentName) return null;
  const dirs = typeof cwd === 'string' && cwd ? projectAgentDirs(cwd, projectRoot) : [];
  dirs.push(path.join(resolveClaudeConfigDir(), 'agents'));
  for (const dir of dirs) {
    const agent = agentInDir(dir, agentName, { left: AGENT_SCAN_MAX_FILES });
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
