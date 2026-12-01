#!/usr/bin/env python3
"""
Regression tests for agentic-models: scoring, ranking, payload shape.

Test groups:
  1. test_score_substring_match - hint substrings match case-insensitively.
  2. test_score_negative_penalty - "haiku" demotes architect-role picks.
  3. test_score_preview_penalty - preview / experimental models lose tie-breaks.
  4. test_rank_orders_by_score_then_alpha - ranking is deterministic.
  5. test_suggestions_shape - payload has models[], roles{} (9 keys), reviewer_pool[].
  6. test_suggestions_handles_empty_models - empty input yields None primaries.
  7. test_suggestions_distinct_families - reviewer pool pulls from >=2 families.
  8. test_fable_ranks_first_for_skeptic - claude-fable-5-1 outranks claude-opus-4-8
     for skeptic in ROLE_HINTS (DS-226).
  9. test_reviewer_pool_does_not_favor_fable_over_opus - REVIEWER_POOL_HINTS scores
     fable <= opus, so the pool never defaults to the most expensive model (DS-226
     round 2).
  10. test_cli_help_runs - `--help` exits 0 (Issue #1 regression: main() must be
      defined).
  11. test_cli_positional_args_json - positional model args + --json produce a
      ranking payload with models[]/roles/reviewer_pool.
  12. test_resolve_tier4_without_tier4_resolves_to_tier3 - a provider map with
      no Tier 4 resolves a Tier 4 request to its Tier 3.
  13. test_resolve_tier4_fable_excluded_by_available_models - an effective
      availableModels without fable resolves Tier 4 to opus.
  14. test_resolve_below_floor_reports_never_upward - a floor of 3 with no
      Tier 3 available reports below_floor (CLI exit 3) and never picks Tier 4.
  15-19. effective_allowlist scope merge, managed file + drop-ins, alias
      matching, malformed tier-map, harness detection and project root.
  20-24. tier-map fall-through, deniedModels matching, managed-only keys,
      --settings inline JSON and warnings, nothing allowed with a floor.
  25-31. provider-scoped alias substitution, the one-Fable-version deny,
      invalid managed values, CLAUDE_CONFIG_DIR, _canon_id spellings,
      tier-map precedence and fall-through, no upward resolution.
  32-36. documented alias models per provider, provider precedence, pinned
      values, Bedrock/Mantle provider-form prefixes, unplaceable denies.
  37. modelOverrides keys are matched by their Anthropic id.
  38. AWS profile files parsed like the SDK; bad or blocking files never crash.

Run with: python3 -m pytest bin/tests/test_agentic_models.py -x
       or: python3 bin/tests/test_agentic_models.py
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Load agentic-models as a module (no .py extension)
# ---------------------------------------------------------------------------
_BIN_PATH = Path(__file__).parent.parent / "agentic-models"
_loader = importlib.machinery.SourceFileLoader("agentic_models", str(_BIN_PATH))
_spec = importlib.util.spec_from_loader("agentic_models", _loader)
if _spec is None:
    raise RuntimeError(f"Cannot build spec for agentic-models from {_BIN_PATH}")
_mod = importlib.util.module_from_spec(_spec)
_loader.exec_module(_mod)

_score = _mod._score
_rank = _mod._rank
_suggestions = _mod._suggestions
ROLES = _mod.ROLES


def test_score_substring_match():
    assert _score("cc/claude-opus-4-5-20251101", {"opus": 5}) == 5
    assert _score("OPUS-4", {"opus": 1}) == 1  # case-insensitive
    assert _score("llama-3.1-8b", {"opus": 5}) == 0


def test_score_negative_penalty():
    assert _score("claude-haiku-4-5", {"opus": 5, "haiku": -3}) == -3
    assert _score("claude-haiku-4-5", {"haiku": 1}) == 1


def test_score_preview_penalty():
    base = _score("claude-opus-4-5", {"opus": 5})
    previewed = _score("claude-opus-4-5-preview", {"opus": 5})
    assert previewed == base - 1


def test_rank_orders_by_score_then_alpha():
    models = ["a-model", "b-model", "c-model"]
    ranked = _rank(models, {"b-model": 1, "a-model": 1})
    # Same score, alpha tiebreak
    assert [m for m, _ in ranked] == ["a-model", "b-model", "c-model"]


def test_suggestions_shape():
    payload = _suggestions(["claude-opus-4-5", "claude-sonnet-4-5", "gpt-5.5"])
    assert "models" in payload
    assert "roles" in payload
    assert "reviewer_pool" in payload
    assert set(payload["roles"].keys()) == set(ROLES)
    for _role, info in payload["roles"].items():
        assert "alternates" in info
        assert len(info["alternates"]) <= 3


def test_suggestions_handles_empty_models():
    payload = _suggestions([])
    assert payload["models"] == []
    assert payload["roles"]["architect"]["primary"] is None
    assert payload["reviewer_pool"] == []


def test_suggestions_distinct_families():
    """Reviewer pool should not be all one family if alternatives exist."""
    models = [
        "cc/claude-opus-4-5",
        "cc/claude-sonnet-4-5",
        "cc/claude-haiku-4-5",
        "cx/gpt-5.5",
        "kimi/kimi-k2.7",
        "glm/glm-5.2",
    ]
    payload = _suggestions(models)
    pool = payload["reviewer_pool"]
    families = {m.split("/", 1)[0] for m in pool}
    # The pool must include at least 2 different families (e.g. cc + cx + kimi).
    assert len(families) >= 2, f"reviewer pool too narrow: {pool}"



def test_fable_ranks_first_for_skeptic():
    """DS-226: claude-fable-5-1 must outrank claude-opus-4-8 for skeptic - Fable
    is the tier above Opus, and skeptic is one of the Tier-3-mandated roles
    scored above opus in ROLE_HINTS. Reddening mutation: removing the "fable"
    key from ROLE_HINTS["skeptic"] (or scoring it <= opus) makes
    claude-opus-4-8 rank first instead."""
    models = ["claude-opus-4-8", "claude-fable-5-1", "claude-sonnet-4-5"]
    ranked = _rank(models, _mod.ROLE_HINTS["skeptic"])
    assert ranked[0][0] == "claude-fable-5-1", f"unexpected top skeptic pick: {ranked}"
    payload = _suggestions(models)
    assert payload["roles"]["skeptic"]["primary"] == "claude-fable-5-1"


def test_reviewer_pool_does_not_favor_fable_over_opus():
    """DS-226 round 2 (Skeptic Major 1): REVIEWER_POOL_HINTS must score
    "fable" <= "opus", not above it - that table's own comment says it
    biases toward "capable but cheaper models ... without spending the most
    expensive model on every review", so scoring fable above opus would
    make a Claude-only reviewer pool default to the most expensive model,
    contradicting the comment. This is distinct from ROLE_HINTS (test above),
    where fable legitimately outranks opus for the Tier-3-mandated roles.
    Reddening mutation: restoring REVIEWER_POOL_HINTS["fable"] to a value
    greater than REVIEWER_POOL_HINTS["opus"] (e.g. 5) makes claude-fable-5-1
    the pool leader over claude-opus-4-8."""
    assert _mod.REVIEWER_POOL_HINTS["fable"] <= _mod.REVIEWER_POOL_HINTS["opus"], (
        "REVIEWER_POOL_HINTS must not score fable above opus"
    )
    models = ["claude-opus-4-8", "claude-fable-5-1", "claude-sonnet-4-5"]
    payload = _suggestions(models)
    pool = payload["reviewer_pool"]
    assert pool, f"reviewer pool unexpectedly empty: {pool}"
    assert pool[0] != "claude-fable-5-1", (
        f"reviewer pool defaulted to the most expensive model (fable): {pool}"
    )


def test_cli_help_runs():
    """Issue #1 regression: `main()` must be defined; --help exits 0."""
    r = subprocess.run([sys.executable, str(_BIN_PATH), "--help"],
                       capture_output=True, text=True)
    assert r.returncode == 0
    assert "ds-models" in r.stdout


