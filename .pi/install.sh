#!/usr/bin/env bash
# Purpose: Install the native Pi coding agent adapter globally while keeping project-local discovery working.
# Public API: `bash .pi/install.sh [--mode=opt-in|--mode=opt-out] [--profile=relaxed|default|strict]`.
#   Also accepts --config-dir=<dir> / AGENTIC_CONFIG_DIR / PI_CODING_AGENT_DIR
#   to redirect the pi config dir for per-profile installs (default ~/.pi/agent).
# Upstream deps: .pi/build.sh, ~/.pi/agent resource directories.
# Downstream consumers: Pi startup resource discovery.
# Failure modes: exits non-zero if build fails or destination conflicts with non-owned files.
# Performance: standard.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export REPO_DIR

# shellcheck source=scripts/lib/prune-stale-skill-dir.sh
[[ -f "$REPO_DIR/scripts/lib/prune-stale-skill-dir.sh" ]] && . "$REPO_DIR/scripts/lib/prune-stale-skill-dir.sh" || {
  echo "  ! scripts/lib/prune-stale-skill-dir.sh not found - stale skill dir prune skipped"
}

# shellcheck source=scripts/lib/identity.sh
[[ -f "$REPO_DIR/scripts/lib/identity.sh" ]] && . "$REPO_DIR/scripts/lib/identity.sh" || {
  echo "  ! scripts/lib/identity.sh not found - identity setup skipped"
}

AE_MODE_FLAG=""
AE_PROFILE_FLAG=""
AE_IDENTITY_FLAG=""
AE_NO_IDENTITY=false
for arg in "$@"; do
  case "$arg" in
    --mode=opt-in|--mode=opt-out) AE_MODE_FLAG="${arg#--mode=}" ;;
    --mode=*) echo "  ! ignoring unknown --mode value: ${arg#--mode=} (expected opt-in or opt-out)" ;;
    --profile=relaxed|--profile=default|--profile=strict) AE_PROFILE_FLAG="${arg#--profile=}" ;;
    --profile=*) echo "  ! ignoring unknown --profile value: ${arg#--profile=} (expected relaxed, default, or strict)" ;;
    --identity=*)
      AE_IDENTITY_FLAG="${arg#--identity=}"
      ;;
    --no-identity)
      AE_NO_IDENTITY=true
      ;;
    --config-dir=*)
      AE_CONFIG_DIR_FLAG="${arg#--config-dir=}"
      ;;
  esac
done

echo "Building Pi coding agent adapter..."
# Claude Code first (root AGENTS.md): outside DS_ALL_HARNESSES=1 this installs
# the committed files instead of rebuilding them from a content/ they may lag,
# so the checkout stays clean for ds-update between catch-ups.
if [[ "${DS_ALL_HARNESSES:-}" == "1" ]]; then
  bash "$REPO_DIR/.pi/build.sh"
fi

# Activation config path defaults to the shared $HOME location but is also
# redirectable via --config-dir so multi-tenant installs do not clobber each
# other or the shared $HOME/.claude/agentic-engineering.json across harnesses.
AE_CONFIG_PATH="$HOME/.claude/agentic-engineering.json"
# Resolve the harness config dir up-front (this var is also used later for
# SKILL_DST / PROMPT_DST / EXT_DST). Default mirrors PI_CODING_AGENT_DIR
# and the --config-dir / AGENTIC_CONFIG_DIR redirect (set later in this file
# at the skill-install section, but needed here too to compute the redirect
# target for AE_CONFIG_PATH).
PI_CONFIG_DIR="${AE_CONFIG_DIR_FLAG:-${AGENTIC_CONFIG_DIR:-${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}}}"
if declare -f _ae_identity_bind_config_dir >/dev/null; then
  if [[ -n "${AGENTIC_CONFIG_DIR:-${PI_CODING_AGENT_DIR:-}}" ]]; then
    _ae_identity_bind_config_dir "$PI_CONFIG_DIR" true
  else
    # --config-dir is install-time only and is not visible to later Pi
    # sessions. Without a runtime env binding, keep identity global rather
    # than create an unreachable profile identity.
    _ae_identity_bind_config_dir "$PI_CONFIG_DIR" false
  fi
