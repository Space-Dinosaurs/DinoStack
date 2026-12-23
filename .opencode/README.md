# DinoStack - OpenCode Adapter

DinoStack adapter for [OpenCode](https://opencode.ai).

## Concept mapping

| Concept | Claude Code | OpenCode |
|---|---|---|
| Auto-loaded rules | `~/.claude/rules/*.md` + CLAUDE.md | `AGENTS.md` + `instructions` in opencode.json |
| Conditional rules | Skill (`SKILL.md`) | Skill (`.opencode/skills/<name>/SKILL.md`) |
| Agent definitions | `~/.claude/agents/*.md` | `~/.config/opencode/agents/*.md` |
| Slash commands | `~/.claude/commands/*.md` | `~/.config/opencode/commands/*.md` |
| Lifecycle hooks | `settings.json` hooks | `plugins/session-context.ts` plugin (`session.idle`, `command.executed`, `session.created`); risk reminder embedded in skill |
| Risk reminder | UserPromptSubmit hook | Embedded in skill content, read on every load |
| Session context save | Stop hook (`stop-context.js`) | `session-context.ts` on every `session.idle`; finalization on `/ds-wrap` |

## What's adapted

- **Skill**: `dinostack` SKILL.md with opencode-compatible frontmatter. Risk classification reminder embedded directly in the skill body (since opencode lacks a UserPromptSubmit hook equivalent).
- **Agents**: every agent definition, converted to opencode markdown agent format with proper `description`, `mode: subagent`, and `permission` frontmatter. Engineers get `edit: allow, bash: allow`; read-only agents (skeptic, architect, etc.) get `edit: deny` with restricted bash.
- **Commands**: every command, converted to opencode command format with `description` and `agent: build` frontmatter. Prerequisite blockquotes stripped (opencode loads the skill via its own mechanism).
- **Rules**: Loaded via `instructions` in opencode.json rather than symlinked into a skill directory (opencode's native mechanism for auto-loading rules).
- **References**: Symlinked from `content/references/` into the skill directory, same as the Claude adapter.

## Install

```bash
git clone https://github.com/Space-Dinosaurs/DinoStack.git ~/DinoStack
bash ~/DinoStack/.opencode/install.sh
```

This installs:
- `dinostack` skill into `~/.config/opencode/skills/`
- The named agent definitions into `~/.config/opencode/agents/`
- The workflow commands into `~/.config/opencode/commands/`
- Rule instructions wired into `~/.config/opencode/opencode.json`
- The `session-context.ts` and `worker-guard.js` plugins into `~/.config/opencode/plugins/`

It also configures the activation mode (opt-out or opt-in) and installs the pre-commit hook.

## Post-install verification

```bash
ls ~/.config/opencode/skills/dinostack/SKILL.md
```

Should show the skill file. Then open OpenCode and ask: "What risk tiers does DinoStack define?" - it should reference Trivial/Low/Elevated/Elevated+Cleanup.

## Uninstall

```bash
bash .opencode/uninstall.sh
```

## Limitations

- **Hooks are a plugin**: the `session-context.ts` plugin writes this session's `.agentic/context.d/` shard and recomposes `.agentic/context.md` on every `session.idle`, runs loop-state and batch-state finalization when you invoke `/ds-wrap` (OpenCode exposes no guaranteed shutdown hook), and emits a skill-load instruction on `session.created` when `skill_auto_load: true` is set. The risk classification reminder that Claude Code delivers via `UserPromptSubmit` is embedded in the skill content instead.
- **Worker in another repository**: the `worker-guard.js` plugin limits a `cross-repo-engineer`'s file tools to its reserved worktree and keeps other callers' file tools out of it. Shell writes are not checked. If the plugin does not load, nothing is enforced and `ds-worker prepare --harness opencode` refuses; restart OpenCode after installing. `prepare` recognizes OpenCode by a process name that starts with `opencode` or `.opencode`; a build under another name, such as one run under `bun` or `node`, is not supported. `opencode serve` and `opencode attach` are untested. Procedure and all limits: `content/references/subagent-protocol.md`, "Worker in another repository".
- **No `~/.claude/agentic-engineering.json` activation config**: The activation mode config is stored at `~/.config/opencode/agentic-engineering.json` instead.
- **Agent tool restrictions differ**: Claude Code restricts tools via `tools:` frontmatter. OpenCode uses the `permission:` system. The adapter maps Write/Edit agents to `edit: allow` and read-only agents to `edit: deny` with restricted bash patterns.

## Rebuild after content changes

```bash
bash .opencode/build.sh
```

This regenerates agents and commands from `content/`. `cross-repo-engineer` also gets the full engineer rules, joined by `scripts/compose-worker-rules.py`. The skill SKILL.md and symlinks are not regenerated (they're either static or point directly to content/).