def test_cli_positional_args_json():
    """Models via positional args + --json -> ranking output with models[] key."""
    r = subprocess.run(
        [sys.executable, str(_BIN_PATH), "opus", "sonnet", "gpt-5", "--json"],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, f"expected exit 0, got {r.returncode}: {r.stderr}"
    import json
    payload = json.loads(r.stdout)
    assert payload["models"] == ["opus", "sonnet", "gpt-5"]
    assert "roles" in payload
    assert "reviewer_pool" in payload
    # conductor should pick the best match from the supplied list
    conductor_primary = payload["roles"]["conductor"]["primary"]
    assert conductor_primary in ["opus", "sonnet", "gpt-5"], (
        f"unexpected conductor primary: {conductor_primary!r}"
    )


def _cli(*args, env=None, cwd=None, timeout=None):
    return subprocess.run([sys.executable, str(_BIN_PATH), *args], capture_output=True,
                          text=True, env=env, cwd=cwd, stdin=subprocess.DEVNULL, timeout=timeout)


def _clean_env(tmp):
    """A fake HOME and empty config/managed dirs; PYTHONUSERBASE keeps the
    real user site-packages visible, since the fake HOME would hide them."""
    import site
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
                        "CLAUDE_CODE_SUBAGENT_MODEL", "AWS_REGION", "AWS_DEFAULT_REGION",
                        "ANTHROPIC_BEDROCK_REGION_PREFIX", "AWS_PROFILE", "AWS_CONFIG_FILE",
                        "AWS_SHARED_CREDENTIALS_FILE")
           and not k.startswith("CLAUDE_CODE_USE_")
           and not (k.startswith("ANTHROPIC_DEFAULT_") and k.endswith("_MODEL"))}
    env.update(HOME=str(tmp), CLAUDE_CONFIG_DIR=str(Path(tmp) / "cfg"),
               DS_MODELS_MANAGED_SETTINGS_DIR=str(Path(tmp) / "no-managed"),
               PYTHONUSERBASE=os.environ.get("PYTHONUSERBASE") or site.getuserbase())
    return env


def _yaml_in(env):
    return subprocess.run([sys.executable, "-c", "import yaml"], env=env,
                          capture_output=True).returncode == 0


def _skip_without_yaml(env):
    if not _yaml_in(env):
        import pytest
        if os.environ.get("CI"):
            pytest.fail("pyyaml not importable in CI - the python-bin-tests job must install it")
        pytest.skip("pyyaml is not importable by the CLI's interpreter")


def _write(path, data):
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))


def _allow(root, managed=None):
    return _mod.effective_allowlist(root / "proj", root / "cfg",
                                    managed_dir=managed or root / "no-managed")


def test_resolve_tier4_without_tier4_resolves_to_tier3():
    r = _mod.resolve_tier(4, {1: "cx-mini", 2: "cx-mid", 3: "cx-max"})
    assert (r["resolved_tier"], r["model"], r["below_floor"]) == (3, "cx-max", False), r
    assert r["reason"] == "provider has no Tier 4", r


def test_resolve_tier4_fable_excluded_by_available_models():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "proj" / ".claude" / "settings.json", {"availableModels": ["opus", "sonnet"]})
        allow, match, _ = _allow(root)
        r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, allow, floor=3)
        assert (r["resolved_tier"], r["model"], r["below_floor"]) == (3, "opus", False), r
    r = _cli("--resolve-tier", "4", "--harness", "claude", "--available-models", "opus,sonnet")
    assert r.returncode == 0 and r.stdout.strip() == "Tier: 4 (resolved: opus - fable not allowed)", r


def test_resolve_below_floor_reports_never_upward():
    r = _mod.resolve_tier(3, {1: "a", 2: "b", 4: "d"}, floor=3)
    assert (r["resolved_tier"], r["model"], r["below_floor"]) == (2, "b", True), r
    r = _cli("--resolve-tier", "3", "--floor", "3", "--harness", "claude",
             "--available-models", "sonnet,haiku,fable")
    assert r.returncode == 3 and "sonnet" in r.stdout and "below floor" in r.stderr, r


def test_non_managed_scopes_merge_and_settings_flag_joins():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "cfg" / "settings.json", {"availableModels": ["fable"]})
        _write(root / "proj" / ".claude" / "settings.json", {"availableModels": ["opus"]})
        allow, _, _ = _allow(root)
        assert sorted(allow) == ["fable", "opus"], allow
        assert _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, allow)["model"] == "fable"
        _write(root / "flag.json", {"availableModels": ["haiku"]})
        env = _clean_env(root)
        env.pop("CLAUDE_CONFIG_DIR")
        r = _cli("--resolve-tier", "3", "--harness", "claude", "--project-dir", str(root / "proj"),
                 "--settings", str(root / "flag.json"), env=env)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 3 (opus)", r
        r = _cli("--resolve-tier", "2", "--harness", "claude", "--project-dir", str(root / "proj"),
                 "--settings", str(root / "flag.json"), env=env)
        assert r.stdout.strip() == "Tier: 2 (resolved: haiku - sonnet not allowed)", r


