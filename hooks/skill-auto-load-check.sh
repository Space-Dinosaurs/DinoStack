#!/usr/bin/env bash
# Purpose: Handles Claude guidance refresh via session_refresh.py.
#          Emits a skill-load instruction to stdout when skill_auto_load is enabled in the
#          dinostack config AND the current turn's prompt looks like a software-development
#          request (applicability filter, DS-218 round 3). Called by Claude Code, Codex, and
#          Gemini hook handlers. Neither Codex nor Gemini always-loads the full methodology via
#          its own root file anymore: as of DS-183, .codex/AGENTS.md is a minimal trigger-load
#          stub (not an always-loaded embed), and as of DS-184, .gemini/GEMINI.md is likewise a
#          small stub pointing at the trigger-loaded dinostack skill
#          (.gemini/skills/dinostack/SKILL.md). Both harnesses now get the same nudge Claude
#          Code does, each pointed at its own skill load path - without it, a session with
#          skill_auto_load=true gets neither the resident body nor a nudge, and the skill loads
#          only if the model voluntarily follows its stub's own "load on trigger" prose.
# Public API: bash hooks/skill-auto-load-check.sh (no args; reads the selected activation config
#             for skill_auto_load, and optionally a JSON payload on stdin with a "prompt" string
#             field - two structurally-independent command substitutions, not one). No stdin
#             piped (legacy invocation shape) is a supported input and always fires when
#             skill_auto_load=true. AE_ADAPTER=gemini selects the Gemini skill_path branch
#             (Gemini has no reliable script-dir signature to detect on its own, so its hook
#             wiring must set this explicitly). Codex is auto-detected via script_dir
#             (*/.codex/hooks) - AE_ADAPTER=codex is not set anywhere in this repo, so detection
#             must not depend on it being present.
# Upstream deps: Codex uses AGENTIC_CONFIG_DIR > CODEX_HOME > ~/.claude for activation;
#                Claude/Gemini use ~/.claude. Missing/malformed selected config = silent exit
#                without fallback to another profile. Best-effort
#                stdin JSON payload, including Claude session fields, read via a single bounded os.read
#                capped at 65536 bytes (never a buffered/looping read - see Failure modes).
# Downstream consumers: .claude/install.sh (UserPromptSubmit hook), .codex/config/hooks.json
#                       (UserPromptSubmit hook), .gemini/install.sh (BeforeAgent hook)
# Failure modes: always exits 0; missing config or false flag suppresses automatic reminders; a confidently
#                non-matching prompt suppresses the banner; every stdin failure mode - select
#                timeout, partial/truncated payload, malformed JSON, missing or non-string
#                "prompt", an empty or whitespace-only "prompt" string, decode error -
#                resolves to "unknown" and FIRES (fail-open), never silently suppresses (round
#                4 Major 1: empty/whitespace prompt is absence of evidence, not a confident
#                negative, so it must fire like an absent prompt does, not suppress like a
#                genuine no-match does); the content read cannot hang past the select timeout
#                because it is a single os.read syscall, never a buffered read that loops
#                toward EOF; never blocks the hook chain.
# Performance: when skill_auto_load is false, Claude checks only immediately available
#              prompt bytes in the existing config process for refresh. When
#              skill_auto_load is true, bounded to ~1s worst case by the select() timeout, then
#              one non-blocking os.read syscall and two regex searches (the IGNORECASE
#              keyword pattern, then the case-sensitive ticket-ID pattern, short-circuited
#              via `or` so the second only runs when the first does not match) - never
#              proportional to producer behavior.