fi
if [[ -n "${AE_CONFIG_DIR_FLAG:-${AGENTIC_CONFIG_DIR:-${PI_CODING_AGENT_DIR:-}}}" ]]; then
  AE_CONFIG_PATH="$PI_CONFIG_DIR/agentic-engineering.json"
fi
# Symlink guard: refuse if the activation config dir is a symlinked dir.
# mkdir -p silently follows dir symlinks (CWE-59).
target_dir="$(dirname "$AE_CONFIG_PATH")"
[[ -L "$target_dir" ]] && {
  echo "  ! refusing to install through symlinked config dir: $target_dir" >&2
  exit 1
}
mkdir -p "$target_dir"

json_get() {
  local key="$1"
  python3 - "$AE_CONFIG_PATH" "$key" <<'PY' 2>/dev/null || true
import json, sys
path, key = sys.argv[1], sys.argv[2]
try:
    with open(path) as f:
        print(json.load(f).get(key, ""))
except Exception:
    print("")
PY
}

write_config() {
  local mode="$1"
  local profile="$2"
  python3 - "$AE_CONFIG_PATH" "$mode" "$profile" <<'PY'
import json, sys, os, datetime
path, mode, profile = sys.argv[1], sys.argv[2], sys.argv[3]
# Read existing config or start fresh
if os.path.exists(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        data = {}
else:
    data = {}
# Always overwrite these keys
data["mode"] = mode
data["profile"] = profile
data["set_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
# skill_auto_load: preserve existing; prompt only on fresh install (key absent)
if "skill_auto_load" not in data:
    try:
        with open("/dev/tty", "r+") as tty:
            tty.write("Auto-load dinostack skill at session start? [y/N] ")
            tty.flush()
            answer = (tty.readline() or "").strip().lower()
        data["skill_auto_load"] = answer in ("y", "yes")
    except OSError:
        data["skill_auto_load"] = False
# Write back
# Symlink guard: refuse to write through a symlinked JSON path. open("w")
# silently follows the link and truncates the real target (CWE-59). Mirror of
# .claude/install.sh ae_write_config guard.
if os.path.islink(path):
    sys.stderr.write(f"refusing to write through symlink: {path}\n")
    sys.exit(1)
with open(path, "w") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
PY
}

existing_mode="$(json_get mode)"
existing_profile="$(json_get profile)"
mode="${existing_mode:-opt-out}"
profile="${existing_profile:-default}"

if [[ -n "$AE_MODE_FLAG" ]]; then
  mode="$AE_MODE_FLAG"
elif [[ -z "$existing_mode" && -t 0 ]]; then
  echo ""
  echo "Activation mode:"
  echo "  [1] opt-out (default) - active on every project unless AGENTS.md opts out"
  echo "  [2] opt-in           - dormant until AGENTS.md opts in"
  while true; do
    read -r -p "  Choice [1]: " choice
    choice="${choice:-1}"
    case "$choice" in
      1) mode="opt-out"; break ;;
      2) mode="opt-in"; break ;;
      *) echo "  ! please enter 1 or 2" ;;
    esac
  done
fi

if [[ -n "$AE_PROFILE_FLAG" ]]; then
  profile="$AE_PROFILE_FLAG"
fi
write_config "$mode" "$profile"
echo "  + activation config written to $AE_CONFIG_PATH (mode=$mode, profile=$profile)"

PI_HOME="$PI_CONFIG_DIR"
SKILL_SRC="$REPO_DIR/.pi/skills/dinostack"
SKILL_DST="$PI_HOME/skills/dinostack"
PROMPT_SRC="$REPO_DIR/.pi/prompts"
PROMPT_DST="$PI_HOME/prompts"
EXT_SRC="$REPO_DIR/.pi/extensions/dinostack"
EXT_DST="$PI_HOME/extensions/dinostack"

# Symlink guard: refuse if the pi harness config dir is a symlinked dir.
# mkdir -p silently follows dir symlinks (CWE-59).
[[ -L "$PI_HOME" ]] && {
  echo "  ! refusing to install through symlinked config dir: $PI_HOME" >&2
  exit 1
}
mkdir -p "$SKILL_DST" "$PROMPT_DST" "$EXT_DST"