def test_managed_file_and_drop_ins_apply_as_is():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "cfg" / "settings.json", {"availableModels": ["fable"]})
        _write(root / "m" / "managed-settings.json", {"availableModels": ["sonnet"]})
        _write(root / "m" / "managed-settings.d" / "10-a.json",
               {"availableModels": ["opus"], "availableModelsMatch": "exact"})
        _write(root / "m" / "managed-settings.d" / ".hidden.json", {"availableModels": ["fable"]})
        allow, match, denied = _allow(root, managed=root / "m")
        assert sorted(allow) == ["opus", "sonnet"] and match == "exact", (allow, match)
        assert _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, allow)["model"] == "opus"
        _write(root / "m" / "managed-settings.d" / "20-deny.json", {"deniedModels": ["opus"]})
        allow, match, denied = _allow(root, managed=root / "m")
        assert denied == ["opus"], denied
        assert _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, allow, denied=denied)["model"] == "sonnet"
        r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, ["claude-opus-4-6", "claude-opus-4-5"],
                              denied=["claude-opus-4-6"])
        assert r["substitution"] == ["claude-opus-4-5"], r
        env = _clean_env(root)
        env["DS_MODELS_MANAGED_SETTINGS_DIR"] = str(root / "m")
        r = _cli("--resolve-tier", "4", "--harness", "claude", "--project-dir", str(root / "proj"),
                 env=env)
        assert r.stdout.strip() == "Tier: 4 (resolved: sonnet - fable not allowed)", r


def test_alias_matching_family_version_and_opusplan():
    allow = ["claude-opus-4-6", "sonnet"]
    r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, allow)
    assert (r["model"], r["substitution"]) == ("opus", ["claude-opus-4-6"]), r
    assert _mod._tier_note(r) == ("Tier: 4 (resolved: opus - fable not allowed; Claude Code runs "
                                  "the newest permitted opus matching claude-opus-4-6)"), r
    r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, ["fable", "claude-fable-5-1"])
    assert (r["model"], r["substitution"]) == ("fable", ["claude-fable-5-1"]), r
    r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, ["opusplan", "claude-opusplan", "sonnet"])
    assert r["model"] == "sonnet", r
    r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, ["claude-3-opus-20240229"], match="exact")
    assert _mod._tier_note(r).endswith("newest permitted opus among claude-3-opus-20240229)"), r


def test_malformed_tier_map_is_no_map_with_warning():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = _clean_env(root)
        _skip_without_yaml(env)
        _write(root / "proj" / ".agentic" / "tier-map.yml", "codex: [unclosed\n  tiers: {")
        r = _cli("--resolve-tier", "4", "--harness", "codex", "--project-dir", str(root / "proj"),
                 env=env)
        assert r.returncode == 0 and "Traceback" not in r.stderr, r
        assert "treated as no tier map" in r.stderr and "no tier map" in r.stdout, r


def test_empty_or_absent_harness_section_falls_through_to_home_map():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = _clean_env(root)
        _skip_without_yaml(env)
        _write(root / ".agentic" / "tier-map.yml", "codex:\n  tiers:\n    3: cx-max\n")
        for project_map in ("codex:\n  tiers: {}\n", "gemini:\n  tiers:\n    3: g\n"):
            _write(root / "proj" / ".agentic" / "tier-map.yml", project_map)
            r = _cli("--resolve-tier", "4", "--harness", "codex", "--project-dir",
                     str(root / "proj"), env=env)
            assert r.stdout.strip() == "Tier: 4 (resolved: cx-max - provider has no Tier 4)", r


def test_denied_models_match_family_prefix_and_spellings():
    fable = _mod.CLAUDE_TIER_MODELS
    for denied in (["fable"], ["claude-fable-5"],
                   ["claude-fable-5-1", "claude-fable-5-2"]):
        r = _mod.resolve_tier(4, fable, None, denied=denied)
        assert r["model"] == "opus", (denied, r)
    r = _mod.resolve_tier(4, fable, ["claude-fable-5-1", "claude-fable-4-9", "opus"],
                          denied=["claude-fable-5"])
    assert (r["model"], r["substitution"]) == ("fable", ["claude-fable-4-9"]), r
    r = _mod.resolve_tier(4, fable, ["claude-fable-5-1", "opus"], denied=["claude-fable-5"])
    assert r["model"] == "opus", r
    assert _mod._covers("claude-opus-5-0", "claude-opus-5")
    assert not _mod._covers("claude-opus-5-0", "claude-opus-5-5")
    assert _mod._covers("claude-opus-5-5", "us.anthropic.claude-opus-5-5-20260101-v1:0")
    assert _mod.resolve_tier(4, fable, None, denied=["opusplan", "default"])["model"] == "fable"
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "m" / "managed-settings.json", {"deniedModels": ["claude-fable-5"]})
        env = _clean_env(root)
        env["DS_MODELS_MANAGED_SETTINGS_DIR"] = str(root / "m")
        r = _cli("--resolve-tier", "4", "--harness", "claude", "--project-dir", str(root / "proj"),
                 env=env)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 4 (resolved: opus - fable not allowed)", r


def test_managed_only_keys_ignored_in_other_scopes():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "cfg" / "settings.json", {"deniedModels": ["fable"]})
        _write(root / "proj" / ".claude" / "settings.local.json",
               {"availableModels": ["claude-opus-4-6"], "availableModelsMatch": "exact",
                "deniedModels": ["opus"]})
        allow, match, denied = _allow(root)
        assert (allow, match, denied) == (["claude-opus-4-6"], "prefix", []), (allow, match, denied)
        assert _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, allow, match=match,
                                 denied=denied)["model"] == "opus"