script="${BASH_SOURCE[0]:-$0}"
if [[ "$script" == /* ]]; then
  script_dir="${script%/*}"
else
  script_dir="$(cd "$(dirname "$script")" && pwd)"
fi
adapter="${AE_ADAPTER:-}"
if [[ -z "$adapter" && "$script_dir" == *"/.codex/hooks" ]]; then
  adapter="codex"
fi
adapter="${adapter:-claude}"

ae_config="$HOME/.claude/agentic-engineering.json"
if [[ "$adapter" == "codex" && -n "${AGENTIC_CONFIG_DIR:-${CODEX_HOME:-}}" ]]; then
  ae_config="${AGENTIC_CONFIG_DIR:-$CODEX_HOME}/agentic-engineering.json"
fi

refresh_check="
import json, os, select, sys
def check_refresh(payload, matched=False):
    prompt = payload.get('prompt')
    if sys.argv[2] != 'claude' or not isinstance(prompt, str):
        return
    try:
        sys.path.insert(0, sys.argv[3])
        if prompt.strip().casefold() == 'dinostack refresh':
            from session_refresh import refresh
            response = refresh('claude', payload)
            print(json.dumps(response) if response else 'no_match')
            sys.exit(0)
        from lib.refresh_probe import probe
        update = probe('claude', payload)
        if update:
            context = (os.environ['SKILL_HINT'] + '\n' if matched else '') + update
            print(json.dumps(dict(hookSpecificOutput=dict(hookEventName='UserPromptSubmit', additionalContext=context))))
            sys.exit(0)
    except Exception:
        pass
"

skill_auto_load=$(python3 -I -B -S -c "$refresh_check
try:
    with open(sys.argv[1]) as f:
        val = json.load(f).get('skill_auto_load', False)
except Exception:
    val = False
if val is not True and sys.argv[2] == 'claude' and select.select([sys.stdin], [], [], 0)[0]:
    check_refresh(json.loads(os.read(0, 65536)))
print('true' if val is True else 'false')
" "$ae_config" "$adapter" "$script_dir" 2>/dev/null || echo "false")

# Structurally independent of the substitution above: this one's failure mode is
# "unknown" (fire), never "false" (silence). A hard death here (process kill,
# exception, timeout) must never be conflatable with a confidently-false config flag -
# that conflation is exactly what round 1 and round 2 got wrong (see module manifest).
content_state="$skill_auto_load"
if [[ "$skill_auto_load" == "true" ]]; then
  case "$adapter" in
    gemini)
      skill_path="$HOME/.gemini/skills/dinostack/SKILL.md"
      load_instruction="invoke the dinostack skill (activate_skill), or read $skill_path directly if activate_skill is unavailable in this session"
      ;;
    codex)
      skill_path="$HOME/.agents/skills/dinostack-codex/SKILL.md"
      load_instruction="read $skill_path"
      ;;
    *)
      skill_path="$HOME/.claude/skills/dinostack/SKILL.md"
      load_instruction="read $skill_path"
      ;;
  esac
  hint="SKILL CHECK [dinostack]: skill_auto_load=true.
Before responding to any software development request, $load_instruction.
Do not implement directly - follow the delegation and risk classification protocol in that file."
  content_state=$(SKILL_HINT="$hint" python3 -I -B -S -c "$refresh_check
import re
try:
    ready, _, _ = select.select([sys.stdin], [], [], 1.0)
    if not ready:
        print('unknown')
    else:
        # os.read is a single syscall returning whatever is currently available.
        # It never loops toward EOF like sys.stdin.read()/TextIOWrapper.read() do -
        # that looping is what defeated the select() bound in round 2.
        data = os.read(sys.stdin.fileno(), 65536)
        payload = json.loads(data.decode('utf-8'))
        prompt = payload.get('prompt')
        # An empty or whitespace-only string is absence of evidence, not a negative
        # determination - it must resolve to 'unknown' (fire) via the except branch,
        # never fall through to the pattern match on '' (which would report
        # 'no_match' and silently suppress the banner every turn - round 4 Major 1).
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError('prompt missing, not a string, or empty/whitespace-only')
        pattern = re.compile(
            r'\b(code|edit|debug|test|deploy|architect|refactor|depend|implement|'
            r'ticket|build|script|commit|merge|spawn|agent|plan|git|orchestrat|'
            r'review|bug|hook|page|icon|button|menu|mockup|design|admin|'
            r'screen|logo|render|api|endpoint|template|feature|fix|broken|revert|'
            r'border)|'
            r'\bdemos?\b|\bpr\b|pull request|\bworktrees?\b|\bconductors?\b|\breap(?:ing)?\b',
            re.IGNORECASE,
        )
        # Ticket IDs (e.g. AUT-930, DS-45) are case-sensitive by convention -
        # a lowercase ab-12 must not match, so this runs as a separate check
        # rather than folding into the IGNORECASE pattern above.
        ticket_pattern = re.compile(r'\b[A-Z]{2,6}-\d{2,5}\b')
        matched = bool(pattern.search(prompt)) or bool(ticket_pattern.search(prompt))
        check_refresh(payload, matched)
        print('match' if matched else 'no_match')
except Exception:
    print('unknown')
" "$ae_config" "$adapter" "$script_dir" 2>/dev/null || echo "unknown")
fi

if [[ "$content_state" == '{'* ]]; then
  printf '%s\n' "$content_state"
  exit 0
fi

if [[ "$skill_auto_load" == "true" && "$content_state" != "no_match" ]]; then
  printf '%s\n' "$hint"
fi

exit 0