# Remove stale pre-rename skill and extension directories left at
# skills/agentic-engineering and extensions/agentic-engineering by a
# pre-rename install. The skill dir gets real SKILL.md/METHODOLOGY.md copies
# alongside symlinked commands/references/rules/agents; the extension dir
# holds only a symlinked index.ts.
if command -v ae_prune_stale_skill_dir >/dev/null 2>&1; then
  ae_prune_stale_skill_dir "$(dirname "$SKILL_DST")/agentic-engineering" "$REPO_DIR" SKILL.md METHODOLOGY.md || true
  ae_prune_stale_skill_dir "$(dirname "$EXT_DST")/agentic-engineering" "$REPO_DIR" || true
fi

cp "$SKILL_SRC/SKILL.md" "$SKILL_DST/SKILL.md"
cp "$SKILL_SRC/METHODOLOGY.md" "$SKILL_DST/METHODOLOGY.md"
echo "  + skill files copied to $SKILL_DST"

link_abs() {
  local src="$1"
  local dst="$2"
  if [[ -L "$dst" ]]; then
    local current
    current="$(readlink "$dst")"
    if [[ "$current" == "$src" ]]; then
      echo "  = $(basename "$dst") (already linked)"
    elif [[ "$current" == "$REPO_DIR"/* ]]; then
      rm "$dst"
      ln -s "$src" "$dst"
      echo "  ~ $(basename "$dst") (re-linked)"
    else
      echo "  ! $(basename "$dst") exists as a symlink outside this repo - leaving it"
    fi
  elif [[ -e "$dst" ]]; then
    echo "install.sh: $dst exists and is not a symlink" >&2
    exit 1
  else
    ln -s "$src" "$dst"
    echo "  + $(basename "$dst")"
  fi
}

link_abs "$REPO_DIR/content/commands" "$SKILL_DST/commands"
link_abs "$REPO_DIR/content/references" "$SKILL_DST/references"
link_abs "$REPO_DIR/content/rules" "$SKILL_DST/rules"
link_abs "$REPO_DIR/content/agents" "$SKILL_DST/agents"

for src in "$PROMPT_SRC/"*.md; do
  name="$(basename "$src")"
  link_abs "$src" "$PROMPT_DST/$name"
done

# ---------------------------------------------------------------------------
# Remove stale pre-DS-26 prompt symlinks
#
# DS-26 renamed all 25 methodology commands to a ds- prefix. This is a
# LITERAL hand-enumerated allowlist of the 25 OLD names - never a glob or a
# set-difference against $PROMPT_DST. That directory is a shared,
# operator-owned user-level location that may contain files we do not own;
# scanning it and removing anything not in our generated set would delete
# operator files we have no business touching. Only entries in this exact
# allowlist are candidates, and even then only removed if the symlink
# target resolves inside this methodology checkout (mirrors link_abs's own
# "$current" == "$REPO_DIR"/* check).
# ---------------------------------------------------------------------------

_ae_stale_pre_ds26_prompts=(
  agentic-config.md agentic-cost.md agentic-disable.md agentic-help.md
  agentic-identity.md agentic-status.md brief.md cleanup-worktrees.md
  configure-team.md feedback-triage.md implement-ticket.md init-project.md
  memory-update.md migrate-project.md prune-harness.md pull-and-install.md
  representation-audit.md skeptic.md skill-candidates.md
  test-suite-comprehension.md ticket-status-sync.md ticket-triage.md
  update-agentic-engineering.md wrap-deferred.md wrap.md
)
for _ae_old_name in "${_ae_stale_pre_ds26_prompts[@]}"; do
  _ae_old_dst="$PROMPT_DST/$_ae_old_name"
  if [[ -L "$_ae_old_dst" ]]; then
    _ae_current_target="$(readlink "$_ae_old_dst")"
    if [[ "$_ae_current_target" == "$REPO_DIR"/* ]]; then
      rm "$_ae_old_dst"
      echo "  - removed $_ae_old_name (stale pre-DS-26 prompt symlink)"
    fi
  fi
done

# ---------------------------------------------------------------------------
# Remove stale post-DS-26 prompt symlinks (renamed or deleted commands)
#
# A command can also be renamed after DS-26 (its own ds- prefix stays,
# only the basename changes) or deleted outright. Same allowlist
# discipline as above: literal old names only, never a glob or
# set-difference against $PROMPT_DST.
# ---------------------------------------------------------------------------

_ae_stale_renamed_prompts=(
  ds-pull-and-install.md
  ds-prune-harness.md
)
for _ae_old_name in "${_ae_stale_renamed_prompts[@]}"; do
  _ae_old_dst="$PROMPT_DST/$_ae_old_name"
  if [[ -L "$_ae_old_dst" ]]; then
    _ae_current_target="$(readlink "$_ae_old_dst")"
    if [[ "$_ae_current_target" == "$REPO_DIR"/* ]]; then
      rm "$_ae_old_dst"
      echo "  - removed $_ae_old_name (stale renamed or deleted prompt symlink)"
    fi
  fi
done

link_abs "$EXT_SRC/index.ts" "$EXT_DST/index.ts"
link_abs "$EXT_SRC/compact-reload.js" "$EXT_DST/compact-reload.js"

# ---------------------------------------------------------------------------
# Install bin/ scripts to ~/.local/bin (no sudo, idempotent, non-TTY safe)
# ---------------------------------------------------------------------------

ae_install_bins() {
  local bin_src="$REPO_DIR/bin"
  local bin_dst="$HOME/.local/bin"
  local path_created=false

  if [[ ! -d "$bin_src" ]]; then
    echo "  [skip] bin/ source directory not found: $bin_src"
    return
  fi

  # Resolve target directory
  if [[ -d "$bin_dst" ]] && echo ":$PATH:" | grep -q ":$bin_dst:"; then
    # ~/.local/bin exists and is on PATH - use it directly
    true
  else
    # Create ~/.local/bin if absent
    if [[ ! -d "$bin_dst" ]]; then
      mkdir -p "$bin_dst"
      path_created=true
    fi
  fi

  # Symlink each file in bin/ (skip test directory and non-executable files)
  local linked=0
  local refreshed=0
  local skipped=0
  for src_file in "$bin_src"/agentic-* "$bin_src"/ds-*; do
    [[ -e "$src_file" ]] || continue
    [[ -f "$src_file" ]] || continue
    local name
    name="$(basename "$src_file")"
    local dst_file="$bin_dst/$name"

    if [[ -L "$dst_file" ]]; then
      local current_target
      current_target="$(readlink "$dst_file")"
      if [[ "$current_target" == "$src_file" ]]; then
        echo "  = $name (already linked)"
      elif [[ "$current_target" == "$REPO_DIR/bin/"* ]]; then
        ln -sfn "$src_file" "$dst_file"
        echo "  ~ $name (refreshed)"
        refreshed=$((refreshed + 1))
      else
        echo "  ! $name (symlink points elsewhere: $current_target - skipping)"
        skipped=$((skipped + 1))
      fi
    elif [[ -e "$dst_file" ]]; then
      echo "  ! $name (real file at destination - skipping to preserve)"
      skipped=$((skipped + 1))
    else
      ln -sfn "$src_file" "$dst_file"
      echo "  + $name -> $dst_file"
      linked=$((linked + 1))
    fi
  done

  if [[ "$path_created" == "true" ]]; then
    if [[ -t 0 ]] || [[ -r /dev/tty ]]; then
      echo ""
      echo "  Created ~/.local/bin and linked agentic binaries."
      echo "  Add this to your PATH: export PATH=\"\$HOME/.local/bin:\$PATH\""
      echo "  (add to ~/.zshrc or ~/.bashrc to make it permanent)"
      echo ""
    fi
  fi
}

echo ""
echo "Linking bin/ scripts to PATH..."
ae_install_bins

# ---------------------------------------------------------------------------
# Developer identity
# ---------------------------------------------------------------------------
if declare -f _ae_setup_identity >/dev/null; then
  echo ""
  echo "Developer identity..."
  _ae_setup_identity
  _ae_identity_guidance
fi

echo ""
echo "Pi coding agent adapter install complete."
echo "Project-local: .pi/skills/ and .pi/prompts/ are auto-discovered in this repo."
echo "Global: skill installed to ~/.pi/agent/skills/, prompts linked to ~/.pi/agent/prompts/, and extension linked to ~/.pi/agent/extensions/."
echo "Use: pi, then /skill:dinostack or slash prompts such as /ds-brief and /ds-wrap."