def test_settings_flag_takes_inline_json_and_warns_on_bad_values():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = _clean_env(root)
        base = ("--resolve-tier", "4", "--harness", "claude", "--project-dir", str(root / "proj"))
        r = _cli(*base, "--settings", '{"availableModels": ["sonnet"]}', env=env)
        assert r.stdout.strip() == "Tier: 4 (resolved: sonnet - fable not allowed)", r
        r = _cli(*base, "--settings", str(root / "missing.json"), "--settings", "{not json", env=env)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 4 (fable)", r
        assert r.stderr.count("warning: --settings") == 2, r
        _write(root / "deep.json", "[" * 200000)
        r = _cli(*base, "--settings", str(root / "deep.json"), "--settings", '{"a":' + "[" * 200000,
                 env=env)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 4 (fable)", r
        assert r.stderr.count("warning: --settings") == 2 and "Traceback" not in r.stderr, r


def test_nothing_allowed_with_floor_exits_3():
    r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, ["gpt-5"], floor=1)
    assert (r["resolved_tier"], r["below_floor"]) == (None, True), r
    r = _cli("--resolve-tier", "4", "--floor", "1", "--harness", "claude",
             "--available-models", "gpt-5")
    assert r.returncode == 3 and r.stdout.strip() == "Tier: 4 (resolved: none - fable not allowed)", r


def test_harness_detection_fails_safe_and_project_root_walks_up():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "proj" / ".git").mkdir(parents=True)
        (root / "proj" / "a" / "b").mkdir(parents=True)
        _write(root / "proj" / ".claude" / "settings.json", {"availableModels": ["opus"]})
        env = _clean_env(root)
        r = _cli("--resolve-tier", "4", env=env, cwd=root / "proj" / "a" / "b")
        assert r.returncode == 2 and "--harness" in r.stderr, r
        env["CLAUDECODE"] = "1"
        r = _cli("--resolve-tier", "4", env=env, cwd=root / "proj" / "a" / "b")
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 4 (resolved: opus - fable not allowed)", r
        env["CODEX_THREAD_ID"] = "t"
        assert _cli("--resolve-tier", "4", env=env).returncode == 2


def test_family_alias_substitution_only_where_claude_code_substitutes():
    tiers = _mod.CLAUDE_TIER_MODELS
    allow = ["claude-opus-4-6", "sonnet"]
    for provider in ("bedrock", "mantle", "vertex", "foundry", "anthropic-google-cloud"):
        r = _mod.resolve_tier(4, tiers, allow, provider=provider)
        assert (r["model"], r["substitution"]) == ("sonnet", []), (provider, r)
        assert _mod.resolve_tier(4, tiers, ["opus", "sonnet"], provider=provider)["model"] == "opus"
    for provider, allow, tier, want in (
            ("vertex", ["claude-opus-5-5", "sonnet"], 3, "opus"),
            ("foundry", ["claude-opus-5-5", "claude-sonnet-5-5"], 3, "opus"),
            ("anthropic-google-cloud", ["claude-opus-5", "claude-sonnet-5", "haiku"], 4, "opus"),
            ("bedrock", ["us.anthropic.claude-opus-5-5", "sonnet"], 3, "opus"),
            ("bedrock", ["claude-opus-5-5", "sonnet"], 3, "sonnet"),
            ("mantle", ["anthropic.claude-sonnet-5", "haiku"], 2, "sonnet"),
            ("vertex", ["claude-haiku-4-5"], 1, None),
            ("vertex", ["claude-haiku-4-5@20251001"], 1, "haiku"),
            ("vertex", ["claude-opus-4", "claude-opus-5-0", "sonnet"], 3, "sonnet"),
            ("foundry", ["claude-haiku-5", "claude-sonnet-4-5"], 2, None),
            ("anthropic-aws", ["claude-sonnet-4-6"], 2, "sonnet")):
        r = _mod.resolve_tier(tier, tiers, allow, floor=1, provider=provider)
        assert (r["model"], r["below_floor"]) == (want, want is None), (provider, allow, r)
        assert r["substitution"] == [], (provider, allow, r)
    r = _mod.resolve_tier(3, tiers, ["claude-opus-5", "sonnet"], provider="vertex", match="exact")
    assert r["model"] == "sonnet", r
    r = _mod.resolve_tier(3, tiers, ["claude-opus-5-5-20260101", "sonnet"], provider="vertex",
                          match="exact")
    assert r["model"] == "opus", r
    r = _mod.resolve_tier(3, tiers, ["claude-opus-5", "sonnet"], provider="vertex",
                          denied=["claude-opus-5-5"])
    assert r["model"] == "sonnet", r
    pins = {"opus": "claude-opus-4-8"}
    assert _mod.resolve_tier(3, tiers, ["claude-opus-4"], provider="foundry", pins=pins)["model"] == "opus"
    assert _mod.resolve_tier(3, tiers, ["claude-opus-5"], provider="foundry", pins=pins)["model"] is None
    base = ("--resolve-tier", "4", "--harness", "claude", "--available-models",
            "claude-opus-4-6,sonnet")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        env = _clean_env(Path(tmp))
        assert "newest permitted opus" in _cli(*base, env=env).stdout
        for var in ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                    "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_MANTLE",
                    "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD"):
            r = _cli(*base, env={**env, var: "1"})
            assert r.stdout.strip() == "Tier: 4 (resolved: sonnet - fable not allowed)", (var, r)
        r = _cli(*base, env={**env, "CLAUDE_CODE_USE_ANTHROPIC_AWS": "1"})
        assert "newest permitted opus" in r.stdout, r
        r = _cli(*base, env={**env, "CLAUDE_CODE_USE_ANTHROPIC_AWS": "1",
                             "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD": "1"})
        assert "newest permitted opus" in r.stdout, r
        r = _cli(*base, env={**env, "CLAUDE_CODE_USE_ANTHROPIC_AWS": "1",
                             "CLAUDE_CODE_USE_BEDROCK": "1"})
        assert "sonnet" in r.stdout and "opus" not in r.stdout, r
        for off in ("", "0", "false", "no", "off"):
            r = _cli(*base, env={**env, "CLAUDE_CODE_USE_VERTEX": off})
            assert "newest permitted opus" in r.stdout, (off, r)
        for on in ("TRUE", "yes", "On"):
            r = _cli(*base, env={**env, "CLAUDE_CODE_USE_BEDROCK": on})
            assert "resolved: sonnet" in r.stdout, (on, r)
        r = _cli("--resolve-tier", "3", "--floor", "3", "--harness", "claude", "--provider",
                 "vertex", "--available-models", "claude-opus-5-5,sonnet", env=env)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 3 (opus)", r
        r = _cli("--resolve-tier", "3", "--harness", "claude", "--provider", "foundry",
                 "--available-models", "claude-opus-4-8,sonnet",
                 env={**env, "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-4-8"})
        assert r.stdout.strip() == "Tier: 3 (opus)", r
        r = _cli(*base, "--provider", "bedrock", env=env)
        assert "resolved: sonnet" in r.stdout, r
        r = _cli(*base, "--provider", "anthropic", env={**env, "CLAUDE_CODE_USE_BEDROCK": "1"})
        assert "newest permitted opus" in r.stdout, r


def test_single_fable_version_deny_step_down():
    fable = _mod.CLAUDE_TIER_MODELS
    for denied in (["claude-fable-5-2"], ["anthropic.claude-fable-5-2-v1:0", "claude-fable-5-2"],
                   ["claude-fable-5-2", "claude-fable-5-2-20260101"]):
        r = _mod.resolve_tier(4, fable, None, denied=denied)
        assert (r["model"], r["substitution"]) == ("fable", []), (denied, r)
        assert _mod.resolve_tier(4, fable, ["fable", "opus"], denied=denied)["model"] == "fable"
        r = _mod.resolve_tier(4, fable, None, denied=denied, provider="bedrock")
        assert r["model"] == "opus", (denied, r)
    for denied in (["claude-fable-5-1"], ["claude-fable-5-0"],
                   ["claude-fable-5-20260101", "claude-fable-5-0"]):
        for provider in ("anthropic", "bedrock"):
            r = _mod.resolve_tier(4, fable, None, denied=denied, provider=provider)
            assert r["model"] == "fable", (denied, provider, r)
    for denied in (["claude-fable"], ["claude-fable-5"],
                   ["claude-fable-5-1", "claude-fable-5-2"]):
        assert _mod.resolve_tier(4, fable, None, denied=denied)["model"] == "opus", denied
    assert _mod.resolve_tier(4, fable, ["opus"], denied=["claude-fable-5-1"])["model"] == "opus"
    r = _mod.resolve_tier(4, fable, None, denied=["claude-fable-5-0", "claude-fable-5-20260101"],
                          pins={"fable": "claude-fable-5"})
    assert r["model"] == "fable", r
    old = {"opus": "claude-3-opus-20240229"}
    r = _mod.resolve_tier(3, fable, None, denied=["claude-3-opus-20240229"], pins=old)
    assert r["model"] == "opus", r
    r = _mod.resolve_tier(3, fable, None, denied=["claude-3-opus"], pins=old, provider="vertex")
    assert r["model"] == "sonnet", r
    r = _cli("--help")
    tier_help = " ".join(r.stdout.split("--resolve-tier N", 2)[2].split("--floor N")[0].split())
    assert "claude-fable-5-2" in tier_help and "steps fable down to opus" in tier_help, r
    assert "ANTHROPIC_DEFAULT_<FAMILY>_MODEL" in tier_help and "tracks the Claude Code docs" in tier_help, r


def test_invalid_managed_values_follow_claude_code():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "cfg" / "settings.json", {"availableModels": ["fable"]})
        _write(root / "m" / "managed-settings.json",
               {"availableModels": "opus", "availableModelsMatch": "fuzzy",
                "deniedModels": "opus"})
        allow, match, denied = _allow(root, managed=root / "m")
        assert (allow, match, denied) == ([], "exact", []), (allow, match, denied)
        r = _mod.resolve_tier(4, _mod.CLAUDE_TIER_MODELS, allow, floor=1, match=match, denied=denied)
        assert (r["resolved_tier"], r["below_floor"]) == (None, True), r
        _write(root / "m" / "managed-settings.json",
               {"availableModels": ["sonnet", 7], "availableModelsMatch": None,
                "deniedModels": [3, "haiku"]})
        _write(root / "m" / "managed-settings.d" / "10-a.json", {"availableModels": None})
        assert _allow(root, managed=root / "m") == (["sonnet"], "prefix", ["haiku"])
        _write(root / "m" / "managed-settings.d" / "20-b.json", {"availableModelsMatch": 5})
        assert _allow(root, managed=root / "m")[1] == "exact"
        (root / "m" / "managed-settings.d" / "20-b.json").unlink()
        _write(root / "m" / "managed-settings.d" / "10-a.json", {"availableModels": {"x": 1}})
        assert _allow(root, managed=root / "m")[0] == []


def test_claude_config_dir_is_the_user_settings_dir():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "cfg" / "settings.json", {"availableModels": ["sonnet"]})
        _write(root / ".claude" / "settings.json", {"availableModels": ["opus"]})
        r = _cli("--resolve-tier", "4", "--harness", "claude", "--project-dir", str(root / "proj"),
                 env=_clean_env(root))
        assert r.stdout.strip() == "Tier: 4 (resolved: sonnet - fable not allowed)", r


def test_canon_id_strips_provider_prefix_and_suffixes():
    for spelling in ("us.anthropic.claude-opus-5-5-v1:0", "claude-opus-5-5@20260101",
                     "anthropic.claude-opus-5-5-v2", "claude-opus-5-5[1m]", "Claude-Opus-5-5"):
        assert _mod._canon_id(spelling) == "claude-opus-5-5", spelling
    assert _mod._covers("claude-opus-5-0", "anthropic.claude-opus-5-v1:0")
    assert _mod._covers("claude-opus-5-0", "claude-opus-5@20260101")


def test_tier_map_project_wins_and_malformed_project_falls_through():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = _clean_env(root)
        _skip_without_yaml(env)
        _write(root / ".agentic" / "tier-map.yml", "codex:\n  tiers:\n    3: home-max\n")
        _write(root / "proj" / ".agentic" / "tier-map.yml", "codex:\n  tiers:\n    3: proj-max\n")
        args = ("--resolve-tier", "3", "--harness", "codex", "--project-dir", str(root / "proj"))
        assert _cli(*args, env=env).stdout.strip() == "Tier: 3 (proj-max)"
        _write(root / "proj" / ".agentic" / "tier-map.yml", "codex: [unclosed\n  tiers: {")
        r = _cli(*args, env=env)
        assert r.stdout.strip() == "Tier: 3 (home-max)" and "treated as no tier map" in r.stderr, r


def test_never_resolves_upward_once_lower_tiers_are_exhausted():
    r = _mod.resolve_tier(3, {4: "d"}, floor=1)
    assert (r["resolved_tier"], r["model"], r["below_floor"]) == (None, None, True), r
    r = _cli("--resolve-tier", "3", "--harness", "claude", "--available-models", "fable")
    assert r.returncode == 0 and r.stdout.strip() == "Tier: 3 (resolved: none - opus not allowed)", r


_DOC_ALIAS_MODELS = {
    # code.claude.com/docs/en/model-config.md "Model aliases", read 2026-11-30.
    "anthropic": ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"),
    "anthropic-aws": ("claude-opus-5-5", "claude-sonnet-4-6", "claude-haiku-4-5", "claude-fable-5-2"),
    "anthropic-google-cloud": ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5",
                               "claude-fable-5-2"),
    "bedrock": ("global.anthropic.claude-opus-5-5", "global.anthropic.claude-sonnet-4-5",
                "global.anthropic.claude-haiku-4-5", "global.anthropic.claude-fable-5-2"),
    "mantle": ("anthropic.claude-opus-5-5", "anthropic.claude-sonnet-5",
               "anthropic.claude-haiku-4-5", "anthropic.claude-fable-5-2"),
    "vertex": ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5@20251001",
               "claude-fable-5-2"),
    "foundry": ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5", "claude-fable-5-2"),
}


def test_each_alias_resolves_to_its_documented_model():
    assert set(_DOC_ALIAS_MODELS) == set(_mod.PROVIDERS)
    for provider, ids in _DOC_ALIAS_MODELS.items():
        for tier, family, model_id in zip((3, 2, 1, 4), ("opus", "sonnet", "haiku", "fable"), ids):
            r = _mod.resolve_tier(tier, _mod.CLAUDE_TIER_MODELS, [model_id], match="exact",
                                  provider=provider, bedrock_prefix="global")
            assert (r["model"], r["substitution"]) == (family, []), (provider, model_id, r)


def test_provider_precedence_pairs():
    from unittest import mock
    for env, want in (({"CLAUDE_CODE_USE_FOUNDRY": "1", "CLAUDE_CODE_USE_ANTHROPIC_AWS": "1"}, "foundry"),
                      ({"CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD": "1", "CLAUDE_CODE_USE_VERTEX": "1"},
                       "anthropic-google-cloud"),
                      ({"CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_MANTLE": "1"}, "bedrock"),
                      ({"CLAUDE_CODE_USE_ANTHROPIC_AWS": "1",
                        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD": "1"}, "anthropic-aws"),
                      ({}, "anthropic")):
        with mock.patch.dict(os.environ, env, clear=True):
            assert _mod._detect_provider() == want, env


def test_pinned_value_listed_permits_its_alias():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pin = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
        _write(root / "m" / "managed-settings.json",
               {"availableModels": [pin], "availableModelsMatch": "exact"})
        env = {**_clean_env(root), "DS_MODELS_MANAGED_SETTINGS_DIR": str(root / "m"),
               "ANTHROPIC_DEFAULT_SONNET_MODEL": pin}
        args = ("--resolve-tier", "2", "--floor", "2", "--harness", "claude", "--provider", "bedrock",
                "--project-dir", str(root / "proj"))
        r = _cli(*args, env=env)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 2 (sonnet)", r
        env["ANTHROPIC_DEFAULT_SONNET_MODEL"] = "us.anthropic.claude-sonnet-4-6"
        assert _cli(*args, env=env).returncode == 3
        r = _cli("--resolve-tier", "3", "--floor", "3", "--harness", "claude", "--provider",
                 "foundry", "--available-models", "my-opus-deploy,sonnet",
                 env={**_clean_env(root), "ANTHROPIC_DEFAULT_OPUS_MODEL": "my-opus-deploy"})
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 3 (opus)", r
    pins = {"opus": "claude-opus-4-5"}
    r = _mod.resolve_tier(3, _mod.CLAUDE_TIER_MODELS, ["claude-opus-4-5-20251101"], match="exact",
                          provider="vertex", pins=pins)
    assert r["model"] == "opus", r
    r = _mod.resolve_tier(3, _mod.CLAUDE_TIER_MODELS, ["claude-opus-4-5"], match="exact",
                          provider="vertex", pins={"opus": "claude-opus-4-5-20251101"})
    assert r["model"] == "opus", r
    for allow, pin, match in ((["claude-opus-4-5-20251101"], "claude-opus-4-5-20250101", "exact"),
                              (["claude"], "claude-opus-4-8", "prefix")):
        r = _mod.resolve_tier(3, _mod.CLAUDE_TIER_MODELS, allow + ["sonnet"], match=match,
                              provider="vertex", pins={"opus": pin})
        assert r["model"] == "sonnet", (allow, pin, r)
    r = _mod.resolve_tier(3, _mod.CLAUDE_TIER_MODELS, ["my-opus-deploy"], provider="foundry",
                          pins={"opus": "my-opus-deploy[1m]"})
    assert r["model"] == "opus", r


def test_provider_form_entries_need_the_resolved_prefix():
    tiers = _mod.CLAUDE_TIER_MODELS
    for allow, prefix, want in ((["anthropic.claude-opus-5-5"], "us", "sonnet"),
                                (["xx.anthropic.claude-opus-5-5"], "us", "sonnet"),
                                (["eu.anthropic.claude-opus-5-5"], "us", "sonnet"),
                                (["eu.anthropic.claude-opus-5-5"], "eu", "opus"),
                                (["US.Anthropic.Claude-Opus-5-5"], "us", "opus")):
        r = _mod.resolve_tier(3, tiers, allow + ["sonnet"], provider="bedrock", bedrock_prefix=prefix)
        assert r["model"] == want, (allow, prefix, r)
    assert _mod.resolve_tier(3, tiers, ["us.anthropic.claude-opus-5-5"],
                             provider="bedrock")["model"] == "opus"
    r = _mod.resolve_tier(3, tiers, ["my-opus-deploy"], provider="foundry",
                          pins={"opus": "My-Opus-Deploy"})
    assert r["model"] == "opus", r
    for allow, want in ((["us.anthropic.claude-opus-5-5"], "sonnet"),
                        (["anthropic.claude-opus-5-5"], "opus")):
        assert _mod.resolve_tier(3, tiers, allow + ["sonnet"], provider="mantle")["model"] == want
    import tempfile
    from unittest import mock
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write(root / "credentials", "[default]\nregion = eu.west\n[work]\nregion=ap-south-1\n")
        _write(root / "config", "[default]\nregion = eu-north-1\n[profile work]\nregion = ca-west-1\n"
                                "[profile gov]\nregion = us-gov-east-1\n")
        files = {"HOME": str(root / "nohome"), "AWS_SHARED_CREDENTIALS_FILE": str(root / "credentials"),
                 "AWS_CONFIG_FILE": str(root / "config")}
        none = {"HOME": str(root / "nohome")}
        for env, want in (({"AWS_REGION": "eu-west-1"}, "eu"),
                          ({"AWS_DEFAULT_REGION": "ap-south-1"}, "apac"),
                          ({"AWS_REGION": "ca-central-1"}, "global"),
                          ({"AWS_REGION": "us-east-1", "ANTHROPIC_BEDROCK_REGION_PREFIX": "global"},
                           "global"),
                          ({"AWS_REGION": "us-east-1", "ANTHROPIC_BEDROCK_REGION_PREFIX": "mars"}, "us"),
                          ({"AWS_REGION": "us-gov-west-1", "ANTHROPIC_BEDROCK_REGION_PREFIX": "global"},
                           "us-gov"),
                          ({"AWS_REGION": "not/a region", "AWS_DEFAULT_REGION": "eu-north-1"}, "eu"),
                          ({**files}, "eu"),
                          ({**files, "AWS_PROFILE": "work"}, "apac"),
                          ({**files, "AWS_PROFILE": "gov", "ANTHROPIC_BEDROCK_REGION_PREFIX": "global"},
                           "us-gov"),
                          ({**files, "AWS_REGION": "ca-central-1"}, "global"),
                          ({**none}, "us"),
                          ({**none, "ANTHROPIC_BEDROCK_REGION_PREFIX": "jp"}, "jp")):
            with mock.patch.dict(os.environ, {"HOME": str(root / "nohome"), **env}, clear=True):
                assert _mod._bedrock_prefix() == want, env
        (root / "nohome" / ".aws").mkdir(parents=True)
        _write(root / "nohome" / ".aws" / "config", "[default]\nregion = eu-west-3\n")
        with mock.patch.dict(os.environ, {"HOME": str(root / "nohome")}, clear=True):
            assert _mod._bedrock_prefix() == "eu"
        base = ("--resolve-tier", "3", "--harness", "claude", "--provider", "bedrock",
                "--available-models", "eu.anthropic.claude-opus-5-5,sonnet")
        env = _clean_env(root)
        assert _cli(*base, env={**env, "AWS_REGION": "us-east-1"}).stdout.strip() == \
            "Tier: 3 (resolved: sonnet - opus not allowed)"
        assert _cli(*base, env={**env, "AWS_REGION": "eu-west-1"}).stdout.strip() == "Tier: 3 (opus)"
        assert _cli(*base, env=env).stdout.strip() == "Tier: 3 (resolved: sonnet - opus not allowed)"
        r = _cli(*base[:-1], "us.anthropic.claude-opus-5-5,sonnet", env=env)
        assert r.stdout.strip() == "Tier: 3 (opus)", r


def test_model_overrides_check_the_anthropic_id():
    tiers = _mod.CLAUDE_TIER_MODELS
    over = {"claude-opus-5-5"}
    for provider in ("bedrock", "mantle"):
        assert _mod.resolve_tier(3, tiers, ["claude-opus-5-5", "sonnet"], provider=provider,
                                 overrides=over)["model"] == "opus", provider
        assert _mod.resolve_tier(3, tiers, ["claude-opus-5-5", "sonnet"],
                                 provider=provider)["model"] == "sonnet", provider
    assert _mod.resolve_tier(1, tiers, ["claude-haiku-4-5"], provider="vertex",
                             overrides={"claude-haiku-4-5-20251001"})["model"] == "haiku"
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        arn = "arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/opus"
        project = root / "proj" / ".claude" / "settings.json"
        _write(root / "cfg" / "settings.json", {"modelOverrides": ["claude-opus-5-5"]})
        env = {**_clean_env(root), "DS_MODELS_MANAGED_SETTINGS_DIR": str(root / "m")}
        flag = ("--resolve-tier", "3", "--harness", "claude", "--provider", "bedrock",
                "--project-dir", str(root / "proj"))
        listed = flag + ("--available-models", "claude-opus-5-5,sonnet")
        settings_list = '{"availableModels": ["claude-opus-5-5", "sonnet"]}'
        opus, sonnet = "Tier: 3 (opus)", "Tier: 3 (resolved: sonnet - opus not allowed)"
        _write(project, {"modelOverrides": {"claude-opus-5-5": arn}})
        assert _cli(*flag, "--settings", settings_list, env=env).stdout.strip() == opus
        assert _cli(*listed, env=env).stdout.strip() == sonnet
        _write(project, {"modelOverrides": {"us.anthropic.claude-opus-5-5": arn}})
        assert _cli(*flag, "--settings", settings_list, env=env).stdout.strip() == sonnet
        _write(project, {"modelOverrides": {"claude-opus-5-5": arn}})
        _write(root / "m" / "managed-settings.json", {"availableModels": None})
        assert _cli(*flag, "--settings", settings_list, env=env).stdout.strip() == opus
        _write(root / "m" / "managed-settings.json", {"availableModels": ["claude-opus-5-5", "sonnet"]})
        assert _cli(*flag, env=env).stdout.strip() == sonnet
        _write(root / "m" / "managed-settings.d" / "10-o.json",
               {"modelOverrides": {"claude-opus-5-5": arn}})
        assert _cli(*flag, env=env).stdout.strip() == opus
        assert _cli(*listed, env=env).stdout.strip() == opus


def test_aws_profile_files_parse_like_the_sdk_and_never_block():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = _clean_env(root)
        config = root / "aws-config"
        args = ("--resolve-tier", "3", "--harness", "claude", "--provider", "bedrock",
                "--available-models")

        def prefix_for(text, profile=None):
            config.write_bytes(text.encode())
            e = {**env, "AWS_CONFIG_FILE": str(config), **({"AWS_PROFILE": profile} if profile else {})}
            for pre in ("us", "eu", "global"):
                r = _cli(*args, f"{pre}.anthropic.claude-opus-5-5,sonnet", env=e)
                assert r.returncode == 0 and "Traceback" not in r.stderr, r
                if r.stdout.strip() == "Tier: 3 (opus)":
                    return pre
            return None

        assert prefix_for("[default]\nregion = eu-west-1 # work\n") == "eu"
        assert prefix_for("[default]\nregion = eu-west-1 ; work\n") == "eu"
        assert prefix_for("[default]\nregion = us-east-1\nregion = eu-west-1\n") == "eu"
        assert prefix_for("[profile default]\nregion = eu-west-1\n") == "eu"
        assert prefix_for("[profile default]\nregion = us-west-2\n[default]\nregion = eu-west-1\n") == "us"
        assert prefix_for("[default]\nregion = us-west-2\n[profile default]\nregion = eu-west-1\n") == "eu"
        assert prefix_for("[default]\nREGION = eu-west-1\n") == "us"
        assert prefix_for("[default]\noutput = json\n  region = eu-west-1\n") == "eu"
        assert prefix_for("\ufeff[default]\nregion = eu-west-1\n") == "eu"
        assert prefix_for('[profile "w"]\nregion = eu-west-1\n', profile="w") == "eu"
        assert prefix_for("[default]\ns3 =\n  region = eu-west-1\n") == "us"
        assert prefix_for("[Default]\nregion = eu-west-1\n") == "us"
        assert prefix_for("[work]\nregion = eu-west-1\n", profile="work") == "us"
        assert prefix_for("[default]\nregion = eusc-de-east-1\n") == "global"
        assert prefix_for("[default]\nregion = eu.west\n") == "us"
        assert prefix_for("[default]\nregion = eu-west-1\n#" + "x" * (1 << 20) + "\n") == "us"
        config.write_bytes(b"[default]\nregion = eu-west-1\n\xff\xfe\n")
        for provider in ("anthropic", "bedrock"):
            r = _cli("--resolve-tier", "3", "--harness", "claude", "--provider", provider,
                     env={**env, "AWS_CONFIG_FILE": str(config)})
            assert r.returncode == 0 and "Traceback" not in r.stderr, (provider, r)
        config.unlink()
        os.mkfifo(config)
        r = _cli(*args, "us.anthropic.claude-opus-5-5,sonnet",
                 env={**env, "AWS_CONFIG_FILE": str(config)}, timeout=20)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 3 (opus)", r


def test_aws_files_are_read_only_on_bedrock():
    import contextlib
    import io
    import tempfile
    from unittest import mock
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = {**_clean_env(root), "AWS_CONFIG_FILE": str(root / "aws-config")}
        for provider in _mod.PROVIDERS:
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(_mod, "_read_ini", return_value=None) as read, \
                    contextlib.redirect_stdout(io.StringIO()):
                _mod.main(["--resolve-tier", "3", "--harness", "claude", "--provider", provider,
                           "--project-dir", str(root / "proj"), "--available-models", "opus"])
            assert read.called == (provider == "bedrock"), (provider, read.call_args_list)


def test_settings_files_never_block():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = _clean_env(root)
        for fifo in (root / "cfg" / "settings.json", root / "proj" / ".claude" / "settings.json",
                     root / "flag.json"):
            fifo.parent.mkdir(parents=True, exist_ok=True)
            os.mkfifo(fifo)
        r = _cli("--resolve-tier", "4", "--harness", "claude", "--project-dir", str(root / "proj"),
                 "--settings", str(root / "flag.json"), env=env, timeout=20)
        assert r.returncode == 0 and r.stdout.strip() == "Tier: 4 (fable)", r
        assert r.stderr.count("warning: --settings") == 1, r


def test_unplaceable_deny_is_ignored():
    fable = _mod.CLAUDE_TIER_MODELS
    for denied in (["claude-fable-latest"], ["claude-fable-5-2"],
                   ["claude-fable-latest", "claude-fable-5-2"]):
        assert _mod.resolve_tier(4, fable, None, denied=denied)["model"] == "fable", denied
    assert _mod.resolve_tier(4, fable, None, denied=["claude-fable-latest"],
                             provider="bedrock")["model"] == "fable"
    assert not _mod._covers("claude-fable-latest", "claude-fable-latest-5")
    assert _mod._covers("my-opus-deploy", "my-opus-deploy")
    r = _cli("--help")
    assert "claude-fable-latest" in " ".join(r.stdout.split()).replace("- ", "-"), r


def main() -> int:
    failures = 0
    tests = [
        test_score_substring_match,
        test_score_negative_penalty,
        test_score_preview_penalty,
        test_rank_orders_by_score_then_alpha,
        test_suggestions_shape,
        test_suggestions_handles_empty_models,
        test_suggestions_distinct_families,
        test_fable_ranks_first_for_skeptic,
        test_reviewer_pool_does_not_favor_fable_over_opus,
        test_cli_help_runs,
        test_cli_positional_args_json,
        test_resolve_tier4_without_tier4_resolves_to_tier3,
        test_resolve_tier4_fable_excluded_by_available_models,
        test_resolve_below_floor_reports_never_upward,
        test_non_managed_scopes_merge_and_settings_flag_joins,
        test_managed_file_and_drop_ins_apply_as_is,
        test_alias_matching_family_version_and_opusplan,
        test_malformed_tier_map_is_no_map_with_warning,
        test_harness_detection_fails_safe_and_project_root_walks_up,
        test_empty_or_absent_harness_section_falls_through_to_home_map,
        test_denied_models_match_family_prefix_and_spellings,
        test_managed_only_keys_ignored_in_other_scopes,
        test_settings_flag_takes_inline_json_and_warns_on_bad_values,
        test_nothing_allowed_with_floor_exits_3,
        test_family_alias_substitution_only_where_claude_code_substitutes,
        test_single_fable_version_deny_step_down,
        test_invalid_managed_values_follow_claude_code,
        test_claude_config_dir_is_the_user_settings_dir,
        test_canon_id_strips_provider_prefix_and_suffixes,
        test_tier_map_project_wins_and_malformed_project_falls_through,
        test_never_resolves_upward_once_lower_tiers_are_exhausted,
        test_each_alias_resolves_to_its_documented_model,
        test_provider_precedence_pairs,
        test_pinned_value_listed_permits_its_alias,
        test_provider_form_entries_need_the_resolved_prefix,
        test_unplaceable_deny_is_ignored,
        test_model_overrides_check_the_anthropic_id,
        test_aws_profile_files_parse_like_the_sdk_and_never_block,
        test_aws_files_are_read_only_on_bedrock,
        test_settings_files_never_block,
    ]
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as exc:
            print(f"FAIL  {t.__name__}: {exc}")
            failures += 1
    if failures:
        print(f"{failures} test(s) failed")
        return 1
    print(f"All {len(tests)} tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
