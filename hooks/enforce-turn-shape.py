#!/usr/bin/env python3
"""
Purpose: Claude Code Stop hook (DS-122; DS-156; DS-158; DS-159; DS-171;
         DS-ANSWERFIRST) that checks the SHAPE of the conductor's final
         assistant message against the turn-shape contract in
         content/references/conductor-turn-format.md §9 (the hook
         contract) / content/sections/02-delegation.md ("Guard operator
         attention: warranted turns only", "Operator decisions go last in
         the turn"). It runs exactly FOUR checks (three shape checks,
         plus the stopped-lane wait check), with DIFFERENT enforcement
         postures.

           - `_status_only_flag` (zero-warrant turns) is BLOCKING
             (DS-ANSWERFIRST). It was ADVISORY-only before DS-171 and
             deleted outright by DS-171; it is restored here with the
             posture corrected, plus a three-condition gate. See its own
             docstring for the gate, and the DS-171/DS-ANSWERFIRST
             paragraph below for why the retirement's premises failed.
           - `_execution_prose_flag` (execution-turn structural shape,
             REPLACES the deleted `_forced_yield_flag`) is BLOCKING BY
             DEFAULT: on a finding it exits via {"decision": "block",
             "reason": ...}, the same shape its sibling
             enforce-no-abdication.py uses. DS-158 narrows this: the
             general branch's unrecognized-status-region-line finding
             downgrades to ADVISORY when the offending content is itself
             answer-shaped prose (see `_is_answer_shaped_prose`) rather
             than narrative-creep noise - see that function's own
             docstring for the two false-positive reports that motivated
             the split and why blocking is still the default.
           - `_decision_item_sprawl_flag` (operator-decisions per-item
             shape) remains ADVISORY-ONLY, unchanged in posture.
           - `_stopped_lane_wait_flag` is BLOCKING: a `Waiting:` line
             naming a ds-lane lane whose recorded status is `blocked` or
             `done`. Fail-open; see its own docstring.

         DS-171 (left-shift): the three checks that were previously
         ADVISORY-ONLY here - `_status_only_flag` (zero-warrant turns),
         the turn-charge volume check, and `_answer_relevance_flag`
         (Answer-turn opening-preamble/closing-recap phrasing) - are
         RETIRED from this hook, not merely disabled. Measured
         2026-08-03..08-14 (.agentic/.enforcement-fires.jsonl, 1017
         fires): 985 advisory / 32 deny, and the advisory volume never
         changed conductor behavior in a way a REACTIVE post-hoc nudge
         could - the rule needed to be seen BEFORE the turn was written,
         not after. The rule itself is not gone: it moved to the
         always-injected `dinostack` Claude Code output style
         (content/output-styles/dinostack.md, built by .claude/build.sh,
         installed but not auto-selected by .claude/install.sh), plus a
         new self-narrating-candor ban the operator added at the same
         time and, later, an editorial addenda ban carrying
         conductor-turn-format.md's editorial-addenda rule - any
         conductor-selected item carrying none of the four turn
         warrants, in any position in the turn and whether or not it is
         bundled, of which a labelled package of such observations is
         the canonical form; never hook-mechanized, before or after.
         Both are now stated as named instances under that file's one
         governing warrant rule rather than as separately numbered
         bans, and the output style states them the same way.
         content/references/conductor-turn-format.md remains the
         normative statement of the rule for every non-Claude-Code
         harness (Codex, Gemini, Cursor, Kimi, OpenCode), which have no
         output-style mechanism and therefore see no proactive nudge at
         all - unchanged from the status quo, since the retired hook
         checks only ever ran under Claude Code.

         DS-ANSWERFIRST (partial reversal of the paragraph above, with the
         reason it was wrong): DS-171's measured objection was to the
         ADVISORY POSTURE, and its remedy assumed a live always-injected
         substitute. Both premises failed. The objection was correct and
         is honoured - `_status_only_flag` is restored BLOCKING, never
         advisory. The remedy was not: `.claude/install.sh` installs the
         `dinostack` output style but never writes `outputStyle` to
         `~/.claude/settings.json`, and an unselected output style is
         injected nowhere, so between DS-171 and this restoration the
         status-only rule ran on NO harness at all - not reactively here,
         and not proactively there. The always-loaded carrier is now the
         kernel paragraph in content/sections/02-delegation.md, which
         reaches all six harnesses (Claude Code, Codex, Gemini, Cursor,
         Kimi, OpenCode) rather than one, so non-Claude-Code harnesses
         DO now see the proactive statement. The output style is kept and
         updated in step, not deleted: Pillar 8's deletion clause
         requires a MEASURED zero yield, and "never selected on one
         machine" is not that measurement.

         Also DS-ANSWERFIRST: SLOT_LINE_MAX_COUNT, a count/duplicate-label
         bound on the general branch's recognized status slot lines. This
         is NOT a revival of `_turn_charge`/`_volume_flag` - see that
         constant's own comment. Answer relevance, self-narrating candor,
         editorial addenda, and announced follow-on work stay
         DELIBERATELY UNMECHANIZED: every candidate mechanization reduces
         to a curated preamble/label phrase blocklist, which
         docs/overview/vision.md Pillar 8 names as a smell ("an
         enumeration of banned shapes that grows by one entry per
         incident"), or to a semantic judgment about what a sentence is
         DOING, which Pillar 7 forbids left-shifting. They remain prose
         in content/references/conductor-turn-format.md §5, enforced by
         review.

         Why `_execution_prose_flag` blocks (DS-ANSWERFIRST: "alone" no
         longer holds - `_status_only_flag` blocks too, on the same
         reasoning applied to its own structural predicate):
         it is a structural predicate with no phrase matching or
         inference involved - a false positive requires the conductor to
         have actually violated the shape, and advisory enforcement of
         exactly this structural problem shipped three times (DS-122,
         DS-151, DS-155) without the prose ever going away. See
         content/references/conductor-turn-format.md's Hook contract
         section for the full rationale and the operator decision that
         overrode the architect's blanket-advisory recommendation.

         DS-155 round 3 history note (identity-line check REMOVED, not
         disabled): this hook previously ran a fifth check flagging a
         missing/malformed "<ticket> · <branch> · [phase: ...]" first
         line. Two successive rounds each replaced the "does this turn owe
         a breadcrumb" predicate with a more careful version, and each was
         falsified in turn: round 1 inferred it from transcript content
         (a prior well-formed identity line anywhere in the session) and
         was both poisonable (a single fabricated identity line
         "established" context forever) and non-bootstrapping (a session
         whose early turns were all malformed never got flagged); round
         2's replacement read REAL state instead (git branch naming
         convention, `.agentic/` ticket-loop state) and was falsified
         empirically against the very session that authored it - a
         Stop-event hook only ever observes the CONDUCTOR's own checkout,
         which structurally never leaves the base branch, so the
         branch-name signal is keyed on a state the consuming session can
         never present. The operator's decision: delete the check rather
         than author a third predicate. The identity/phase breadcrumb
         REMAINS a documented convention
         (content/references/conductor-turn-format.md) - it is simply no
         longer machine-enforced by this hook. DS-155 round 4 update: the
         former identity-line regex is now fully DELETED too, not merely
         unused - round 3 kept it on the theory that the forced-yield
         check depended on it; that theory was wrong (verified by
         execution: _forced_yield_flag reasons positionally via
         _body_after_identity_line, never via a regex match), so the
         regex genuinely had no consumer anywhere in this repo and its
         catastrophic-backtracking guard was protecting nothing. The
         canonical shape stays documented in
         content/references/conductor-turn-format.md alone.

         Checks, run in this fixed order (the warrant classification, the
         DS-156 three-way routing, and the four checks below - see the
         Purpose section above for what retired and what DS-ANSWERFIRST
         restored):

         1. Warrant classification (RUNS FIRST, and is AUTHORITATIVE over
            checks 2a/2b/2c/3 below): classifies which of
            four warrants justify the turn's content -
              - decision:   an "## Operator decisions" heading is present.
                             (DS-156 checked this for the same narrow-
                             literal weakness as completion/answer and
                             found it does NOT share it: 3.4% of the
                             status-only-flagged corpus sample contains
                             decision-adjacent prose ("I recommend...")
                             without the heading, but that prose is
                             exactly the free-form recommendation style the
                             heading requirement exists to discourage, not
                             a false positive of the guard - unlike
                             completion/answer, this warrant gates on a
                             MANDATED STRUCTURAL FORMAT the methodology
                             itself requires authors to use, not on
                             recognising free-form intent, so a hand
                             sample found no case where the guard was
                             wrong to withhold the warrant. Not widened.)
              - stoppage:   at least one "Waiting:" line is present.
                             (DS-156: same check. 7.4% of the same corpus
                             sample contains "waiting on/for" PROSE without
                             a "Waiting:" line, but every hand-checked
                             instance was itself part of a genuinely
                             multi-paragraph, still-in-progress status
                             turn that the guard is correctly nudging
                             toward the terse "Waiting:" format - not a
                             turn the guard wrongly penalised. Not
                             widened.)
              - completion: "[phase: complete]", an unambiguous terminal-
                             completion phrase (anywhere in the domain - see
                             _COMPLETION_RE), OR (DS-156) a LEADING
                             completion declaration - the identity line
                             itself opens with a short terminal claim such
                             as "Done.", "Verification complete.", "Both
                             PRs are done and verified.", or "Merged and
                             fully cleaned up." (see _LEADING_COMPLETION_RE).
                             A bare past-participle "done"/"shipped"/
                             "merged" occurring MID-MESSAGE still does NOT
                             count - this repo's canonical non-warranted
                             status-ping vocabulary ("unit 2 merged", "PR
                             merged, pulling main") must not accidentally
                             launder into a completion warrant. The leading-
                             declaration widening is deliberately scoped to
                             the identity line ONLY (matched via a
                             string-start anchor, not MULTILINE) precisely
                             so it cannot match that
                             same vocabulary buried in ongoing-work prose -
                             see _LEADING_COMPLETION_RE's docstring for the
                             corpus measurement (DS-156) that found the
                             identity-line restriction is what separates a
                             genuine completion report from a completed
                             sub-item inside a still-in-progress turn.
                             (DS-156 round 3) A completion claim - from
                             EITHER _COMPLETION_RE or
                             _LEADING_COMPLETION_RE - is further VETOED
                             outright when a continuing-work signal is
                             present anywhere in the domain
                             (_has_continuing_work_signal: a non-empty
                             Conductor-template "Running:" field, or one of
                             six phrases measured from real false
                             positives - "one to go", "remaining after",
                             "is/are still running", bold-wrapped
                             "**In progress:**" in any position (not only
                             as a sub-heading - see
                             _CONTINUING_WORK_PHRASE_RE's own docstring),
                             "review(s) running", "running on" (see
                             _CONTINUING_WORK_PHRASE_RE's own docstring for
                             the DS-157 round 2 corpus measurement behind
                             the last three and the "still open" phrase
                             that measurement dropped). This closes the
                             remaining false-positive shape the
                             identity-line restriction alone could not: a
                             genuinely short, sentence-complete completion
                             declaration ON the identity line, with the
                             still-in-progress signal appearing separately
                             in the body ("Security audit complete." ...
                             "Skeptic is still running.").
                             (DS-157) A turn whose identity line is NOT
                             itself a leading completion declaration (e.g.
                             "Both units shipped." - "shipped" alone, with
                             no trailing completion-adjacent word, does not
                             match _LEADING_COMPLETION_RE), but whose FIRST
                             body paragraph is ("**DS-156 is done.**
                             ..."), does NOT gain the `completion` WARRANT
                             here - see _has_body_completion_declaration's
                             docstring for the measured reason: granting the
                             warrant would route the turn onto the BLOCKING
                             _execution_prose_flag general branch, which
                             every real multi-paragraph prose completion
                             report in the DS-157 corpus fails (it permits
                             only State:/Running:/Blocked:/Waiting: slot
                             lines, never narrative bullets). Before DS-171,
                             this shape was instead recognized ONE LEVEL
                             DOWN, inside the now-deleted _status_only_flag
                             (via the now-deleted
                             _has_body_completion_declaration), which
                             suppressed that check's own ADVISORY status-
                             only nag without ever entering the warrant
                             dict above or the blocking classification path
                             in step 2 below. DS-171 deleted
                             _status_only_flag outright, so this hook no
                             longer suppresses anything for this shape; the
                             underlying status-only rule is carried by the
                             `dinostack` Claude Code output style instead
                             (see the Purpose section above), and
                             content/references/conductor-turn-format.md's
                             Hook contract section documents the residual
                             gap for non-Claude-Code harnesses, which have
                             no output-style mechanism.
              - answer:     a quoted fragment of the operator's immediately
                             preceding message, OR (DS-155)
                             _transcript_answer_bonus finding that the
                             operator's most recent GENUINE message (per
                             loop_guard.last_genuine_user_text) looks like a
                             direct question (_looks_like_question: a
                             trailing "?", or a "?" anywhere in a message
                             under _SHORT_QUESTION_TEXT_MAX_CHARS chars)
                             AND that question is still the IMMEDIATELY
                             preceding turn boundary - no genuinely
                             separate, earlier completed assistant turn
                             since it was asked
                             (_has_intervening_assistant_turn: a STALE
                             question, still sitting there after several
                             later background-agent check-in turns, grants
                             nothing; see that function's own docstring
                             for the corpus-measured fix - a pure-text
                             entry immediately followed by a SEPARATE
                             tool_use entry, the real shape, not a mixed
                             same-entry array - and the false negative
                             when the current turn's own entry is not yet
                             on disk). The transcript-derived bonus
                             licenses a plain-prose reply without the narrow
                             quoted-fragment shape below. Best-effort and
                             deliberately the weakest of the four
                             detectors.
            DS-151: the detection domain is restricted to the identity line
            plus UNFENCED body lines only (see _segment/_classify_warrants
            below) - a warrant token that appears only inside a fenced code
            block or pasted diff is an example being discussed, not a live
            warrant, and must not launder pasted content into a false
            decision/stoppage/completion/answer claim. The identity line
            stays in the domain because it carries "[phase: complete]".

         2. DS-156 three-way classification (STRICTLY SUBORDINATE to 1,
            exhaustive and mutually exclusive - see
            content/references/conductor-turn-format.md §9's
            "Classification order" bullet). Answer always wins the shape
            question, regardless of what else co-fires:

            (a) Answer turn (`answer` warrant PRESENT): no hook check
                runs here (`_answer_relevance_flag` is retired, see the
                Purpose section). The answer relevance rule, and the
                answer-first ordering rule DS-ANSWERFIRST added beside
                it, are both carried by prose - the always-loaded kernel
                paragraph in content/sections/02-delegation.md plus
                content/references/conductor-turn-format.md §5 - and
                stay deliberately unmechanized. This is the ONLY branch
                of the three-way split with no live hook check as of
                DS-ANSWERFIRST.

            (b) Execution turn (`answer` ABSENT, at least one of
                decision/stoppage/completion PRESENT): routes to
                `_execution_prose_flag` (BLOCKING BY DEFAULT - see the
                DS-158 carve-out below). Its domain depends on whether
                `stoppage` is the SOLE warrant present:
                  - Sole-stoppage branch: every non-blank RAW line after
                    the identity line, fenced or not, must be a
                    "Waiting:" line OR a well-formed State:/Running:/
                    Blocked: status slot line (DS-158, bounded by
                    STATUS_LINE_MAX_CHARS like the general branch below) -
                    "here is my status and here is what I'm blocked on" is
                    legitimate conductor output. Otherwise
                    predicate-identical to the deleted `_forced_yield_flag`
                    (same gate, same `_body_after_identity_line` domain,
                    same `_WAITING_LINE_RE`, no length test on Waiting:
                    lines).
                  - General branch (decision and/or completion present,
                    with or without stoppage): inspects only the
                    unfenced lines of the fence-aware status region
                    (`_segment`/`_regions`). A recognized
                    State:/Running:/Blocked: slot line (bounded by
                    STATUS_LINE_MAX_CHARS) or a Waiting:-shaped line
                    (unbounded length) is permitted for free; anything
                    else unfenced is a shape violation that BLOCKS unless
                    (DS-158, round 2 fix) EVERY CONTIGUOUS BLOCK of such
                    unrecognized lines reads as answer-shaped prose per
                    `_is_answer_shaped_prose`, in which case it downgrades
                    to ADVISORY instead - classified PER block (a
                    recognized slot/Waiting: line, a fence boundary, or a
                    blank line breaks contiguity), never as one flattened
                    union of the whole status region, so a single developed
                    paragraph cannot launder an unrelated, non-adjacent
                    narrative-creep sprawl elsewhere in the same turn.
                  On BOTH branches, the identity line at position 1 is
                  additionally checked for LENGTH ONLY (never shape)
                  against STATUS_LINE_MAX_CHARS, BLOCKING and unaffected
                  by the DS-158 carve-out - EXCEPT when the identity line
                  is itself a sole Waiting: line (see
                  _is_sole_waiting_line_turn), which skips this check
                  entirely and stays length-unbounded like every other
                  Waiting: line.
                  (DS-ANSWERFIRST) The general branch additionally
                  bounds the COUNT of recognized slot lines against
                  SLOT_LINE_MAX_COUNT (3) and rejects two slot lines
                  sharing a label - always BLOCKING, with no downgrade
                  path (both are pure counts over an already-recognized
                  fixed label set, with no prose content to be
                  answer-shaped). The sole-stoppage branch's `Waiting:`
                  count stays UNBOUNDED, per §7.

            (c) Zero-warrant turn (neither Answer nor any of
                decision/stoppage/completion present): routes to
                `_status_only_flag` (BLOCKING, DS-ANSWERFIRST). Its two
                suppressors are STRUCTURAL, not the DS-157/DS-161
                phrase-and-shape helpers that used to sit here
                (`_has_body_completion_declaration` and
                `_status_only_prose_is_explanatory` stay deleted): a
                genuine operator question in the transcript, and a
                whole-body answer-shaped-prose recall. See that
                function's own docstring for the three-condition gate
                and the fail-open contract.

            Known implementation seam (DS-151 amendment A7, historical -
            the two ADVISORY-only leaves (a) and (c) it referred to are
            retired as of DS-171; kept here for the git-blame trail):
            the retired `_status_only_flag` operated on the raw,
            unsegmented body-line list (`_body_after_identity_line`), NOT
            on `_segment`'s fence-aware structure that
            `_execution_prose_flag` and check 3 below consume.
            `_execution_prose_flag` itself DOES use `_segment`/`_regions`
            on its general branch (this is new structural coverage DS-156
            adds), but keeps the raw-line domain on its sole-stoppage
            branch to stay predicate-identical to the deleted
            `_forced_yield_flag`.

         2b. Turn-charge volume check: RETIRED (DS-171). Previously a
            mechanical backstop for the "1-3 status lines per turn"
            promise in content/references/conductor-turn-format.md - see
            the Purpose section above for why it moved to the
            `dinostack` output style instead of staying a reactive,
            post-hoc Stop-hook nudge. `_turn_charge`/`_volume_flag` and
            the BASE_BODY_BUDGET/FENCE_FREE_LINES/WAITING_LINE_MAX_CHARS/
            ANSWER_BODY_BUDGET constants that fed them are deleted, not
            merely disabled.

         2d. Stopped-lane wait check (`_stopped_lane_wait_flag`, BLOCKING):
            runs on every turn regardless of check 2's routing and blocks
            a `Waiting:` line naming a ds-lane lane whose meta status is
            `blocked` or `done`. Its finding is joined onto any check-2
            block. See that function's docstring.

         3. Operator-decisions item-sprawl check: flags any single
            "## Operator decisions" item (a numbered or bulleted top-level
            line, with continuation lines - INCLUDING fenced content,
            amendment A2 - folded in) whose line count exceeds
            ITEM_FREE_LINES (aliased MAX_LINES_PER_DECISION_ITEM). Item
            COUNT stays completely unbounded, per
            content/sections/02-delegation.md's ban on a numeric item-count
            cap; this checks per-item SHAPE against the "recommended
            action, one line of why, and the reversal offer" format that
            same rule mandates - a different axis from the banned count
            cap, not a restatement of it.

         Check 2's general branch (`_execution_prose_flag`) and check 3
         (`_decision_item_sprawl_flag`) both consume the shared
         _segment/_regions/_decision_items helpers - the single source of
         truth for fence and region structure. This is deliberate: two
         independent parsers drifting apart (the old
         _count_core_body_lines and the old _decision_item_sprawl_flag
         each re-parsed the text separately) is exactly what produced the
         DS-151 CF-2 convergence failure.

         ---------------------------------------------------------------
         Charge model (DS-151 rewrite; RETIRED DS-171)
         ---------------------------------------------------------------

         This section documented the turn-charge volume model
         (`_turn_charge`/`_volume_flag`, plus the BASE_BODY_BUDGET/
         FENCE_FREE_LINES/WAITING_LINE_MAX_CHARS/ANSWER_BODY_BUDGET
         constants) - all deleted as of DS-171. See the Purpose section
         above for what replaced it (the `dinostack` output style) and
         why. The full historical model description is preserved in git
         history at the commit that retired it; it is not repeated here
         since it documents code that no longer exists.

         This ordering (warrant classification is authoritative; checks
         2 and 3 are all downstream of it) is the whole design. Two prior
         review rounds rejected an earlier version of this hook that fired
         on correct, fully-warranted turns - a guard that fires on correct
         behavior trains the conductor to ignore its own feedback channel,
         which is worse than no hook at all.

         `background_tasks[]` in the Stop payload is deliberately NOT read
         at all. An earlier design used it and was rejected: harness state
         cannot distinguish "the conductor is yielding" from "the
         conductor is doing something else while agents happen to be
         running in the background" - only the shape of the message text
         itself can.

         A two-layer loop guard bounds how often this hook can re-invoke the
         model - via a BLOCK (`_execution_prose_flag`, DS-156, or
         `_status_only_flag`, DS-ANSWERFIRST) or an ADVISORY (the
         decision-sprawl check, or a DS-158-downgraded
         `_execution_prose_flag` finding) - mirroring the sibling
         enforce-no-abdication.py. On the
         Claude Code harness, a Stop hook's block (or `additionalContext`
         advisory) re-invokes the model immediately (it does not wait for a
         user turn); when the conductor is blocked on a user decision it has
         nothing substantive to say, so it writes a short status turn, the
         hook flags it, the block/advisory re-invokes the model, and the
         pair loops until the harness's own 9-consecutive-block override
         fires. Layer 1: the `stop_hook_active` payload flag - set by CC
         when this Stop event itself was triggered by a prior Stop-hook
         action - exits silently right after stdin parse. Layer 2: a
         counter-cap backstop for CC bug #54360 (stop_hook_active can fail
         to propagate when a UserPromptSubmit hook interleaves system
         reminders), state at
         <cwd>/.agentic/.turn-shape-guard-fire-count; the counter increments
         and persists BEFORE each block/advisory (a finding whose count
         cannot be persisted is NOT emitted - it would lose its loop bound)
         and resets on a clean turn and on a genuine new user message, so a
         flagged conductor gets at most CONSECUTIVE_BLOCK_CAP block/advisory
         emissions before this hook goes silent. ONE shared counter/cap
         governs ALL FOUR checks (DS-156; DS-ANSWERFIRST restored
         `_status_only_flag`; the stopped-lane wait check made it four) - the cap is
         tested once in main() before any check dispatches, and there is no
         per-check loop bound.
         The counter + user-message-counting machinery lives in the shared
         module hooks/lib/loop_guard.py, loaded lazily via
         _load_loop_guard(); when cwd is absent (synthetic payloads only -
         the CC Stop payload always carries cwd) the counter cannot be
         scoped, so this hook falls through to its legacy advisory-only
         behavior rather than silently swallowing findings.

         Undocumented-until-DS-155 UX cost of the above: the loop guard
         bounds how many TIMES the model is re-invoked, but it does nothing
         about what the operator SEES on each re-invocation. The harness
         does not retract or replace the already-streamed flagged message
         when `additionalContext` re-invokes the model - the operator sees
         BOTH the original flagged turn AND the corrected re-invocation
         turn, back to back, for every single advisory fire. At
         CONSECUTIVE_BLOCK_CAP=2 that is up to two extra visible duplicate
         turns stacked on top of the one substantive turn the operator
         actually wanted, on ONE user-facing exchange. This is a real,
         user-visible cost of the advisory mechanism itself, not a bug in
         the loop-count bound - see also
         content/references/conductor-turn-format.md's Hook contract
         section and residual-false-positive list, which name the same
         cost from the operator-facing side.

Public API: Run as a Claude Code Stop hook (matcher: "*"). Reads JSON from
            stdin. ALWAYS exits 0 (DS-156: the process exit code stays 0
            even on a BLOCKING finding - it is the `"decision": "block"`
            payload, not the process exit code, that stops the turn, the
            same convention enforce-no-abdication.py uses). On a clean
            turn (no findings), emits nothing on stdout. On a BLOCKING
            finding, emits exactly one JSON object:
              {"decision": "block", "reason": "TURN-SHAPE: <finding>"}
            DS-ANSWERFIRST: `_status_only_flag`'s finding is uniformly
            BLOCKING with no downgrade path - its two structural
            suppressors resolve to a SILENT ALLOW rather than to an
            advisory, so it emits either the block payload or nothing.
            DS-158: `_execution_prose_flag` findings are NOT uniformly
            BLOCKING any more - its general branch can downgrade an
            unrecognized-line finding to ADVISORY when the content is
            answer-shaped prose (see that function's docstring and
            `_is_answer_shaped_prose`). On any advisory-routed finding -
            whether from the decision-sprawl check or a DS-158 downgraded
            `_execution_prose_flag` finding - emits exactly one JSON
            object:
              {"hookSpecificOutput": {"hookEventName": "Stop",
                                       "additionalContext": "TURN-SHAPE: <finding>"}}
            `additionalContext` (not `systemMessage`) is used deliberately -
            it reaches the model as a system reminder on its next turn,
            giving the conductor a chance to self-correct, whereas
            `systemMessage` is operator-only and invisible to the model.

Upstream deps: Python 3 stdlib only (json, os, re, sys) plus the shared
               hooks/lib/loop_guard.py module (counter + user-message-
               counting machinery for the loop guard), loaded lazily via
               _load_loop_guard(), and hooks/lib/repo_root.py
               (resolve_agentic_cwd - anchors the config.json read below to
               the repo root instead of the raw payload cwd), loaded lazily
               via _load_repo_root() (mirrors the loop-guard loader).
               Lazily imports the shared fire-logging helper
               hooks/lib/enforcement_log.py (log_fire) only on the branch
               that emits a finding - see _load_log_fire().

Downstream consumers: Claude Code hook runner (Stop event, matcher "*").
                      Wired via ~/.claude/settings.json by
                      .claude/install.sh, registered AFTER
                      enforce-no-abdication.py (order: stop-context.js ->
                      enforce-no-abdication.py -> enforce-turn-shape.py).
                      Because a revert of this file would otherwise leave a
                      dangling registration that blocks every stop
                      (`python3 <missing path>` exits 2, the BLOCKING Stop
                      code), install.sh registers this hook via a guarded
                      command string
                      (`test -f ... && python3 ... || exit 0`), not the
                      bare `python3 {path}` form its siblings use.

Failure modes:
    - Malformed/unparseable stdin: fail-open (exit 0, emit nothing).
    - AE_TURN_SHAPE_GUARD_DISABLE=1: short-circuits to exit 0 before any
      other processing, checked FIRST in main() (mirrors
      enforce-no-abdication.py's KILL_SWITCH_ENV idiom).
    - Config toggle is turn_shape_guard_enabled in .agentic/config.json,
      and its polarity is DELIBERATELY INVERTED from the sibling
      abdication_guard_enabled: this hook's guard is `config.get(
      "turn_shape_guard_enabled") is not False` - i.e. default ON when the
      key or the whole config file is absent. This is intentional, not an
      oversight to "fix" into matching the sibling: it governs ALL FOUR
      checks together (there is no separate toggle per check), and the operator
      decision (DS-156) retains this default-on posture even though
      `_execution_prose_flag` can now block, rather than introducing a
      second opt-in gate for the same hook. A missing or unreadable
      config.json is treated as an empty {} (i.e. the guard stays ON), not
      as a disable signal.
    - Empty/unavailable message text (last_assistant_message absent and
      the transcript fallback yields nothing): fail-open (exit 0, emit
      nothing) - there is nothing to classify.
    - Any exception anywhere in main(): fail-open via an outer
      try/except wrapping the entire body (exit 0), matching
      enforce-no-abdication.py's defense-in-depth pattern.
    - stop_hook_active=true: exit 0 silently (Layer 1 primary re-entrancy
      guard) - a re-invocation must never re-flag the same turn.
    - Cache-keepalive ping turn (loop_guard.is_ping_ack_turn: the turn
      answers a hooks/cache-keepalive.py ping and either uses only CronList
      or CronDelete and ends with "ok" or the exact reply line from the
      gate note, or carries the hook's wrap note and
      its last line starts with "Session wrapped", "Session wrap skipped"
      or "Session wrap failed"): exit 0 silently, checked right after
      stop_hook_active. Every other turn gets full enforcement.
    - Counter >= CONSECUTIVE_BLOCK_CAP: exit 0 silently, no advisory
      (Layer 2 backstop for CC bug #54360) - the loop is bounded.
    - Counter write fails (unwritable .agentic/, full disk, corrupt tmp,
      etc.): exit 0 silently, no advisory. Rationale: an advisory whose
      count cannot be recorded loses its loop bound; the safe degradation
      is "don't flag" (never an unbounded advisory loop). Only advisories
      after the incremented count has been successfully persisted are
      emitted.
    - hooks/lib/loop_guard.py cannot be loaded, or cwd is absent so the
      counter cannot be scoped: when cwd is absent this hook falls through
      to its legacy advisory-only behavior (synthetic payloads only); when
      cwd is present but the module cannot load, exit 0 silently (same
      rationale as a failed counter write - never emit an advisory without
      a loop bound).
    - DS-156: this hook CAN return a blocking decision. Three code paths
      emit {"decision": "block", ...} - `_execution_prose_flag`'s finding
      branch, `_status_only_flag`'s finding branch (DS-ANSWERFIRST), and
      `_stopped_lane_wait_flag`'s finding. Every OTHER path (advisory findings, clean turns,
      every fail-open/fail-closed guard above) still exits 0 with either
      no stdout or an advisory `additionalContext` object; the process
      exit CODE is 0 in every case (see "Public API" above).
    - DS-ANSWERFIRST, `_status_only_flag` fail-open: any exception inside
      that function, or an unavailable `_LOOP_GUARD` (so
      `last_genuine_user_text` cannot be read), returns None - a silent
      allow, never a block. A signal the check cannot compute must never
      manufacture a finding. Note this is the SAME `_LOOP_GUARD`
      unavailability `main()` already treats as a hard exit-0 when cwd is
      present; the in-function guard covers the cwd-absent (synthetic
      payload) path, where `main()` falls through instead.
    - DS-ANSWERFIRST, SLOT_LINE_MAX_COUNT: no separate config toggle or
      kill switch. Both new checks are governed by the existing
      `turn_shape_guard_enabled` config key and the existing
      `AE_TURN_SHAPE_GUARD_DISABLE=1` kill switch, per this hook's
      no-per-check-toggle contract stated above, and are bounded by the
      existing shared CONSECUTIVE_BLOCK_CAP loop guard.

Performance: < 5 ms per call on typical transcripts - one optional config
             file read and, only when last_assistant_message is absent, a
             single reverse scan of the transcript JSONL to recover the
             most recent assistant message's text. A turn carrying a
             `Waiting:` line adds a lazy import of
             hooks/lib/git_worktree.py, a `.git`-ancestor walk, one
             run-dir listing, and a meta-file read per matched lane name;
             no subprocess.
"""

import json
import os
import re
import sys

# Kill-switch: set this env var to 1 to disable enforcement entirely.
KILL_SWITCH_ENV = "AE_TURN_SHAPE_GUARD_DISABLE"

# Max consecutive block/advisory emissions since the last new user message
# before this hook goes silent. Keeps the loop guard reachable even when CC
# bug #54360 prevents stop_hook_active from propagating. Shared by ALL
# FOUR checks - _execution_prose_flag (blocking, DS-156), _status_only_flag
# (blocking, DS-ANSWERFIRST), _stopped_lane_wait_flag (blocking) and the
# advisory decision-sprawl check - one
# counter/cap governs how many times any of them can re-invoke the model.
CONSECUTIVE_BLOCK_CAP = 2

# Counter state file (under .agentic/ which is gitignored). Distinct from the
# abdication hook's .abdication-guard-fire-count so the two guards never
# share state.
COUNTER_FILENAME = ".turn-shape-guard-fire-count"
# State file format: single JSON object {"count": N, "last_user_msg_count": M}

# ---------------------------------------------------------------------------
# Shape-check constants (DS-151 origin; DS-171 retired the turn-charge
# volume model - BASE_BODY_BUDGET, FENCE_FREE_LINES, WAITING_LINE_MAX_CHARS,
# and ANSWER_BODY_BUDGET are GONE, along with _turn_charge/_volume_flag that
# consumed them. The volume RULE (keep execution-turn status slots short;
# keep Answer-turn prose free of runaway padding) is not gone - it moved to
# the always-injected `dinostack` Claude Code output style
# (content/output-styles/dinostack.md), with content/references/
# conductor-turn-format.md staying the normative cross-harness statement of
# the rule itself. What remains here is the structural SHAPE constants that
# still gate `_execution_prose_flag` (BLOCKING) and
# `_decision_item_sprawl_flag` (advisory, unaffected by this retirement).
# ---------------------------------------------------------------------------
#
# See the module docstring's "Charge model" section (historical) and
# content/references/conductor-turn-format.md for the normative rule
# statements.
#
#   - ITEM_FREE_LINES=3: content/sections/02-delegation.md via
#     content/references/conductor-turn-format.md - "the recommended
#     action, one line of why, and the reversal offer" is three
#     conceptual components, one line each.
ITEM_FREE_LINES = 3  # per Operator-decisions item

# DS-156. Bounds two distinct things, on every execution-turn branch of
# _execution_prose_flag: the identity line at position 1 (both branches),
# EXCEPT when _is_sole_waiting_line_turn holds (a turn whose entire
# non-blank content is one Waiting: line skips this check entirely); and a
# State:/Running:/Blocked: slot line (general branch only - the
# sole-stoppage branch permits no slot lines at all). See
# content/references/conductor-turn-format.md's "STATUS_LINE_MAX_CHARS ...
# is defined exactly once, here" paragraph for the full normative
# definition and rationale. Deliberately does NOT bound a Waiting: line in
# the body - importing this bound there would convert the hook's only
# forced-yield path from a silent pass into a block, a behavior change
# nobody has authorized.
STATUS_LINE_MAX_CHARS = 200

# DS-ANSWERFIRST. Sibling to STATUS_LINE_MAX_CHARS: that constant bounds how
# LONG one status slot line may be, this one bounds how MANY there may be.
# Checked on _execution_prose_flag's GENERAL branch only - the sole-stoppage
# branch's `Waiting:` count stays deliberately unbounded, per
# content/references/conductor-turn-format.md §7 (a forced-yield turn carries
# one Waiting: line per agent, however many that is). Two distinct violations
# share this bound: more than SLOT_LINE_MAX_COUNT recognized slot lines in the
# status region, and two slot lines sharing a label. Three is the number of
# NAMED slots the format defines (State/Running/Blocked), one line each - so
# a fourth line, or a repeated label, is structurally not the format rather
# than merely a long one.
#
# This is NOT a revival of the retired _turn_charge/_volume_flag model: there
# is no whole-message charge, no free pools, and no BASE_BODY_BUDGET. It
# counts recognized slot lines only, and only on one branch.
#
# Named catch (docs/overview/vision.md Pillar 8, first half): between
# DS-171's retirement of the turn-charge volume model and DS-ANSWERFIRST,
# NOTHING bounded the slot-line count - a turn could carry twenty
# well-formed, individually-compliant `State:` lines and pass every check,
# against a prose rule that says "1-3 status lines per turn".
#
# Retirement condition (Pillar 8, second half): this bound retires
# TOGETHER WITH STATUS_LINE_MAX_CHARS, when the State:/Running:/Blocked:
# slot vocabulary is replaced by a structured field the harness renders
# (a JSON/YAML status block rather than labelled prose lines). At that
# point both the count and the length axis become properties of a schema
# rather than shape checks over free text, and enforcing them here would
# be duplicate machinery. It is NOT a permanent floor: it is a shape
# check over a specific textual convention, and it retires with that
# convention.
SLOT_LINE_MAX_COUNT = 3

# Kept as its own name (rather than inlining ITEM_FREE_LINES everywhere) so
# external references to the per-item cap keep a stable, descriptive name.
MAX_LINES_PER_DECISION_ITEM = ITEM_FREE_LINES

# ---------------------------------------------------------------------------
# Classifier patterns
# ---------------------------------------------------------------------------

# "## Operator decisions" heading (see content/sections/02-delegation.md
# "Operator decisions go last in the turn"). Case-insensitive, tolerant of
# 2+ leading hashes and an optional trailing colon - mirrors
# enforce-no-abdication.py's _OPERATOR_DECISIONS_HEADING_RE.
_OPERATOR_DECISIONS_HEADING_RE = re.compile(
    r"^[ \t]*#{2,}\s*operator decisions\s*:?\s*$",
    re.IGNORECASE | re.MULTILINE,
)

# A "Waiting:" line - the forced-yield / hard-stop marker.
_WAITING_LINE_RE = re.compile(r"^\s*waiting\s*:\s*\S", re.IGNORECASE)

# Markup-blindspot fix (real-corpus turn_0267/turn_0314, measured against
# 320 real conductor turns extracted from ~/.claude/projects at DS-159
# HEAD - see content/references/conductor-turn-format.md's
# residual-false-positive list). A markdown ATX heading ("#" through
# "######") or a pipe-delimited table row (a data row OR its `---`
# separator row) is a recognized STRUCTURAL element in the status
# region, the same way a State:/Running:/Blocked: slot line or a
# Waiting: line already is - not narrative prose to be judged on
# average-words-per-unit. A short, entirely legitimate heading like
# "## /ds-wrap complete" or a compact status table forms its own
# low-word-count "unit" with no terminal sentence punctuation and
# routinely failed _is_answer_shaped_prose's discriminator purely
# because a heading/table row is not a sentence - not because it is
# narrative creep. Recognized here the same way a slot/Waiting: line is:
# the line breaks block contiguity and is SKIPPED entirely, never folded
# into a block's word/unit count, so it can never itself supply the
# average-words evidence another block needs to downgrade.
#
# Can a creep author defeat this by formatting narrative pings as
# headings or a table? Two distinct axes, both now bounded, and it is
# important not to overstate what closes each one (Skeptic Major 1/2,
# original bound claim measured false - see below):
#
#   1. LENGTH (a single arbitrarily long line prefixed "## " or wrapped
#      in "| ... |"). This is bounded DIRECTLY by _STATUS_LINE_MAX_CHARS
#      at the recognition site itself, in _execution_prose_flag - a
#      recognized heading/table row over STATUS_LINE_MAX_CHARS is NOT
#      treated as exempt structure at all; it is a length violation and
#      BLOCKS immediately, exactly the same way an over-length
#      State:/Running:/Blocked: slot line already does. Measured before
#      this bound existed: a 1,406-character single line prefixed "## "
#      or wrapped in "| ... |" produced NO block and NO advisory finding
#      at all (the volume check's LINE-COUNT model never saw it, since
#      it was one recognized, skipped line) - the exact gap DS-156's
#      STATUS_LINE_MAX_CHARS bound on the identity line was built to
#      close, reopened by this fix's own two-character prefix. Closed.
#   2. VOLUME (many separate SHORT recognized heading/table lines, each
#      individually within STATUS_LINE_MAX_CHARS). A well-formed-length
#      recognized line is skipped by this STRUCTURAL shape check
#      (_execution_prose_flag) - historically this was also charged by
#      the turn-charge CHARGE model (_turn_charge/_volume_flag), which
#      DS-171 retired (see the module docstring's Purpose section); an
#      unbounded SPRAWL of short heading- or table-formatted lines is no
#      longer bounded by any hook-level volume check. The volume RULE
#      itself is unchanged - it is now carried by the `dinostack` output
#      style instead. This axis is a LINE-COUNT budget only - it does not, and never
#      did, bound the CONTENT LENGTH of an individual line; axis 1 above
#      is what closes that. Recognition is also NOT a fixed label
#      vocabulary the way State:/Running:/Blocked: is - a well-formed-
#      length heading/table row's CONTENT remains as unbounded as a
#      well-formed-length slot line's content already is (bounded SHAPE
#      and LENGTH, never MEANING, the same limitation the Known
#      uncovered shapes table in conductor-turn-format.md already
#      discloses for slot lines).
_MARKDOWN_HEADING_RE = re.compile(r"^ {0,3}#{1,6}[ \t]+\S")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")

# DS-156. A recognized State:/Running:/Blocked: status slot line - the
# fixed-set label whitelist _execution_prose_flag's general branch
# permits (content/references/conductor-turn-format.md §4 step 2). A
# label the whitelist was not taught (e.g. "Note:") fails CLOSED (is
# flagged), matching the Known-uncovered-shapes table's explicit "an
# INVENTED label ... FAILS CLOSED" disclosure - this is a fixed-set shape
# test, never a content-legitimacy test.
#
# DS-ANSWERFIRST: group 1 captures the matched label so the general branch
# can enforce SLOT_LINE_MAX_COUNT's duplicate-label half. The group was
# non-capturing before; every other call site tests truthiness only, so
# capturing it is behaviour-neutral for them.
_STATUS_SLOT_LINE_RE = re.compile(r"^\s*(state|running|blocked)\s*:\s*\S", re.IGNORECASE)

# Terminal-completion signal, ANYWHERE in the domain (identity line + body).
# "[phase: complete]" or an unambiguous terminal-completion phrase.
# Deliberately does NOT match a bare past participle ("done", "shipped",
# "merged") - those are this repo's canonical non-warranted status-ping
# vocabulary ("unit 2 merged", "PR merged, pulling main") and must never be
# laundered into a completion warrant.
#
# DS-156 additions (structured-field sentinels, safe anywhere in the domain
# because the label itself is what makes them unambiguous, not their
# position): `state: complete` / `state: work complete` - the Conductor
# template's own "State:" field (content/references/conductor-turn-format.md's
# "Conductor\nState: ...\nRunning: ...\nBlocked: ..." shape); `run complete`
# / this repo's fixed PR-review-run closing phrase; `all state files are
# written` - the same PR-review-run's other closing phrase.
#
# DS-156 round 3 (Skeptic-caught sampling-frame error - see
# _LEADING_COMPLETION_RE's docstring): `status: DONE` / `status:
# DONE_WITH_CONCERNS` and `review complete` are DELETED, not narrowed. Both
# were justified by an unfiltered corpus that was ~48% subagent (sidechain)
# transcript turns - a population `enforce-turn-shape.py` never evaluates,
# since it is registered on the `Stop` event only (`.claude/install.sh`),
# which fires for the main agent; subagent turns fire `SubagentStop`
# instead, a different, unregistered event. Re-measured on main-agent-only
# turns (isSidechain absent/false): `status: DONE` / `DONE_WITH_CONCERNS`
# contributed 0 of 103 newly-recognised main-agent completions (all 72 of
# its overall-corpus hits were sidechain engineer-role returns); `review
# complete` likewise contributed 0. Worse than merely useless: a conductor
# never emits `Status: DONE` itself - its only appearance in a real
# conductor turn is a RELAY of a subagent's return text (`"The engineer
# returned Status: DONE, spawning the Skeptic now."`), which is exactly a
# still-in-progress turn the guard must still flag. Per AGENTS.md's "prefer
# deletion once nothing is load-bearing" rule, both are removed rather than
# re-scoped. `state: complete` (14), `run complete` (29), and `all state
# files are written` (25) DO have nonzero main-agent contribution and are
# kept, gated by `_has_continuing_work_signal` below.
_COMPLETION_RE = re.compile(
    r"\[phase:\s*complete\]"
    r"|\ball\s+(?:done|complete)\b"
    r"|\bfully\s+complete\b"
    r"|\btask(?:s)?\s+(?:is|are)\s+complete\b"
    r"|\bwork\s+is\s+complete\b"
    r"|\bnothing\s+(?:left|more)\s+to\s+do\b"
    r"|\bstate\s*:\s*(?:work\s+)?complete\b"
    r"|\brun\s+(?:is\s+)?complete\b"
    r"|\ball\s+state\s+files\s+are\s+(?:written|updated|current)\b",
    re.IGNORECASE,
)

# DS-156: a continuing-work signal - when present ANYWHERE in the domain, it
# vetoes the completion warrant regardless of which pattern above or below
# would otherwise have granted it (see _classify_warrants). Two components:
#
#   1. `_RUNNING_FIELD_ACTIVE_RE` - the Conductor template's own "Running:"
#      field carrying a non-empty, non-"nothing"/non-"none" value. Round 3
#      finding: `state: complete` (and the leading-declaration pattern
#      below) both matched turns like "State: work complete and live.\n
#      Running: knowledge PR #1027 auto-merge watcher.\nBlocked: none." -
#      the SAME template's sibling field says work is still running, which
#      the pre-round-3 regex ignored entirely. 7 of the 103 newly-recognised
#      main-agent turns in the round-2 measurement were this exact shape.
#   2. `_CONTINUING_WORK_PHRASE_RE` - derived from 4 REAL main-agent turns
#      the round-3 Skeptic review hand-labelled as false positives (not a
#      hand-written phrase list assumed to generalise - each phrase below
#      is traceable to one of these 4):
#        - "Self-hosting is done. Two Phase 5 deliverables down, one to
#          go." -> `\bone\s+(?:more\s+)?to\s+go\b`
#        - "Done and moving." / body: "Unit C running ... Remaining after
#          C: unit F's re-review, then tests, CI wiring, doc sync." ->
#          `\bremaining\s+after\b`
#        - "Security audit complete." / body: "I will wait for the
#          integration Skeptic to finish ... Skeptic is still running." ->
#          `\b(?:is|are)\s+still\s+running\b`
#        - "Done." / body: "the two background agents ... are still
#          running; I'll fold their results in when they land." -> the
#          same `(?:is|are)\s+still\s+running` phrase.
#      A broader first attempt (also matching bare "waiting on/for" and
#      "still <adjective>" generally) was measured and REJECTED: it
#      additionally caught 6 genuinely-complete main-agent turns where the
#      phrase described something OTHER than this turn's own work ("AUT-405
#      is waiting on [these images]", "three things waiting on you:",
#      "Other Claude Code sessions are still running the pre-refresh hooks"
#      - an unrelated session, not this turn's own dependency). Narrowing to
#      the 3 phrases actually present in the 4 confirmed real false
#      positives, plus the Running: field check, catches all 4 confirmed
#      false positives and all 7 Running:-field cases while introducing
#      exactly 1 new over-suppression in the same measurement pass (a
#      genuine completion mentioning "Other ... sessions are still
#      running" as an unrelated aside) - disclosed as a residual trade-off
#      below, not chased further, matching the discipline already applied
#      to the sub-heading gap. CONVERSE DISCLOSURE (Skeptic Major, round
#      3 sign-off): this veto is deliberately NON-GENERALIZING - it catches
#      only the phrasings measured in the corpus, not "continuing work" as
#      a concept. A leading "Done." paired with any OTHER realistic
#      in-progress phrasing not in the 3-phrase list ("next up", "in
#      flight", "underway", "pending the review", "I'll pick this up
#      when...", "round 2 is running now", etc.) is granted the warrant
#      and goes quiet. This is a deliberate precision-over-recall choice,
#      not an oversight: the measured incidence of these other phrasings
#      in the real corpus is 0 of 90 newly-recognised main-agent turns,
#      and the broader alternative's measured cost (6 wrongly-suppressed
#      genuine completions, see above) is worse than this gap's cost. Not
#      widened without a fresh corpus measurement justifying it.
# DS-157 round 1 added four phrases here; DS-157 round 2 (this version,
# Skeptic Major 1) narrowed/dropped two of them after a fresh full-corpus
# both-directions measurement showed the round-1 set broke as much as it
# fixed on THIS regex specifically (it is shared between
# `_has_body_completion_declaration`'s advisory-suppression use below and
# `_classify_warrants`'s `completion` WARRANT-granting use at
# `_classify_warrants:1113` - round 1's safety analysis reasoned only about
# the former and never noticed the latter). Full-population corpus method
# (same ~/.claude/projects extraction as `_LEADING_COMPLETION_RE`'s
# docstring, main-agent-only, isSidechain absent/false; 3,937 final turns,
# 324 matching any of the four round-1 candidate phrases): each phrase was
# measured in isolation against a BASE (pre-DS-157, 3-phrase) regex, on
# both the `completion` warrant delta and the `_status_only_flag` advisory
# delta.
#   - "review(s) running" / "running on" (KEPT, unchanged from round 1) -
#     "Review running on #639", "Two reviews still running" (the
#     bare-noun-subject form the existing `is|are still running` phrase
#     above does not match, since there is no is/are). Measured: 0
#     completion-warrant false-positive losses, 1 legitimate loss ("A
#     cleanup pass is running on three Minors" - genuinely this turn's own
#     unfinished work), 2 correctly-still-advisory newly-firing cases, both
#     inspected and both genuine (the same "Review running on #639" turn
#     that motivated the phrase, plus the round-1 "in progress" sub-item
#     trap below).
#   - "in progress" (NARROWED, round 2): round 1's bare `\bin\s+progress\b`
#     was measured causing 7 full-population completion-warrant losses, ALL
#     traced to a tracker STATUS VALUE describing an OTHER ticket ("AUT-577
#     still In Progress in another session", "set to In Progress", table
#     cells, backtick-quoted status values) - not this turn's own remaining
#     work. Its one genuine motivating case ("**Done and independently
#     verified:** ... **In progress:** the two remaining Majors...") is
#     bold-wrapped "in progress" - narrowing to that exact shape
#     (`\*\*in\s+progress:?\*\*`) measured 0 of the 7 false positives (none
#     of them are bold-wrapped as exactly "in progress") while still
#     catching the motivating case. NOTE: the narrowed regex has no
#     positional constraint - it matches bold-wrapped `**In progress**` in
#     ANY position (line start, mid-sentence, sub-item), not only when used
#     as a markdown sub-heading. Do not describe this shape as a
#     "sub-heading" elsewhere; that overstates what the regex actually
#     matches (Skeptic finding, DS-157 round 3, Minor 1).
#   - "still open" (DROPPED, round 2) - measured causing 10 full-population
#     completion-warrant losses, 100% false positives on inspection: every
#     instance described a backlog/PR/ticket list ("Still open, in priority
#     order: **THU-85**...", "#414/#422, still open separately", "Still
#     open from earlier, if you want any of it:") - the same
#     other-work-not-this-turn's-own-work shape `_CONTINUING_WORK_PHRASE_RE`'s
#     own docstring above already documents and rejects for the broader
#     phrase set this regex superseded. Its one real motivating instance
#     ("Split done. ... Review running on #639 ... Two loose ends still
#     open.") is already caught by the kept "running on" phrase in the same
#     message - "still open" was redundant there, not load-bearing. No
#     narrower form was substituted: unlike "in progress", no single
#     recurring SHAPE (bold-wrapped, tracker-value, etc.) separates its true
#     from false uses in this corpus; the generic "open" is backlog/PR/
#     issue vocabulary too common to narrow safely without a larger sample.
_RUNNING_FIELD_ACTIVE_RE = re.compile(
    r"^\s*running\s*:\s*(?!nothing\b)(?!none\b)\S", re.IGNORECASE | re.MULTILINE
)
_CONTINUING_WORK_PHRASE_RE = re.compile(
    r"\b(?:is|are)\s+still\s+running\b"
    r"|\bone\s+(?:more\s+)?to\s+go\b"
    r"|\bremaining\s+after\b"
    r"|\*\*in\s+progress:?\*\*"
    r"|\breview(?:s)?\s+running\b"
    r"|\brunning\s+on\b",
    re.IGNORECASE,
)


def _has_continuing_work_signal(text: str) -> bool:
    return bool(_RUNNING_FIELD_ACTIVE_RE.search(text)) or bool(
        _CONTINUING_WORK_PHRASE_RE.search(text)
    )


# DS-156: a LEADING completion declaration - the identity line (the very
# start of the domain, matched via \A / .match() so MULTILINE is never
# enabled and no line other than the first can match) opens with a short
# terminal claim. Two shapes:
#   1. Up to 3 leading words, then "is"/"are", then "done"/"complete"/
#      "completed", then up to 2 short trailing modifiers ("and verified",
#      " deployed") before terminal punctuation. Covers "Done.",
#      "Verification complete.", "Both PRs are done and verified.".
#      Terminal punctuation is `[.!:]` ONLY (round 3: comma removed - see
#      docstring below, Skeptic Major 3) - a trailing comma marks a clause
#      boundary, not a sentence boundary, and matching through it let the
#      pattern grant the warrant on a leading CLAUSE while ignoring
#      whatever continuation followed the comma.
#   2. A leading past-participle completion verb (merged/shipped/deployed/
#      pushed/landed) followed within 40 chars by a completion-adjacent
#      word (live/deployed/merged/complete/done/cleaned up). Covers "Merged
#      and fully cleaned up.".
#
# Corpus method (DS-156, ticket: repo-local ad-hoc, not a numbered ticket
# in this session): extracted every FINAL assistant-turn text (grouped by
# transcript `message.id`, excluding any group that itself contains a
# tool_use block, i.e. the same "completed turn" scope the Stop hook acts
# on) from ~/.claude/projects - 3,341 files, 165,965 assistant entries.
#
# Round 1 measured on the UNFILTERED corpus (6,744 candidate final turns,
# 1,231 already flagged status-only): 7 candidate anywhere-scoped phrases,
# incl. a "merged and (live|deployed)" phrase. A 50-item hand-verified
# sample of newly-matched turns found 3 false positives, ALL traced to the
# "merged/shipped and (live|deployed)" phrase matching a COMPLETED
# SUB-ITEM's description inside a turn whose OVERALL state was still
# in-progress, and all 3 NOT on the identity line.
#
# Round 2 (shipped as commit cf6bc9d5) fixed round 1's defect by moving
# that phrase, plus a new "done/complete" leading-sentence pattern, to an
# IDENTITY-LINE-ONLY match. Its own 80-item precision/recall samples found
# 0 false positives and were reported as the closing measurement - but
# both samples were STILL drawn from the round-1 UNFILTERED corpus.
#
# Round 3 (this version - Skeptic Major 1/2/3 on commit cf6bc9d5): that
# unfiltered corpus is ~48% turns this hook never evaluates -
# `enforce-turn-shape.py` is registered on `Stop` only, which fires for
# the main agent; subagent turns fire the unregistered `SubagentStop`
# event instead. Splitting the corpus by `isSidechain` (3,535 main-agent /
# 3,225 sidechain candidate final turns) and re-deriving every figure on
# the main-agent population alone: pre-fix (origin/main) flagged
# status-only 981 of 3,535 (not 1,231 of 6,744); round 2's fix (commit
# cf6bc9d5) recognised 103 of those 981 as completions (not 198/16.1%) -
# 103/981 = 10.5%.
#
# Independently hand-labelling all 103 (not a random sub-sample - the full
# newly-recognised main-agent set) found 4 genuine false positives (3.9%)
# and 7 borderline (the Running:-field shape above), none caught by round
# 2's identity-line restriction because the false-positive shape here is
# different: round 1's traps put the risky phrase in the BODY; these put a
# genuinely short, sentence-complete completion declaration ON the
# identity line, with the continuing-work signal appearing SEPARATELY,
# later in the body ("Security audit complete." ... "Skeptic is still
# running."). Position alone cannot distinguish this shape - hence
# `_has_continuing_work_signal` above.
#
# After applying all round-3 fixes (delete `status: DONE`/`DONE_WITH_
# CONCERNS`/`review complete` outright - 0 main-agent contribution each;
# drop the comma from `_LEADING_COMPLETION_RE`'s terminator class; gate
# every remaining pattern on `_has_continuing_work_signal`), re-running the
# full pipeline on the same 981-turn population: 90 are newly recognised as
# completions (9.2%), 891 remain correctly flagged status-only (90.8%). 13
# of round 2's 103 are correctly reverted back to flagged - the 4 confirmed
# false positives, the 7 Running:-field cases, and 2 further instances of
# the same `(?:is|are)\s+still\s+running` phrase caught along the way.
#
# Independently re-labelled this round-3 set of 90 (not sampled - all 90,
# same full-population discipline as round 2): 0 confirmed false
# positives. One residual is disclosed rather than chased: of the 13
# turns reverted to flagged, 1 was itself a genuine completion ("Other
# Claude Code sessions are still running the pre-refresh hooks in memory"
# - an aside about an UNRELATED session, not this turn's own dependency)
# over-suppressed by the same `(?:is|are)\s+still\s+running` phrase that
# correctly catches the 3 real false positives using that exact shape.
# Distinguishing "my own dependent work is still running" from "an
# unrelated process is running" requires semantic understanding this
# lexical guard does not have - not attempted here, matching the
# discipline already applied to the sub-heading gap below.
#
# Also re-checked (Skeptic Major 3): Confirmed by execution that a leading
# declaration followed by a body continuing-work signal, OR a relayed
# `Status: DONE` substring inside ongoing prose ("The engineer returned
# Status: DONE, spawning the Skeptic now."), no longer grants the warrant
# under this version - the former via `_has_continuing_work_signal`, the
# latter because the `status: DONE` sentinel is deleted outright.
#
# Known residual gap, PARTIALLY closed by DS-157 and DS-159 (see
# _has_body_completion_declaration below - those fixes suppress the
# ADVISORY status-only nag for a completion declared in the body's first
# paragraph (DS-157) or as the identity line's own trailing sentence
# (DS-159), but deliberately do NOT extend this WARRANT-granting regex's
# own domain past the identity line's first sentence; see that function's
# docstring for why): a completion declared under a markdown sub-heading
# (e.g. "## Done") several lines into the body, rather than in the first
# body paragraph or on the identity line, is still not recognised as a
# `completion` WARRANT - see
# `hooks/tests/fixtures/turn-shape-completion-corpus.json` case A9.
_LEADING_COMPLETION_RE = re.compile(
    r"\A\s*\*{0,2}"
    r"(?:"
    r"(?:[A-Za-z][\w'/-]*\s+){0,3}(?:is\s+|are\s+)?(?:done|complete|completed)"
    r"(?:\s*,?\s*(?:and\s+)?[a-z]+){0,2}"
    r"|(?:merged|shipped|deployed|pushed|landed)\b.{0,40}?"
    r"\b(?:live|deployed|merged|complete|completed|done|cleaned up)\b"
    r")\*{0,2}[.!:]",
    re.IGNORECASE,
)

# Best-effort "answer" warrant: a quoted fragment (>=8 chars inside the
# quote marks) anywhere in the message. Deliberately loose - this is the
# weakest of the four detectors by design (see module docstring). It
# cannot verify the quote actually echoes the operator's preceding
# message; it only recognizes the SHAPE of "I am answering by quoting
# something".
#
# The single-quote alternative is DELIBERATELY OMITTED (Skeptic Major 1):
# `'[^'\n]{8,}'` matches the text between any two apostrophes in ordinary
# English prose - "they're green, that's all", "I don't think we can't
# merge yet" both false-positive as a quoted "answer". A straight-quote
# pair heuristic is not a reliable single-quote detector on prose that
# routinely contains contractions and possessives, and this detector is
# explicitly licensed to be loose only in the "cannot verify an echo"
# sense - not in the sense of matching non-quote punctuation. Double
# quotes and a leading blockquote marker (">") remain, since neither is
# routinely produced by ordinary prose.
_QUOTED_FRAGMENT_RE = re.compile(r'"[^"\n]{8,}"|^>\s*\S.{6,}', re.MULTILINE)

# Start of a "## Operator decisions" item: a numbered ("1.", "2)") or
# bulleted ("-", "*", "+") line, allowing up to 3 leading spaces (DS-151:
# was column-0 anchored, which let an indented item escape recognition -
# CF-2's indented-item bypass) followed by whitespace then non-whitespace.
# Used by _decision_items (consumed by _decision_item_sprawl_flag; also
# consumed pre-DS-171 by the now-deleted _turn_charge).
_DECISION_ITEM_START_RE = re.compile(r"^ {0,3}(?:\d+[.)]|[-*+])\s+\S")


def _body_after_identity_line(text: str) -> list:
    """Return all lines AFTER the first non-blank (identity) line.

    Raw-line path, deliberately NOT fence-aware - DS-171: its former
    consumers (_status_only_flag, _forced_yield_flag) are both deleted;
    the sole live consumer today is _execution_prose_flag's sole-stoppage
    branch. See the module docstring's "Known implementation seam" note
    (DS-151 amendment A7) for why that branch stays on this raw-line path
    rather than _segment's fence-aware structure.
    """
    lines = text.splitlines()
    seen_identity = False
    body = []
    for line in lines:
        if not seen_identity:
            if line.strip():
                seen_identity = True
            continue
        body.append(line)
    return body


# ---------------------------------------------------------------------------
# Shared structural helpers (DS-151): single source of truth for fence and
# region structure, consumed by _classify_warrants and
# _decision_item_sprawl_flag; also consumed pre-DS-171 by the now-deleted
# _turn_charge.
# ---------------------------------------------------------------------------


def _segment(text: str) -> tuple:
    """(identity_line, [(line, is_fenced), ...]) for lines AFTER the
    identity line. Fenced = inside a MATCHED ``` pair, inclusive of both
    delimiters. An unmatched trailing opener is NOT fenced (fail closed).
    Single source of truth for fence structure - _regions, _decision_items,
    and _classify_warrants all consume this; none re-parses fence structure
    independently. DS-171: _turn_charge, a former consumer, is deleted."""
    lines = text.splitlines()
    idx = len(lines)
    identity_line = ""
    for i, line in enumerate(lines):
        if line.strip():
            identity_line = line
            idx = i + 1
            break
    body_lines = lines[idx:]

    fence_positions = [i for i, ln in enumerate(body_lines) if ln.strip().startswith("```")]
    matched = set()
    i = 0
    while i + 1 < len(fence_positions):
        open_i, close_i = fence_positions[i], fence_positions[i + 1]
        for k in range(open_i, close_i + 1):
            matched.add(k)
        i += 2

    return identity_line, [(ln, idx2 in matched) for idx2, ln in enumerate(body_lines)]


def _is_sole_waiting_line_turn(identity_line: str, body: list) -> bool:
    """True iff the turn IS one `Waiting:` line - `identity_line` itself
    matches `_WAITING_LINE_RE`, and `body` (the `_segment` tail) carries no
    other non-blank content. This is a property of the WHOLE TURN, not of
    `identity_line` alone: a turn whose first line happens to read like a
    `Waiting:` line but is followed by real content - a narrative aside, a
    `State:` slot line, or any other non-blank line - is NOT this shape,
    because it is no longer the sole content of the turn once something
    else follows it. Any non-blank line in `body` disqualifies the turn
    regardless of whether that line is fenced - an empty (or any) code
    fence following the `Waiting:` line still counts as "other content"
    here, deliberately: a `Waiting:` line trailed only by an empty fence
    is not itself a single unbounded `Waiting:` line, and this predicate
    does not change that turn's existing classification.

    Shared by both call sites that need to recognize this exact shape:
    `_classify_warrants`'s `stoppage` warrant (a sole `Waiting:` line has
    no body, so the ordinary `unfenced_lines` scan alone cannot see it),
    and `_execution_prose_flag`'s identity-line length check (a sole
    `Waiting:` line must stay length-UNBOUNDED, like every other
    `Waiting:` line - conductor-turn-format.md's own "remain deliberately
    UNBOUNDED in length"). A single shared predicate, rather than two
    separately-maintained copies of the same test, is what keeps the two
    sites from drifting to different definitions of "sole" over time.
    """
    return bool(_WAITING_LINE_RE.match(identity_line)) and not any(
        ln.strip() for ln, _is_fenced in body
    )


def _all_unfenced_lines(text: str) -> list:
    """Every UNFENCED line of the whole message, line 1 INCLUDED.

    Differs from `_body_after_identity_line` in exactly one way, and it is
    the point: that helper drops the first non-blank line because on an
    EXECUTION turn line 1 is the identity line. An ANSWER turn has no
    identity line (see content/references/conductor-turn-format.md
    §Answer turns: "no identity line, no status slots, no line cap"), so
    dropping line 1 there deletes real answer content.

    Consumers: `_status_only_flag`'s prose-recall suppressor, which
    runs on the zero-warrant leaf where the turn could be either shape and
    nothing may assume which, and `_stopped_lane_wait_flag`, which runs on
    every turn for the same reason. Deliberately NOT used by
    `_execution_prose_flag` - that function only ever runs on turns with an
    execution warrant, where line 1 IS the identity line and is separately
    length-checked; feeding it line 1 twice would double-count it.

    Fence handling reuses `_segment` rather than re-deriving it, keeping
    the single-parser discipline this module holds elsewhere (two
    independent fence parsers drifting apart is what produced the DS-151
    CF-2 convergence failure). `_segment` returns the identity line
    separately and never marks it fenced, which is correct: a ``` on line 1
    opens a fence, it is not itself inside one.
    """
    identity_line, body = _segment(text)
    return [identity_line] + [ln for ln, is_fenced in body if not is_fenced]


def _transcript_readable(transcript_path: str) -> bool:
    """True iff `transcript_path` names a file this process can open.

    Exists to separate two outcomes `_has_intervening_assistant_turn`
    deliberately collapses into its single `True` return: "the transcript
    says this turn follows a tool result or an earlier completed turn"
    (a real signal) and "the transcript could not be read at all" (no
    signal). `_status_only_flag` must fail OPEN on the second and only act
    on the first, so it tests readability separately first.

    Reads one byte rather than calling `os.path.exists`: existence is not
    readability (a permissions failure, a dangling symlink, or a directory
    at that path all pass an exists() check and then raise at open time).
    """
    if not transcript_path:
        return False
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            f.read(1)
        return True
    except Exception:
        return False


def _regions(body: list) -> tuple:
    """Split body at the first UNFENCED '## Operator decisions' heading.
    (status_lines, decisions_lines, heading_present). The heading line
    belongs to neither region."""
    for i, (line, is_fenced) in enumerate(body):
        if not is_fenced and _OPERATOR_DECISIONS_HEADING_RE.match(line):
            return body[:i], body[i + 1:], True
    return body, [], False


def _decision_items(decisions: list) -> tuple:
    """([(label, line_count), ...], non_item_line_count).

    An item starts at an unfenced non-blank line matching
    _DECISION_ITEM_START_RE; every subsequent non-blank line - fenced OR
    unfenced (DS-151 amendment A2: fenced content inside an item folds
    into that item's line count, it does not escape for free) - folds into
    it until the next unfenced item-start line. Non-blank lines BEFORE the
    first item start, and any when no item exists at all, are counted in
    non_item_line_count - never silently ignored (this is exactly the gap
    that produced the DS-151 CF-2 convergence failure).
    """
    items = []
    label = None
    count = 0
    non_item = 0
    for line, is_fenced in decisions:
        if not line.strip():
            continue
        if not is_fenced and _DECISION_ITEM_START_RE.match(line):
            if label is not None:
                items.append((label, count))
            label = line.strip()
            count = 1
        elif label is not None:
            count += 1
        else:
            non_item += 1
    if label is not None:
        items.append((label, count))
    return items, non_item


def _classify_warrants(text: str, answer_bonus: bool = False) -> dict:
    """Detection domain is the identity line plus UNFENCED body lines only
    (DS-151) - a warrant token inside a fence is an example being
    discussed, not a warrant. The identity line carries "[phase:
    complete]", so it MUST remain in the domain.

    answer_bonus (DS-155): OR'd into the `answer` warrant alongside
    _QUOTED_FRAGMENT_RE. Callers pass the result of
    _transcript_answer_bonus (True when the operator's most recent genuine
    message looks like a direct question) so a plain-prose reply to a
    direct question satisfies the warrant without needing a quoted
    fragment. Defaults to False so every existing single-argument call
    site is unaffected. DS-171: hooks/tests/test-turn-charge-model.py, a
    former such call site (via the now-deleted _turn_charge), is deleted
    along with the function it tested.

    The `stoppage` warrant additionally fires when `_is_sole_waiting_line_
    turn(identity_line, body)` is True - a turn whose ENTIRE text is one
    `Waiting: ...` line has no body at all, so the ordinary
    `unfenced_lines` scan below can never see it (`_segment` treats that
    sole line as the identity line). Scoped to that exact shape, not to
    "the identity line matches `_WAITING_LINE_RE`" in general: a turn
    whose first line reads like a `Waiting:` line but is followed by
    other non-blank content (a narrative aside, a `State:` slot line, or
    any other line) is unaffected by this disjunct and falls through to
    the plain `unfenced_lines` scan, exactly as it always has - see
    `_is_sole_waiting_line_turn`'s own docstring for why that scoping
    matters and what it shares with `_execution_prose_flag`.
    """
    identity_line, body = _segment(text)
    unfenced_lines = [ln for ln, is_fenced in body if not is_fenced]
    domain_text = identity_line + "\n" + "\n".join(unfenced_lines)
    completion_claimed = bool(_COMPLETION_RE.search(domain_text)) or bool(
        _LEADING_COMPLETION_RE.match(domain_text)
    )
    return {
        "decision": bool(_OPERATOR_DECISIONS_HEADING_RE.search(domain_text)),
        "stoppage": _is_sole_waiting_line_turn(identity_line, body)
        or any(_WAITING_LINE_RE.match(ln) for ln in unfenced_lines),
        # DS-156 round 3: a completion claim is vetoed outright when a
        # continuing-work signal is present anywhere in the same domain -
        # see _has_continuing_work_signal's docstring.
        "completion": completion_claimed and not _has_continuing_work_signal(domain_text),
        "answer": bool(_QUOTED_FRAGMENT_RE.search(domain_text)) or answer_bonus,
    }


# DS-158 (round 2 Skeptic Major, residual-false-positive fix): minimum
# unit count and average words-per-unit threshold used by
# _is_answer_shaped_prose / _execution_prose_flag to distinguish genuine
# explanatory prose (a developed, multi-sentence/multi-item paragraph or
# list) from narrative-creep noise (single terse status pings, or a
# sprawl of many short templated pings - see s5c-b in
# hooks/tests/test-enforce-turn-shape.py, which stays BLOCKING at ~4.75
# words/unit across 8 lines like "Also did thing 1."). The avg-words-
# per-unit threshold (8) is PER BLOCK, evaluated inside
# _is_answer_shaped_prose - this is load-bearing and unchanged by DS-159:
# a short templated status ping averages only a handful of words per
# unit even when there are many of them (narrative creep, fails on the
# average) - see s5c-b above. An unclosed fence's buffered content (s13)
# is 15 physical lines with no sentence-terminal punctuation at all; each
# becomes its own low-word-count unit (round 2: units are line-scoped,
# see below), so it fails on the AVERAGE, not the count - still
# correctly BLOCKING. The threshold is measured against the two DS-158
# false-positive reports named in the module docstring: the reported
# answer paragraphs run well over 8 words/unit, s5c-b's narrative body
# runs well under it. Not corpus-swept beyond those shapes; revisit if
# false positives recur on either side.
#
# DS-159 (measured false positive - see _is_answer_shaped_prose's
# docstring and _execution_prose_flag's DS-159 comment for the full
# rationale): the >=2 unit floor moved from a PER-BLOCK requirement to a
# WHOLE-TURN AGGREGATE, summed only across blocks that already clear the
# average-words check above. A single well-formed sentence sitting ALONE
# (the turn's only block) still fails this floor and BLOCKS - ds156-e's
# "One more thing worth mentioning here that is not a status slot." is
# unchanged, still the operator's founding narrative-creep complaint this
# hook exists to catch. What changed is a genuinely multi-paragraph
# answer where each paragraph happens to be one sentence: those
# paragraphs' unit counts now sum together instead of each needing to
# independently clear the floor.
_ANSWER_PROSE_MIN_SENTENCES = 2
_ANSWER_PROSE_AVG_WORDS_PER_SENTENCE = 8

# DS-158 round 2 (Skeptic-mandated residual-false-positive fix); round 3
# (Skeptic Major - the round-2 version of this regex REGRESSED three
# realistic shapes from DOWNGRADE to BLOCK: a sentence ending in "no.", a
# version number ("3.11."), and a plain count ("174."), because
# `(?<!\d)[.!](?!\d)\s+` suppressed the boundary after ANY digit-final
# token, not just inside a genuine decimal. A decimal point ("3.11") is
# already safe WITHOUT a digit lookbehind at all: `\s+` after the match
# already requires literal whitespace, and the internal dot in "3.11" is
# followed immediately by a digit, never whitespace, so it can never
# match this pattern regardless. The lookbehind was therefore not
# guarding decimals - it was suppressing every sentence-ending period
# that happens to follow a digit, which is exactly the regression. Fixed
# by dropping the digit lookarounds entirely, matching the Skeptic's
# "anchor the digit guard to a digit on BOTH sides" note: the `\s+`
# requirement already IS that both-sides anchor in practice, since a
# digit-then-digit decimal point is never followed by whitespace).
#
# The original _is_answer_shaped_prose reused _SENTENCE_BOUNDARY_RE,
# which splits on `.`/`!`/`:` - the trailing `:` alone made every
# colon-led clause ("What changed:", "Two things:") count as a spurious
# unit boundary, inflating the unit count and sinking the words-per-unit
# average below threshold on ordinary answer prose. This regex
# intentionally does NOT split on `:` at all - it was deliberately NOT the
# same regex `_identity_line_trailing_completion` used (that function had
# a different, narrower domain - the single-line identity line only - and
# had to keep matching `:` there). `_identity_line_trailing_completion`
# and its supporting regexes (`_TALLY_HEADER_RE`,
# `_BARE_TRAILING_COMPLETION_RE`, `_SENTENCE_BOUNDARY_RE`) were removed as
# dead code once their only consumer, `_has_body_completion_declaration`,
# was retired (DS-171) - this comment's comparison is kept for the
# `:`-splitting design rationale it documents, not as a live cross-reference.
_ANSWER_SENTENCE_SPLIT_RE = re.compile(r"[.!]\s+")

# Common abbreviations whose internal `.` must not be treated as a
# sentence boundary (measured false-positive cause, DS-158 round 2).
# "e.g." / "i.e." are the only two ever actually measured, and (round 4,
# Skeptic Minor) the only two retained. Round 3 already removed
# "no"/"st"/"fig"/"mr"/"mrs"/"dr" after "no." (a common English word, not
# an abbreviation) masked a genuine sentence-ending period and regressed
# a realistic answer shape from DOWNGRADE to BLOCK - but round 3's own
# comment claimed the remaining "etc"/"vs"/"approx" were safe because
# "none of them end an English sentence on their own (unlike 'no')".
# That claim was FALSE for "etc.", which routinely ends a sentence
# ("...lint, typecheck, tests, etc. Everything else was already green.")
# - measured (round 4) to reproduce the identical residual: the trailing
# period is masked, the sentence merges with the next one, the unit
# count drops below the floor, and the finding BLOCKS a genuine answer.
# "vs"/"approx" are removed with it on the same reasoning, since neither
# was ever independently measured either - narrowing to exactly the two
# tokens this module has actual evidence for.
_ANSWER_ABBREVIATION_RE = re.compile(r"\b(?:e\.g|i\.e)\.", re.IGNORECASE)


def _answer_prose_units(lines) -> list:
    """DS-158 round 2. Split a block's PHYSICAL lines into "units" for
    _is_answer_shaped_prose: a bullet/numbered list item (matching
    `_DECISION_ITEM_START_RE`'s shape, reused as-is rather than
    duplicated) is always exactly ONE unit regardless of terminal
    punctuation - the residual-false-positive measurement found ordinary
    bullet/numbered answers without trailing periods were previously
    collapsed into a single giant "sentence" and failed the multi-unit
    floor purely because list items don't end in `.`/`!`. A non-list line
    is split on `_ANSWER_SENTENCE_SPLIT_RE` (abbreviations masked first
    via `_ANSWER_ABBREVIATION_RE` so their internal `.` cannot count as a
    boundary); a line with no internal sentence boundary becomes exactly
    one unit. Line-scoped rather than whole-text-scoped so an unclosed
    fence's buffered "line_i = i" content (s13) still yields many
    low-word-count units instead of one long blob - see the
    `_ANSWER_PROSE_MIN_SENTENCES` docstring above.
    """
    units = []
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if _DECISION_ITEM_START_RE.match(raw_line) or _DECISION_ITEM_START_RE.match(line):
            units.append(line)
            continue
        masked = _ANSWER_ABBREVIATION_RE.sub(
            lambda m: m.group(0).replace(".", "\x00"), line
        )
        pieces = [p for p in _ANSWER_SENTENCE_SPLIT_RE.split(masked) if p.strip()]
        if not pieces:
            pieces = [masked]
        units.extend(p.replace("\x00", ".") for p in pieces)
    return units


def _is_answer_shaped_prose(lines) -> bool:
    """DS-158 (round 2: reworked to fix a measured residual
    false-positive rate - see `_answer_prose_units`). DS-159: checks the
    average-words-per-unit condition ONLY, scoped to ONE contiguous
    block - the min-unit floor is no longer evaluated here (see below).
    True iff the PHYSICAL LINES in `lines` (an iterable of raw
    block-line strings, NOT a single joined blob - see
    `_execution_prose_flag`'s per-block call site, round-2 Major 1 fix)
    average at least _ANSWER_PROSE_AVG_WORDS_PER_SENTENCE words per unit
    (see `_answer_prose_units`). Sole live consumer as of DS-171:

      - `_execution_prose_flag`'s general and sole-stoppage branches (the
        original, WARRANT-adjacent consumer): decides whether ONE
        contiguous block of unrecognized status-region lines is
        narrative-creep-shaped (a sprawl of short templated status pings
        averages only a handful of words per unit even when there are
        many of them, and still fails HERE regardless of how many other
        blocks the turn has) - see that function's docstring for how
        this combines with the whole-turn unit-count floor to produce
        the final ADVISORY/BLOCKING decision.

    DS-171: a second, now-deleted consumer, `_status_only_prose_is_
    explanatory` (an advisory-recall fix for the also-deleted
    `_status_only_flag`), used to reuse this SAME predicate against the
    WHOLE unsegmented body to decide whether a zero-warrant turn's body
    was a genuine, developed answer that the status-only nag should stay
    silent on. Both functions are gone along with the zero-warrant check
    itself; a prior, separately-rejected proposal to widen the `answer`
    WARRANT with this same predicate (it exempted 4 of 5 real
    narrative-creep turns that correctly BLOCK, when measured) remains
    rejected and is unaffected by either deletion.

    DS-159 (real false positive: a real multi-paragraph conductor
    answer, terse in this repo's own mandated style, routinely produces
    several genuinely single-sentence paragraphs - each its own
    contiguous block once separated by a blank line, per DS-158 round 3.
    Requiring >=2 units INSIDE EVERY INDIVIDUAL BLOCK meant one
    well-formed single-sentence paragraph anywhere in an otherwise
    excellent multi-paragraph answer blocked the WHOLE turn - reported
    live against DS-158 round 3/round 4 HEAD (see `ds159-a`/`ds159-b` in
    `hooks/tests/test-enforce-turn-shape.py` for the pinned shapes; no
    rate is asserted here - see that fixture section's own note on why).
    The average-words-per-unit condition
    stays PER BLOCK - it is the axis a narrative-creep sprawl launders
    through (many short pings), so weakening it per block would reopen
    exactly the hole DS-158 closed; only the min-unit floor moved to a
    whole-turn aggregate, in `_execution_prose_flag` itself, so a single
    isolated sentence (ds156-e's "One more thing worth mentioning here
    that is not a status slot.") sitting ALONE (its block is the only
    block in the turn) still fails the aggregate floor and BLOCKS - the
    floor only aggregates ACROSS blocks that already individually pass
    this average-words check; it does not accept a lone low-word-count
    filler unit riding beside good prose (that filler's own block would
    still need to clear the average on its own to contribute any units
    to the sum, and a distinct-block laundering sprawl still fails
    right here, per block, regardless of the aggregate).
    """
    if isinstance(lines, str):
        lines = lines.splitlines()
    units = _answer_prose_units(lines)
    if not units:
        return False
    total_words = sum(len(u.split()) for u in units)
    avg_words = total_words / len(units)
    return avg_words >= _ANSWER_PROSE_AVG_WORDS_PER_SENTENCE


def _execution_prose_flag(text: str, warrants: dict):
    """Return (finding string, is_blocking bool), or None. Implements
    content/references/conductor-turn-format.md §4's execution-turn
    structural rule. REPLACES _forced_yield_flag; it does not run
    alongside it - the sole-stoppage branch below is predicate-identical
    to the deleted _forced_yield_flag (same gate, same
    _body_after_identity_line domain, same _WAITING_LINE_RE, no length
    test on Waiting: lines) EXCEPT for the DS-158 widening documented on
    that branch below.

    Called ONLY for execution turns (answer warrant ABSENT, at least one
    of decision/stoppage/completion PRESENT) - see main()'s three-way
    classification gate; DS-171: a zero-warrant turn and an Answer turn
    both now hit a no-op branch instead (their former routes,
    _status_only_flag and _answer_relevance_flag respectively, are both
    deleted - see the module docstring's Purpose section).

    On BOTH branches below, the identity line at position 1 is checked
    for LENGTH ONLY, never shape, against STATUS_LINE_MAX_CHARS - the
    bound is a property of position 1 itself, not of which branch is
    running (a sole-stoppage turn cannot use its wider raw-line domain to
    smuggle an over-length line into position 1) - EXCEPT when
    _is_sole_waiting_line_turn holds, in which case this check does not
    run at all. Both length findings are always BLOCKING - DS-158's
    advisory downgrade applies only to the general branch's
    unrecognized-prose finding, never to a length violation.

    DS-158: this function's enforcement posture is no longer uniformly
    BLOCKING. Two false-positive reports (an operator report plus live
    evidence captured mid-fix) showed real conductor output - "here is my
    status and here is what I'm blocked on", and a genuine answer/
    explanation paragraph sitting beside well-formed status slot lines -
    tripping this check even though nothing was actually malformed.
      - Sole-stoppage branch: now additionally permits well-formed
        State:/Running:/Blocked: slot lines (see _STATUS_SLOT_LINE_RE),
        subject to the same STATUS_LINE_MAX_CHARS bound the general
        branch already applies to them. "Waiting: X" alongside "State: Y"
        is legitimate conductor output, not a shape violation.
      - General branch: an unrecognized (non-slot, non-Waiting:) line is
        still BLOCKING by default - this is the narrative-creep case
        s5c-b in hooks/tests/test-enforce-turn-shape.py exists to catch,
        and advisory-only enforcement of exactly this shape problem
        shipped three times (DS-122/DS-151/DS-155) without the prose ever
        going away (see the module docstring). It downgrades to ADVISORY
        only when EVERY CONTIGUOUS BLOCK of unrecognized content is
        itself answer-shaped prose per _is_answer_shaped_prose (DS-158
        round 2, Skeptic Major 1: classified PER contiguous block, never
        as one flattened union of the whole status region - a recognized
        slot/Waiting: line, a fence boundary, OR (DS-158 round 3, Skeptic
        Minor 2) a blank line breaks contiguity between blocks) - a real
        explanatory paragraph, not a stray label or a
        sprawl of short status pings. This closes a laundering bypass the
        original union-based version had: one developed paragraph
        anywhere in the region could otherwise downgrade an arbitrarily
        large, non-adjacent narrative-creep sprawl riding alongside it.

    DS-159: "EVERY CONTIGUOUS BLOCK is answer-shaped prose" above still
    means every block clears the average-words-per-unit condition
    (_is_answer_shaped_prose, unchanged) - but the minimum-unit-count
    condition is no longer evaluated per block. A real multi-paragraph
    conductor answer, in this repo's own mandated terse style, routinely
    produces several genuinely single-sentence, blank-line-separated
    paragraphs; requiring 2+ units INSIDE EVERY block meant one
    well-formed single-sentence paragraph anywhere in an otherwise
    excellent multi-paragraph answer blocked the WHOLE turn (reported
    live against DS-158 round 3/round 4 HEAD; see `ds159-a`/`ds159-b` in
    `hooks/tests/test-enforce-turn-shape.py` for the pinned shapes - no
    rate is asserted here). The unit-count floor is now a WHOLE-TURN AGGREGATE:
    sum the units of every block that already passed the average-words
    check, and require that sum to clear _ANSWER_PROSE_MIN_SENTENCES.
    This does not reopen DS-158 round 2's laundering bypass - a
    narrative-creep block still fails the average-words check right
    there, per block, and contributes zero units regardless of the
    aggregate; only genuinely answer-shaped blocks ever reach the sum.
    """
    identity_line, body = _segment(text)
    if _is_sole_waiting_line_turn(identity_line, body):
        # A turn that IS one `Waiting:` line stays length-UNBOUNDED, like
        # every other `Waiting:` line in this file: the sole-stoppage
        # branch below never length-checks a `Waiting:` line once it is
        # part of a body, and the general branch exempts `Waiting:` lines
        # from `STATUS_LINE_MAX_CHARS` by name (see
        # content/references/conductor-turn-format.md:73/:255, "remain
        # deliberately UNBOUNDED in length"). `_is_sole_waiting_line_turn`
        # is what scopes this to the turn-is-one-Waiting-line shape only -
        # a multi-line turn whose first line happens to read like a
        # `Waiting:` line but is followed by real body content is NOT this
        # shape and still hits the check below.
        pass
    elif len(identity_line) > STATUS_LINE_MAX_CHARS:
        # Markup-blindspot fix (real-corpus turn_0090/turn_0096): a long
        # identity line is not automatically narrative creep - it can be
        # genuine multi-sentence answer content that simply landed on the
        # first line with no line break (a formatting slip, not a shape
        # violation). Apply the SAME evidentiary standard the general/
        # sole-stoppage branches already use for a status-region block:
        # the identity line, treated as one block, must clear both the
        # average-words-per-unit discriminator AND the >=2-unit floor
        # before this downgrades from BLOCKING to ADVISORY. A genuine
        # run-on single "sentence" (no recognizable sentence boundary -
        # e.g. ds156-h's repeated-character stress fixture) still fails
        # the unit floor and stays BLOCKING, matching the module
        # docstring's "identity line ... checked for LENGTH ONLY" intent
        # for anything that is not demonstrably real prose.
        finding = (
            "execution turn: identity line is {} characters, over the "
            "{}-character limit"
        ).format(len(identity_line), STATUS_LINE_MAX_CHARS)
        if _is_answer_shaped_prose([identity_line]) and len(
            _answer_prose_units([identity_line])
        ) >= _ANSWER_PROSE_MIN_SENTENCES:
            return (
                finding + " - downgraded to advisory: identity line "
                "reads as answer-shaped prose, not narrative creep"
            ), False
        return finding, True

    stoppage_sole = warrants["stoppage"] and not (
        warrants["decision"] or warrants["completion"]
    )

    if stoppage_sole:
        # Sole-stoppage branch: every non-blank RAW line after the
        # identity line, fenced or not, must be a Waiting: line, a
        # well-formed State:/Running:/Blocked: status slot line (DS-158:
        # "here is my status and here is what I'm blocked on" is
        # legitimate conductor output), or a recognized markdown heading/
        # table row (see _MARKDOWN_HEADING_RE/_TABLE_ROW_RE above). Same
        # domain _forced_yield_flag inspected today via
        # _body_after_identity_line.
        #
        # Markup-blindspot fix (real-corpus turn_0093): unlike the
        # general branch, this branch previously had NO downgrade path at
        # all - any unrecognized line blocked unconditionally, even a
        # genuine multi-sentence explanatory paragraph following a
        # Waiting: line ("here is my status, here is what I'm blocked on,
        # and here is why"). Extended to the same contiguous-block +
        # answer-shaped-prose + whole-turn-aggregate-unit-floor mechanism
        # the general branch already uses (DS-158/DS-159), preserving the
        # same anti-laundering property: a narrative-creep block still
        # fails the average-words check right there, per block, and
        # contributes zero units regardless of the aggregate.
        blocks = []
        current_block = []

        def _break_block():
            if current_block:
                blocks.append(list(current_block))
                current_block.clear()

        for line in _body_after_identity_line(text):
            if not line.strip():
                _break_block()
                continue
            if _WAITING_LINE_RE.match(line):
                _break_block()
                continue
            stripped = line.strip()
            if _STATUS_SLOT_LINE_RE.match(line):
                if len(stripped) > STATUS_LINE_MAX_CHARS:
                    return (
                        "execution turn (sole-stoppage): status slot line "
                        "is {} characters, over the {}-character limit"
                    ).format(len(stripped), STATUS_LINE_MAX_CHARS), True
                _break_block()
                continue
            if _MARKDOWN_HEADING_RE.match(line) or _TABLE_ROW_RE.match(line):
                if len(stripped) > STATUS_LINE_MAX_CHARS:
                    return (
                        "execution turn (sole-stoppage): markdown heading/"
                        "table row is {} characters, over the "
                        "{}-character limit"
                    ).format(len(stripped), STATUS_LINE_MAX_CHARS), True
                _break_block()
                continue
            current_block.append(line)
        _break_block()

        if not blocks:
            return None

        finding = (
            "execution turn (sole-stoppage): line other than a "
            "Waiting: line or a State:/Running:/Blocked: slot line "
            "present after the identity line"
        )
        if all(_is_answer_shaped_prose(block) for block in blocks):
            total_units = sum(len(_answer_prose_units(block)) for block in blocks)
            if total_units >= _ANSWER_PROSE_MIN_SENTENCES:
                return (
                    finding + " - downgraded to advisory: content reads "
                    "as answer-shaped prose, not narrative creep"
                ), False
        return finding, True

    # General branch: decision and/or completion present, with or without
    # stoppage. Inspects only the unfenced lines of the fence-aware status
    # region. Waiting: lines are exempt from the length bound by design.
    #
    # DS-158 round 2 (Skeptic Major 1 - laundering bypass fix): unrecognized
    # lines are grouped into CONTIGUOUS blocks, not flattened into one
    # whole-region union. A recognized line (a Waiting: line, or a
    # well-formed status slot line), a fenced line, or (DS-158 round 3,
    # Skeptic Minor 2) a blank line BREAKS contiguity - it ends the
    # current block, since it is not itself part of the unrecognized
    # content, and a blank line is the canonical markdown block
    # separator. Each block is then classified INDEPENDENTLY on the
    # average-words-per-unit axis (see _is_answer_shaped_prose) - the
    # finding stays BLOCKING the moment any single block fails THAT
    # discriminator, closing the laundering bypass the flat-union version
    # had: a single developed paragraph ANYWHERE in the status region used
    # to downgrade an arbitrarily large, non-adjacent narrative-creep
    # sprawl riding alongside it, because the union's AVERAGE was computed
    # across both regardless of whether they were ever adjacent in the
    # actual turn. This matches content/references/conductor-turn-format.md's
    # spec text ("an unrecognized line, or CONTIGUOUS BLOCK of unrecognized
    # lines").
    #
    # DS-159 (measured false positive, see _is_answer_shaped_prose's own
    # docstring for the corpus figure): the minimum-unit-count floor
    # (_ANSWER_PROSE_MIN_SENTENCES) is evaluated as a WHOLE-TURN AGGREGATE
    # below, summed across every block that individually clears the
    # average-words check, rather than per block. A real multi-paragraph
    # answer routinely produces several single-sentence, blank-line-
    # separated paragraphs - each its own contiguous block - and requiring
    # 2+ units INSIDE EVERY block blocked the whole turn over one
    # well-formed single-sentence paragraph. Aggregating only ACROSS
    # blocks that already pass the average-words test does not reopen the
    # round-2 laundering bypass: a narrative-creep block still fails right
    # here, per block, on the average, and contributes zero units to the
    # sum regardless of the floor.
    status_lines, _decisions_lines, _heading_present = _regions(body)
    blocks = []
    current_block = []
    slot_labels = []
    for line, is_fenced in status_lines:
        if is_fenced:
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        if not line.strip():
            # DS-158 round 3 (Skeptic Minor 2): a blank line is the
            # canonical markdown block separator and must break
            # contiguity too, not just a recognized slot/Waiting: line or
            # a fence boundary - every prose statement of this rule
            # (module docstring, content/references/conductor-turn-format.md
            # §4/§9) already lists it that way. Free tightening: two
            # genuinely separate, blank-line-separated paragraphs still
            # each pass the discriminator independently when they are
            # each individually answer-shaped.
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        if _WAITING_LINE_RE.match(line):
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        stripped = line.strip()
        slot_match = _STATUS_SLOT_LINE_RE.match(line)
        if slot_match:
            if len(stripped) > STATUS_LINE_MAX_CHARS:
                return (
                    "execution turn: status slot line is {} characters, "
                    "over the {}-character limit"
                ).format(len(stripped), STATUS_LINE_MAX_CHARS), True
            slot_labels.append(slot_match.group(1).lower())
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        if _MARKDOWN_HEADING_RE.match(line) or _TABLE_ROW_RE.match(line):
            # Markup-blindspot fix (real-corpus turn_0267/turn_0314): a
            # markdown heading or table row is recognized structure, same
            # posture as a slot/Waiting: line - it breaks contiguity and
            # is skipped, never folded into a block's word/unit count.
            # Skeptic Major 1: length-bounded the SAME way a slot line
            # is, closing the gap where an arbitrarily long narrative
            # line prefixed "## " or wrapped in "| ... |" passed with no
            # block and no advisory - over STATUS_LINE_MAX_CHARS it is a
            # length violation and BLOCKS, exactly like an over-length
            # slot line does, rather than being silently recognized.
            # See _MARKDOWN_HEADING_RE/_TABLE_ROW_RE above for the
            # "can a creep author defeat this" analysis and its bound.
            if len(stripped) > STATUS_LINE_MAX_CHARS:
                return (
                    "execution turn: markdown heading/table row is {} "
                    "characters, over the {}-character limit"
                ).format(len(stripped), STATUS_LINE_MAX_CHARS), True
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        current_block.append(line)
    if current_block:
        blocks.append(current_block)

    # DS-ANSWERFIRST: SLOT_LINE_MAX_COUNT, the general branch's count axis.
    # Runs BEFORE the `if not blocks` early return, because a turn made
    # entirely of recognized slot lines produces no blocks at all - that is
    # exactly the shape this bound exists to catch, and returning None first
    # would make it unreachable. BLOCKING with no downgrade path: both
    # violations are pure counts over an already-recognized fixed label set,
    # with no prose content to be answer-shaped.
    if len(slot_labels) > SLOT_LINE_MAX_COUNT:
        return (
            "execution turn: {} status slot lines in the status region, "
            "over the {}-line limit"
        ).format(len(slot_labels), SLOT_LINE_MAX_COUNT), True
    duplicate_labels = sorted(
        {label for label in slot_labels if slot_labels.count(label) > 1}
    )
    if duplicate_labels:
        return (
            "execution turn: status slot label(s) {} appear on more than "
            "one line - each of State:/Running:/Blocked: is one line, "
            "omitted when empty"
        ).format(", ".join(duplicate_labels)), True

    if not blocks:
        return None

    finding = (
        "execution turn: unrecognized line in the status region "
        "(expected only State:/Running:/Blocked: slot lines or "
        "Waiting: lines)"
    )
    if all(_is_answer_shaped_prose(block) for block in blocks):
        total_units = sum(len(_answer_prose_units(block)) for block in blocks)
        if total_units >= _ANSWER_PROSE_MIN_SENTENCES:
            return (
                finding + " - downgraded to advisory (DS-159): content "
                "reads as answer-shaped prose, not narrative creep"
            ), False
    return finding, True


def _status_only_flag(text: str, transcript_path: str):
    """Return (finding string, is_blocking bool), or None (silent allow).

    Restored and BLOCKING (DS-ANSWERFIRST). DS-171 deleted this check on
    two premises: that its ADVISORY posture was the defect, and that the
    always-injected `dinostack` Claude Code output style was a live
    substitute for it. The first premise held; the second did not -
    `.claude/install.sh` installs that output style but never writes
    `outputStyle` to `~/.claude/settings.json`, so an unselected style
    carries nothing on any harness. The rule ran NOWHERE between DS-171
    and this restoration. The always-loaded carrier is now the kernel
    paragraph in `content/sections/02-delegation.md` (all six harnesses);
    this check is the structural residual of it, mechanized here.

    Implements content/references/conductor-turn-format.md's Rule B (§2)
    for the zero-warrant leaf: a turn carrying none of the four warrants
    should not have been written at all - the canonical shape is §Worked
    non-example - the silent continue.

    Returns None unless ALL THREE hold. Both suppressors are STRUCTURAL,
    not phrase lists - nothing here matches a curated preamble
    vocabulary, which is the Pillar 8 smell that keeps answer relevance,
    self-narrating candor, editorial addenda, and announced follow-on
    work deliberately unmechanized:

      1. Zero warrants. `main()`'s branch 2c is by construction the
         zero-warrant leaf, so the call site already guarantees this; it
         is re-derived here anyway so the function is honest when called
         standalone. The re-derivation passes NO answer bonus, which
         makes it strictly WEAKER than the call site's classification,
         not stronger: `answer_bonus` can only ever turn the `answer`
         warrant ON, so omitting it can only REMOVE that warrant, never
         add one. (An earlier version of this paragraph claimed the
         reverse - "can only ADD warrants, never remove one" - which is
         backwards.) The direction that matters is what a DISAGREEMENT
         does, and it is safe either way: on branch 2c every warrant is
         already False, so a weaker re-derivation cannot turn any of them
         True; and if this function is ever called from somewhere else on
         a turn that DID hold only the bonus-granted answer warrant, the
         re-derivation drops that warrant and the turn proceeds to
         suppressor 2 - which is a reply to an operator message, so
         suppressor 2 allows it. The guard is therefore not load-bearing
         for correctness on the live path; it is a standalone-honesty
         assertion.
      2. This turn is NOT the first assistant turn following a
         genuine operator message - i.e.
         `_has_intervening_assistant_turn(transcript_path, text)` is
         True, meaning a genuinely separate, earlier COMPLETED assistant
         turn sits between the operator's most recent real message and
         now. The turn therefore follows a tool result, a background
         task-notification, or the conductor's own prior turn: it is
         UNPROMPTED, which is what this rule is actually about.

         This replaced a `_looks_like_question` test, which asked the
         wrong question and produced two measured false positives:
           - An operator request is routinely IMPERATIVE, not
             interrogative - "summarize what you found.", "give me your
             read." A terse prose reply to either carries no `?`
             anywhere, so the predicate scored it unprompted and blocked
             a real answer.
           - `_looks_like_question` only credits a mid-text `?` in
             messages under `_SHORT_QUESTION_TEXT_MAX_CHARS` (300). The
             identical answer allowed at a 299-character operator message
             blocked at 301. Long operator messages carrying an embedded
             question are ordinary.
         Both were fixed by changing the PREDICATE rather than widening
         the heuristic. Grammatical mood and message length are
         properties of how the operator happened to phrase things;
         neither bears on whether the conductor was replying. Position in
         the conversation does, and it is structural: a zero-warrant turn
         that directly follows a genuine operator message is a reply to
         that operator whatever its mood, length, or vocabulary. Widening
         the question heuristic instead would have grown a phrase list one
         entry per reported shape - the exact Pillar 8 smell this check
         is otherwise careful to avoid.

         `_has_intervening_assistant_turn` is reused, not reimplemented:
         it is the same corpus-measured scanner
         `_transcript_answer_bonus` already uses (message.id-scoped
         tool_use attribution, five rounds of measured fixes), and
         `loop_guard.is_genuine_user_turn` is what makes the operator
         boundary trustworthy - it excludes `tool_result` lines (which
         Claude Code records as `type:"user"`), `isMeta` lines, and
         harness-injected background task-notifications, each of which
         would otherwise fake an operator message.

         Readability is tested SEPARATELY and FIRST, via
         `_transcript_readable`, because `_has_intervening_assistant_turn`
         collapses "no operator boundary found" and "could not read the
         file" into the same `True`. Only the former is a signal; the
         latter is fail-open.
      3. The message is not itself answer-shaped prose - the same
         `_is_answer_shaped_prose` average-words-per-unit discriminator
         plus `_ANSWER_PROSE_MIN_SENTENCES` unit floor that
         `_execution_prose_flag` applies at every one of its own call
         sites, here applied to the WHOLE unfenced message as a single
         block - the identity line INCLUDED, since an Answer turn has no
         identity line and `_segment` would otherwise eat its first
         sentence (see the call site's own comment for the measured
         false positive that forced this). The unit floor is
         load-bearing, not decorative: the §Worked non-example
         silent-continue turn's `State:` line is 8 words, which clears
         the average axis on its own. Requiring two units, and counting
         the terse identity line as the second, is what keeps that
         canonical shape blocking at ~6.5 words/unit.

    Fail-open, matching every other transcript-derived signal in this
    file: any exception, or an unavailable `_LOOP_GUARD`, returns None.
    A signal this check cannot compute must never manufacture a block.

    The finding is always BLOCKING. Advisory enforcement of exactly this
    rule shipped and was measured not to change conductor behavior
    (DS-171's own measurement: 985 advisory fires, no behavior change) -
    the correct reading of that measurement is that the posture was
    wrong, not that the check was.

    Named catch (docs/overview/vision.md Pillar 8, first half): the
    canonical status ping in
    content/references/conductor-turn-format.md's "Worked non-example -
    the silent continue" - "State: engineer returned unit 2, spawning
    skeptic now" - which passed every check in this hook between DS-171
    and DS-ANSWERFIRST. `turn_0001_dinostack.txt` in
    hooks/tests/fixtures/turn-shape-real-corpus-sample.json is the same
    shape caught in a real transcript.

    Retirement condition (Pillar 8, second half): this check retires when
    `.agentic/.enforcement-fires.jsonl` records ZERO blocks attributed to
    `_status_only_flag` across 60 consecutive days of active conductor
    sessions - i.e. the conductor has stopped emitting unprompted
    status-only turns and the mechanism has nothing left to catch. That is
    a measured condition, not an assumed one, and it is the same standard
    Pillar 8 requires before deleting any non-floor mechanism; a zero-fire
    reading over a period with no active sessions does not satisfy it. If
    the count is nonzero the check stays, however small the count is.
    """
    try:
        if any(_classify_warrants(text).values()):
            return None
        if _LOOP_GUARD is None:
            return None
        if not _transcript_readable(transcript_path):
            # Fail-open: the turn's position in the conversation is the
            # whole basis of suppressor 1, and an unreadable or absent
            # transcript makes it unknowable. Unknown is never "unprompted".
            # The live Stop payload always carries a readable
            # transcript_path, so in production this is a real read
            # failure, not a normal turn.
            return None
        if not _has_intervening_assistant_turn(transcript_path, text):
            # SUPPRESSOR 1 - the reply-to-operator predicate. False here
            # means no genuinely separate, earlier COMPLETED assistant turn
            # sits between the most recent genuine operator message and
            # now: this turn IS the first assistant turn after that
            # message, so it is structurally a reply to the operator.
            # Allow unconditionally.
            return None
        # Recall domain: the WHOLE message (line 1 included) minus every
        # line that is recognized STATUS VOCABULARY - a State:/Running:/
        # Blocked: slot line, a Waiting: line, a markdown heading, or a
        # table row. Two independent defects forced this shape, and each
        # rules out one of the two simpler alternatives:
        #   - Body-only (`_body_after_identity_line`) silently deletes line
        #     1. That is correct on an execution turn, where line 1 is the
        #     identity line, and WRONG on an Answer turn, which has no
        #     identity line - it deletes real answer content and shrinks a
        #     terse reply below the unit floor.
        #   - Whole-message-including-slot-lines lets a status ping launder
        #     through: one 13-word `State:` line beside a short identity
        #     line averages over the threshold and clears the floor at two
        #     units, so the canonical thing this check exists to catch
        #     would pass.
        # Excluding status vocabulary resolves both without asking whether
        # line 1 "looks like" an identity line. That question is exactly
        # the identity-line shape predicate DS-155 deleted after two
        # successive versions were falsified, and it is not reintroduced
        # here: this is a fixed-label whitelist over line CONTENT, the same
        # `_STATUS_SLOT_LINE_RE`/`_WAITING_LINE_RE` vocabulary
        # `_execution_prose_flag` already uses, never a test of a line's
        # POSITION or of whether it is "the identity line".
        recall_lines = [
            ln
            for ln in _all_unfenced_lines(text)
            if ln.strip()
            and not _STATUS_SLOT_LINE_RE.match(ln)
            and not _WAITING_LINE_RE.match(ln)
            and not _MARKDOWN_HEADING_RE.match(ln)
            and not _TABLE_ROW_RE.match(ln)
        ]
        if (
            _is_answer_shaped_prose(recall_lines)
            and len(_answer_prose_units(recall_lines)) >= _ANSWER_PROSE_MIN_SENTENCES
        ):
            return None
        return (
            "zero-warrant turn: none of the four warrants (decision, "
            "stoppage, completion, answer) is present - per Rule B this "
            "turn should not have been written at all; say nothing and "
            "keep working until a warrant fires",
            True,
        )
    except Exception:
        return None


def _decision_item_sprawl_flag(text: str):
    """Return a finding string, or None.

    Consumes the shared _segment/_regions/_decision_items helpers instead
    of re-slicing text[m.end():]. Item COUNT under "## Operator decisions"
    stays completely unbounded - content/sections/02-delegation.md forbids
    a numeric cap there. This checks per-ITEM SHAPE instead (folding in
    fenced content per amendment A2): each item must fit within
    ITEM_FREE_LINES (aliased MAX_LINES_PER_DECISION_ITEM) lines, matching
    the mandated "recommended action, one line of why, and the reversal
    offer" shape (content/references/conductor-turn-format.md:83). This
    is an independent axis from overall turn volume (the turn-charge
    volume check was retired in DS-171, see the module docstring's
    Purpose section - that rule now lives in the `dinostack` output
    style): a lone over-long item can violate per-item shape regardless
    of whole-turn length.
    """
    _, body = _segment(text)
    _, decisions_lines, heading_present = _regions(body)
    if not heading_present:
        return None

    items, _ = _decision_items(decisions_lines)
    for label, count in items:
        if count > MAX_LINES_PER_DECISION_ITEM:
            short_label = label if len(label) <= 60 else label[:57] + "..."
            return (
                "operator-decisions item sprawl: item '{label}' is {count} "
                "lines, budget is {budget} lines per item (recommended "
                "action, one line of why, and the reversal offer - item "
                "COUNT stays unbounded, only per-item shape is bounded)"
            ).format(label=short_label, count=count, budget=MAX_LINES_PER_DECISION_ITEM)
    return None


# ---------------------------------------------------------------------------
# Stopped-lane wait check
# ---------------------------------------------------------------------------

# bin/ds-lane's valid_name character set.
_LANE_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")
_LANE_SUBJECT_STRIP = "`'\"*_()[]{}<>,;:!?."
_LANE_STOPPED_STATUSES = ("blocked", "done")


def _lane_run_dir(cwd: str):
    """bin/ds-lane's run dir for `cwd`: DS_LANE_RUN_DIR when set, else
    <primary>/.agentic/lanes/run, <primary> being the primary checkout of
    the repo containing cwd (resolved through _REPO_ROOT and
    hooks/lib/git_worktree.py, no subprocess). None when unresolvable."""
    override = os.environ.get("DS_LANE_RUN_DIR")
    if override:
        return override
    if not cwd or _REPO_ROOT is None:
        return None
    git_worktree = _load_git_worktree()
    if git_worktree is None:
        return None
    diag = _REPO_ROOT.resolve_agentic_cwd_with_diagnostics(cwd)
    if not diag["found_git_ancestor"]:
        return None
    root = diag["root"]
    primary = git_worktree.resolve_worktree_primary_root(root)
    if primary is None:
        if not os.path.isdir(os.path.join(root, ".git")):
            return None
        primary = root
    return os.path.join(primary, ".agentic", "lanes", "run")


def _lane_status(run_dir: str, name: str):
    """The last `status=` value in run/<name>.meta (bin/ds-lane's meta_get
    reads the last match too), or None when the file is missing,
    unreadable, or carries no status."""
    status = None
    try:
        with open(os.path.join(run_dir, name + ".meta"), encoding="utf-8") as f:
            for line in f:
                key, sep, value = line.rstrip("\n").partition("=")
                if sep and key == "status":
                    status = value
    except Exception:
        return None
    return status


def _waiting_line_lane_subject(line: str):
    """The name a Waiting: line can be naming as a lane: its subject, the
    first word after `Waiting:` with quoting and punctuation stripped.
    None when that word is not a valid lane name."""
    words = line.split(":", 1)[1].split()
    if not words:
        return None
    subject = words[0].strip(_LANE_SUBJECT_STRIP)
    return subject if _LANE_NAME_RE.fullmatch(subject) else None


def _stopped_lane_wait_flag(text: str, cwd: str):
    """Return a BLOCKING finding string, or None.

    Fires when an unfenced `Waiting:` line names a ds-lane lane whose
    recorded meta status is `blocked` or `done`: such a lane will not
    progress on its own, so the wait never ends. Named catch and retirement
    condition: content/references/conductor-turn-format.md §Hook contract.

    Runs on every warrant class, independent of the three-way routing.
    A line names a lane only through its subject (see
    _waiting_line_lane_subject), matched
    case-sensitively against the run dir's listing - never by opening a
    path, which a case-insensitive filesystem would match loosely.
    Fail-open: any unresolvable run dir, missing or unreadable meta, or
    exception is a silent allow.
    """
    try:
        waiting = [ln for ln in _all_unfenced_lines(text) if _WAITING_LINE_RE.match(ln)]
        if not waiting:
            return None
        run_dir = _lane_run_dir(cwd)
        if not run_dir or not os.path.isdir(run_dir):
            return None
        lanes = {f[: -len(".meta")] for f in os.listdir(run_dir) if f.endswith(".meta")}
        stopped = {}
        for line in waiting:
            name = _waiting_line_lane_subject(line)
            if name is None or name in stopped or name not in lanes:
                continue
            status = _lane_status(run_dir, name)
            if status in _LANE_STOPPED_STATUSES:
                stopped[name] = status
        if not stopped:
            return None
        named = ", ".join("'{}' ({})".format(n, s) for n, s in stopped.items())
        first = next(iter(stopped))
        return (
            "stale lane wait: your Waiting: line names ds-lane lane {named}, "
            "and a blocked or done lane will not progress on its own. Check "
            "it with `ds-lane tail {first} 1`. Answer a blocked lane's "
            "question yourself and resume the lane, unless a stop condition "
            "in content/sections/02-delegation.md holds: then relay it to "
            "the operator as a decision. Take a done lane's result. Do not "
            "keep waiting on it."
        ).format(named=named, first=first)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Transcript fallback
# ---------------------------------------------------------------------------


def _resolve_assistant_content(obj: dict):
    """Return the raw `content` value for an assistant-role transcript
    line, or None if `obj` is not an assistant entry. Shared resolution
    step for _extract_assistant_text and _assistant_entry_has_tool_use
    (DS-155 round 3) - both need the SAME raw content value, just
    interpreted differently (concatenated text vs. presence of a
    tool_use block), so this is the single source of truth for "what is
    this entry's content" - mirrors the same discipline already applied
    to _segment/_regions/_decision_items."""
    if not isinstance(obj, dict):
        return None
    role = obj.get("role") or obj.get("type", "")
    if role != "assistant":
        return None
    content = obj.get("content")
    if content is None:
        msg = obj.get("message", {})
        if isinstance(msg, dict):
            content = msg.get("content")
    return content


def _extract_assistant_text(obj: dict) -> str:
    """Return the text of `obj` if it is an assistant transcript line, else
    "". Factored out of _last_assistant_text_from_transcript (DS-155) so
    other assistant-text scans do not re-implement the same shape parsing
    independently."""
    content = _resolve_assistant_content(obj)
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif isinstance(block, str):
                parts.append(block)
        # Joined with "\n", not " " (Skeptic Minor): a space-join collapses
        # a multi-block message onto a single line, so
        # _body_after_identity_line() sees an empty body and both the
        # status-only and forced-yield checks go silently inert on this
        # fallback path even though they fire correctly on the primary
        # last_assistant_message path for the same text. Under-flagging is
        # the safe failure direction (a missed finding here means no
        # advisory context or, on the sole-stoppage branch, no BLOCKING
        # decision either - see DS-156's two-posture split), but the
        # fallback should still mirror the primary path's line structure.
        return "\n".join(parts)
    return ""


def _assistant_entry_has_tool_use(obj: dict) -> bool:
    """True iff `obj` is an assistant transcript line whose content
    includes a tool_use block - i.e. this entry is inherently MID-TURN
    scaffolding: the assistant asked to call a tool, so THIS entry can
    never be the FINAL message of a completed Stop-triggered turn (Claude
    Code's Stop event cannot fire mid-tool-call).

    DS-155 round 4 corpus note: real Claude Code transcripts essentially
    NEVER put `text` and `tool_use` in the SAME entry's content array - a
    corpus measurement across 3,429 local transcript files / 169,745
    assistant entries found exactly 4 mixed `('text','tool_use', ...)`
    entries (0.002%) against 83,085 pure `('tool_use',)` entries and
    42,195 pure `('text',)` entries. The real "the model spoke, then
    called a tool" shape is a PURE-TEXT entry followed by a SEPARATE
    pure-`tool_use` entry (measured 30,027 times in the same corpus) -
    this function alone cannot detect that shape, since it only inspects
    ONE entry's own content. See _has_intervening_assistant_turn for how
    the two are combined: this function still catches the rare same-entry
    mixed case, and the caller separately tracks tool_use ACROSS entries
    to catch the common split-entry case.
    """
    content = _resolve_assistant_content(obj)
    if isinstance(content, list):
        return any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content)
    return False


def _assistant_message_id(obj: dict) -> str:
    """Return `obj["message"]["id"]` if present and non-empty, else None
    (DS-155 round 5).

    Every real Claude Code transcript entry carries this field, and
    entries that are physically split across multiple JSONL lines but
    belong to ONE logical assistant message share the SAME id - this is
    the actual delimiter for "these entries are the same message", not
    proximity in the transcript. Corpus-verified: of 5,480 real adjacent
    (pure-text entry, tool_use entry) pairs sampled, 5,479 (99.98%) share
    one message.id; the remaining 1 pair belongs to two DIFFERENT
    messages that merely happen to be adjacent - exactly the shape that
    defeated the round-4 purely-positional rule (a genuinely separate,
    already-completed turn immediately followed by a new turn that opens
    with a tool call was silently excused). Returns None (not an error) -
    the caller degrades to a positional fallback - when the field is
    absent, not a string, or empty; `obj` not being an assistant entry
    also returns None (obj.get("message") is then typically absent or
    lacks "id").
    """
    if not isinstance(obj, dict):
        return None
    msg = obj.get("message")
    if isinstance(msg, dict):
        mid = msg.get("id")
        if isinstance(mid, str) and mid:
            return mid
    return None


def _last_assistant_text_from_transcript(transcript_path: str) -> str:
    """Best-effort reverse scan for the most recent assistant message text.

    Fallback only - used when last_assistant_message is absent/empty from
    the Stop payload. Mirrors the two transcript shapes handled by
    enforce-no-abdication.py's _scan_transcript_tail, but this hook only
    needs the text (no tool-call tracking), so the scan is simpler: stop
    at the first assistant entry found while scanning in reverse.
    """
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception:
        return ""

    try:
        for raw in reversed(lines):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            text = _extract_assistant_text(obj)
            if text:
                return text
        return ""
    except Exception:
        return ""


# Cheap, best-effort "this looks like a direct question" signal used by
# _transcript_answer_bonus. A trailing '?' (allowing trailing whitespace/
# quote/paren punctuation) is the strongest reliable signal; a '?' anywhere
# in a SHORT message also counts (covers "quick question: what's the plan
# for X? thanks" where the '?' isn't the literal last character). Length-
# gated deliberately: an incidental '?' buried inside a long paste or diff
# is not evidence the whole message is a question, so it is NOT credited -
# under-crediting here just falls back to today's narrower behavior (no
# crash, no false grant), which is the required soft-fail direction.
_TRAILING_QUESTION_RE = re.compile(r"\?[\s'\")\]]*$")
_SHORT_QUESTION_TEXT_MAX_CHARS = 300


def _looks_like_question(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if _TRAILING_QUESTION_RE.search(stripped):
        return True
    return "?" in stripped and len(stripped) <= _SHORT_QUESTION_TEXT_MAX_CHARS


def _has_intervening_assistant_turn(transcript_path: str, current_text: str) -> bool:
    """True iff a genuinely SEPARATE, EARLIER completed assistant turn
    exists between the most recent genuine user message and now - i.e. the
    operator's question is STALE and must not grant the answer bonus.
    Closes the demonstrated repro: operator asks a question, then several
    later background-agent check-in turns pass (each its own COMPLETED
    assistant turn, none of them a reply to the question), and a later
    unrelated status-only or malformed-forced-yield turn was incorrectly
    going QUIET under the ORIGINAL question purely because it was still
    the most recent genuine user line in the transcript.

    History (each round measured against a local Claude Code transcript
    corpus - 900 files / ~1,623 completed-turn evaluation points, unless
    noted otherwise - not assumed from a hand-built fixture):
      - Round 2: introduced this check. Positionally "skip the first
        non-blank text entry, whatever it is" - two bugs, a false positive
        (ANY non-blank text entry counted as a boundary candidate, no
        exemption) and a false negative (the "first one" assumption breaks
        when the current turn's own entry is not yet on disk).
      - Round 3: fixed both round-2 bugs. The false-positive fix exempted
        an entry whose content mixes `text` AND `tool_use` in the SAME
        array, reasoning that shape is the common "narrate, then call a
        tool" pattern. MEASURED WRONG round 4: that same-entry shape
        occurs 4 times in 169,745 real assistant entries (0.002%) - dead
        code, protecting against a shape that essentially never happens.
        Round-3 correctness: 1,025 / 1,623 (63.2%).
      - Round 4: replaced the same-entry check with cross-entry positional
        tracking - a pure-text entry is transparent scaffolding when a
        tool_use entry was seen immediately before it (in time) during the
        reverse scan, consumed by AT MOST one preceding text entry. This
        matched the REAL shape (a pure-text entry followed by a SEPARATE
        tool_use entry, measured 30,027 times) and raised correctness to
        1,580 / 1,623 (97.4%). Still wrong on the remaining 43: pure
        POSITION cannot distinguish "this text precedes ITS OWN later tool
        call" from "this text is a genuinely separate, already-completed
        turn that HAPPENS to be followed by an unrelated turn's tool call"
        - both look identical by position alone. Demonstrated live: a
        completed turn immediately followed by new work opening with a
        tool call was silently excused as if it belonged to that new work.
      - Round 5 (current): every real transcript entry carries
        `message.id` (see _assistant_message_id), and entries that
        genuinely belong to the SAME logical assistant message share one.
        That is the real delimiter "position" was only ever a proxy for.
        Scope the tool_use exemption to a SHARED message.id instead of
        position. Corpus-verified: of 5,480 real adjacent (pure-text,
        tool_use) entry pairs, 5,479 (99.98%) share one message.id: the
        id-scoped rule keeps round 4's fix for the common case exact,
        while separately and correctly rejecting the 1-in-5,480 case where
        they do not. Correctness: 1,620 / 1,623 (99.8%).

    NAMED RESIDUAL (round 5, not rounded to zero): 3 of 1,623 evaluation
    points remain wrong, all in the same direction (expected stale=True,
    got False). All 3 share one shape: a pure-text entry and its own later
    tool_use entry share message.id, but a harness-injected/system
    bookkeeping line (a system-role entry, or a non-genuine `user`
    system-reminder) is interleaved BETWEEN them in the transcript. This
    id-set match does not require the two entries to be CONTIGUOUS, so it
    still (correctly, in the sense that they genuinely are one API
    response) treats them as one message and exempts the text entry. A
    stricter contiguity-tracking refinement is a POSSIBLE further fix
    (reset id-pending tracking on any interruption by a non-assistant,
    non-tool_result line) but is NOT implemented here - it was not the
    validated fix for this round, and the gap is disclosed rather than
    hidden.

    Reverse-scans the transcript. For each line, in order:
      1. A genuine user turn (loop_guard.is_genuine_user_turn) is the
         boundary - stop, no intervening turn found (False).
      2. Any assistant entry whose content includes a tool_use block is
         transparent (it can never be a completed turn's final message -
         Stop cannot fire mid-tool-call). If it carries a message.id, add
         that id to a PENDING set (ids are globally unique, so this set
         never needs an entry removed - a later same-id text entry is
         unambiguously the same message, not a positional coincidence).
         If it has NO message.id, set a positional fallback flag instead.
      3. An assistant entry with pure text and no tool_use of its own:
         - If its message.id is in the pending set: transparent mid-turn
           scaffolding (the SAME logical message narrated, then called a
           tool). The id stays in the set (safe - ids are unique).
         - Else, if it has NO message.id and the positional fallback flag
           is set: transparent (FALLBACK for transcripts that never carry
           message.id - reproduces round 4's own rule exactly for that
           class of input). Clear the flag (consumed once).
         - Else, if its text matches `current_text` AND the current-turn
           slot has not been consumed yet: treat it as THIS turn's own
           entry and skip it (consume the slot, once).
         - Otherwise: a genuinely different, earlier completed turn -
           stale (True).

    Fails CLOSED toward True (i.e. "stale, do not grant" - the narrower,
    safer direction) on any read/parse error, when loop_guard is
    unavailable, on an empty transcript_path, or when no genuine user
    boundary is found at all (the scan cannot positively confirm
    recency).
    """
    lg = _LOOP_GUARD
    if lg is None or not transcript_path:
        return True
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception:
        return True

    current_stripped = current_text.strip()

    try:
        consumed_current_turn_slot = False
        pending_message_ids = set()
        positional_pending = False
        for raw in reversed(lines):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            if lg.is_genuine_user_turn(obj):
                return False  # reached the boundary - no intervening turn
            if _assistant_entry_has_tool_use(obj):
                entry_id = _assistant_message_id(obj)
                if entry_id is not None:
                    # PRIMARY mechanism: track the tool_use's message.id.
                    # IDs are globally unique per assistant message, so
                    # adding to a set never needs to be "consumed" or reset
                    # - a later (older, in reverse scan) text entry sharing
                    # this exact id is unambiguously part of the SAME
                    # logical message, never a coincidence of position.
                    pending_message_ids.add(entry_id)
                else:
                    # FALLBACK: no message.id on this tool_use entry (a
                    # transcript shape that predates the id field, or a
                    # synthetic/hand-built payload). Degrade to the
                    # positional rule alone.
                    positional_pending = True
                continue  # tool_use entry - always mid-turn, never a boundary marker
            assistant_text = _extract_assistant_text(obj)
            if not assistant_text.strip():
                continue  # empty text, no tool_use - never a boundary marker
            # Pure text, no tool_use of its own.
            entry_id = _assistant_message_id(obj)
            if entry_id is not None and entry_id in pending_message_ids:
                # This text entry shares a message.id with a tool_use entry
                # already seen in this reverse scan - the SAME logical
                # assistant message narrated, then called a tool. Mid-turn
                # scaffolding, never a boundary marker.
                continue
            if entry_id is None and positional_pending:
                # FALLBACK: this text entry has no message.id, so identity
                # cannot be verified - fall back to the positional rule
                # (the most recently seen unconsumed tool_use, regardless
                # of id, explains AT MOST one preceding text entry). This
                # reproduces the prior (pre-message.id) behavior exactly
                # for any transcript shape that never carries message.id.
                positional_pending = False
                continue
            if not consumed_current_turn_slot and assistant_text.strip() == current_stripped:
                consumed_current_turn_slot = True
                continue
            return True  # a genuinely different, earlier completed turn
        return True  # no genuine user boundary found - cannot confirm recency
    except Exception:
        return True


def _transcript_answer_bonus(transcript_path: str, current_text: str) -> bool:
    """True iff the operator's most recent GENUINE message (per
    loop_guard.last_genuine_user_text - filters tool_result/meta/harness-
    injected lines) looks like a direct question, per _looks_like_question,
    AND that question is still the IMMEDIATELY preceding turn boundary
    with no intervening completed assistant turn since it was asked (per
    _has_intervening_assistant_turn, compared against `current_text` - the
    turn under evaluation) - a stale question grants nothing.

    Licenses a plain-prose reply to satisfy the `answer` warrant without
    needing _QUOTED_FRAGMENT_RE's narrow quoted-fragment/blockquote shape -
    the module docstring already calls that detector "the weakest of the
    four" and the ticket symptom (a substantive plain-prose answer flagged
    status-only) traces directly to it.

    Soft-fail, matching every other transcript-derived signal in this
    hook: any error (missing/unreadable transcript, no genuine turn found,
    loop_guard unavailable, stale question) returns False - i.e. today's
    narrower behavior. Never raises, never widens the warrant on an
    unconfirmed or stale signal.

    Known residual gap: loop_guard's harness-injected-text filter treats
    ANY text block containing a marker like "<system-reminder>" as
    non-genuine in its entirety (see loop_guard._extract_genuine_user_text)
    - if a live harness ever concatenates the operator's own typed
    question and an injected system-reminder into ONE text block (rather
    than as separate content blocks, which is the observed live shape),
    that whole turn would be invisible to this scan and the bonus would
    fall through to False on an actual question. That failure direction is
    safe (under-grant, never a fabricated grant) but is a real,
    unverified-against-every-harness-version gap, not a closed case.
    """
    if not transcript_path:
        return False
    lg = _LOOP_GUARD
    if lg is None:
        return False
    try:
        text = lg.last_genuine_user_text(transcript_path)
    except Exception:
        return False
    if not _looks_like_question(text):
        return False
    if _has_intervening_assistant_turn(transcript_path, current_text):
        return False
    return True


# ---------------------------------------------------------------------------
# Loop-guard loader (counter + user-message counting live in loop_guard.py)
# ---------------------------------------------------------------------------


def _load_loop_guard():
    """Best-effort dynamic import of the shared loop-guard module.

    Returns None when the module cannot be loaded (missing file, syntax
    error, snapshot copy drift). main() treats a None load as "exit 0
    silently when a cwd is present" (never emit an advisory without a loop
    bound) and as "fall through to legacy advisory behavior when no cwd is
    present" (synthetic payloads only). Loaded once at module scope; every
    invocation reuses the loaded module.
    """
    try:
        import importlib.util as _ilu

        here = os.path.dirname(os.path.abspath(__file__))
        mod_path = os.path.join(here, "lib", "loop_guard.py")
        spec = _ilu.spec_from_file_location("loop_guard", mod_path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


_LOOP_GUARD = _load_loop_guard()


def _load_repo_root():
    """Best-effort dynamic import of hooks/lib/repo_root.py (mirrors
    _load_loop_guard above). Returns None on any load failure - callers
    must skip the .agentic/ read/write rather than fall back to a raw cwd.
    """
    try:
        import importlib.util as _ilu

        here = os.path.dirname(os.path.abspath(__file__))
        mod_path = os.path.join(here, "lib", "repo_root.py")
        spec = _ilu.spec_from_file_location("repo_root", mod_path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


_REPO_ROOT = _load_repo_root()


def _load_git_worktree():
    """Best-effort dynamic import of hooks/lib/git_worktree.py (mirrors
    _load_repo_root above), called lazily by _lane_run_dir so only a turn
    with a `Waiting:` line pays for it. Returns None on any load failure;
    the stopped-lane wait check then fails open."""
    try:
        import importlib.util as _ilu

        here = os.path.dirname(os.path.abspath(__file__))
        mod_path = os.path.join(here, "lib", "git_worktree.py")
        spec = _ilu.spec_from_file_location("git_worktree", mod_path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None



# ---------------------------------------------------------------------------
# Fire-log integration
# ---------------------------------------------------------------------------


def _load_log_fire():
    """Best-effort dynamic import of the shared fire-logging helper.

    Falls back to a no-op when the sibling module cannot be loaded (missing
    file, syntax error, snapshot copy drift) - fire-logging is additive
    telemetry, never a hard dependency of this hook's advisory output.

    Called lazily from inside the finding-emission branch (never at module
    scope), mirroring enforce-tier.py's own _load_log_fire() - the
    overwhelming majority of invocations (every silent allow, and every
    kill-switched invocation) never read, compile, or exec this file at
    all.
    """
    try:
        import importlib.util as _ilu

        here = os.path.dirname(os.path.abspath(__file__))
        mod_path = os.path.join(here, "lib", "enforcement_log.py")
        spec = _ilu.spec_from_file_location("enforcement_log", mod_path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.log_fire
    except Exception:
        return lambda *a, **k: None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    try:
        # Kill-switch: operator escape hatch, checked first.
        if os.environ.get(KILL_SWITCH_ENV) == "1":
            sys.exit(0)

        try:
            data = json.load(sys.stdin)
        except Exception:
            sys.exit(0)

        if not isinstance(data, dict):
            sys.exit(0)

        # Layer 1 (primary re-entrancy guard): stop_hook_active is set by CC
        # when this Stop event itself was triggered by a prior Stop-hook
        # action. A re-invocation must never re-flag the same turn.
        if data.get("stop_hook_active") is True:
            sys.exit(0)

        # Cache-keepalive ping acknowledgement (hooks/cache-keepalive.py):
        # a block here would turn a one-request ping into two.
        ping_path = data.get("transcript_path")
        if (
            _LOOP_GUARD is not None
            and isinstance(ping_path, str)
            and ping_path
            and _LOOP_GUARD.is_ping_ack_turn(ping_path, data.get("last_assistant_message"))
        ):
            sys.exit(0)

        cwd = data.get("cwd", "")
        if not isinstance(cwd, str):
            cwd = ""

        # Resolve transcript_path once, up front (DS-155), so every
        # transcript-derived signal below (loop-guard counting, the
        # last-assistant-message fallback, the answer-warrant bonus) reads
        # the same normalized value instead of each re-deriving it locally
        # with its own type guard.
        transcript_path = data.get("transcript_path", "")
        if not isinstance(transcript_path, str):
            # A non-string value (e.g. a number) would reach open() in
            # loop_guard.count_user_messages, which Python treats as a raw
            # file descriptor - guard it here, mirroring the sibling hook.
            transcript_path = ""

        # Config toggle: DELIBERATELY INVERTED from enforce-no-abdication.py's
        # abdication_guard_enabled (which requires explicit True). This hook
        # defaults ON regardless of its now-BLOCKING _execution_prose_flag
        # posture (DS-156, §9) - only an explicit `false` disables it, a
        # deliberate operator decision, not a legacy carryover from an
        # advisory-only era. Absent/unreadable/malformed config.json is
        # treated as {} (i.e. stays ON), not as a disable signal.
        config = {}
        if cwd and _REPO_ROOT is not None:
            config_path = os.path.join(_REPO_ROOT.resolve_agentic_cwd(cwd), ".agentic", "config.json")
            try:
                with open(config_path, "r") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    config = loaded
            except Exception:
                config = {}
        if config.get("turn_shape_guard_enabled") is False:
            sys.exit(0)

        # Layer 2 (counter cap backstop for CC bug #54360): read the current
        # advisory count and the user-message count at the last advisory. If
        # a new genuine user message has arrived since, reset the counter
        # (genuine new turn). When count >= CONSECUTIVE_BLOCK_CAP, exit 0
        # silently - a blocked conductor gets at most CAP advisories before
        # this hook goes silent. The counter is only engaged when a cwd is
        # available to scope it; the CC Stop payload always carries cwd, so
        # the absent-cwd case is synthetic payloads only, where this hook
        # falls through to its legacy advisory-only behavior rather than
        # silently swallowing findings.
        lg = _LOOP_GUARD
        loop_guard_engaged = False
        current_user_msg_count = 0
        state = {"count": 0, "last_user_msg_count": 0}
        if cwd:
            if lg is None:
                # Loop-guard machinery unavailable - cannot bound an advisory.
                # Fail open (never emit an advisory without a loop bound).
                sys.exit(0)
            loop_guard_engaged = True
            if transcript_path:
                current_user_msg_count = lg.count_user_messages(transcript_path)

            state = lg.read_counter(cwd, COUNTER_FILENAME)
            # If the user has sent a new message since the last advisory,
            # reset.
            if current_user_msg_count > state["last_user_msg_count"]:
                lg.reset_counter(cwd, COUNTER_FILENAME, current_user_msg_count)
                state = {"count": 0, "last_user_msg_count": current_user_msg_count}

            if state["count"] >= CONSECUTIVE_BLOCK_CAP:
                # CAP reached - no more advisories this turn. Prevents the
                # re-invocation loop when stop_hook_active fails to propagate.
                sys.exit(0)

        # Resolve message text: prefer the pre-extracted field, fall back to
        # a transcript scan.
        msg_text = data.get("last_assistant_message", "")
        if not isinstance(msg_text, str):
            msg_text = ""

        if not msg_text.strip():
            if transcript_path:
                msg_text = _last_assistant_text_from_transcript(transcript_path)

        if not msg_text.strip():
            # No message text available - nothing to classify.
            sys.exit(0)

        # 1. Warrant classification (authoritative). answer_bonus is
        # computed from the transcript once, gated on recency
        # (_has_intervening_assistant_turn - a stale question grants
        # nothing, DS-155), and OR'd into the `answer` warrant so a
        # plain-prose reply to a direct operator question no longer needs
        # a quoted fragment - see _transcript_answer_bonus. (DS-155 round
        # 3: this hook no longer runs an identity-line check at all - see
        # the module docstring's "DS-155 round 3 history note".)
        answer_bonus = _transcript_answer_bonus(transcript_path, msg_text)
        warrants = _classify_warrants(msg_text, answer_bonus=answer_bonus)

        # DS-156 three-way, exhaustive, mutually-exclusive classification
        # (content/references/conductor-turn-format.md §9's "Classification
        # order" bullet). Answer always wins the shape question, regardless
        # of what else co-fires.
        is_answer_turn = warrants["answer"]
        is_execution_turn = not is_answer_turn and (
            warrants["decision"] or warrants["stoppage"] or warrants["completion"]
        )
        # is_zero_warrant_turn = not is_answer_turn and not is_execution_turn

        block_finding = None
        advisory_findings = []

        # DS-171: the explicit three-way structure is kept even though
        # branches (a) and (c) are now no-ops, because the three-way
        # split itself (content/references/conductor-turn-format.md §9's
        # "Classification order" bullet) is asserted as intentional
        # elsewhere in this file and in that reference doc - collapsing
        # it to a two-way if/else would silently drop that documented
        # invariant from the code even though it makes no behavioral
        # difference today.
        if is_answer_turn:
            # 2a. Answer-turn relevance check: RETIRED (DS-171) - no hook
            # check runs here any more; the relevance rule (opening
            # preamble / closing recap bans) is now carried by the
            # `dinostack` Claude Code output style. See the module
            # docstring's Purpose section.
            pass
        elif is_execution_turn:
            # 2b. Execution-turn structural shape check. This REPLACES the
            # deleted _forced_yield_flag. DS-158: no longer uniformly
            # BLOCKING - _execution_prose_flag now returns (finding,
            # is_blocking) so its general branch can downgrade a genuine
            # answer-shaped prose paragraph to advisory while keeping the
            # narrative-creep case BLOCKING (see that function's
            # docstring).
            prose_finding = _execution_prose_flag(msg_text, warrants)
            if prose_finding is not None:
                finding_text, finding_is_blocking = prose_finding
                if finding_is_blocking:
                    block_finding = finding_text
                else:
                    advisory_findings.append(finding_text)
        else:
            # 2c. Zero-warrant turn: status-only check, RESTORED and
            # BLOCKING (DS-ANSWERFIRST). DS-171 retired it on a premise
            # that failed - see _status_only_flag's own docstring. Same
            # (finding, is_blocking) return shape as branch 2b so the
            # emission plumbing below is shared, and the documented
            # three-way split (§9's classification-order bullet) is now
            # two live branches plus one deliberate no-op rather than
            # one live branch plus two.
            status_only_finding = _status_only_flag(msg_text, transcript_path)
            if status_only_finding is not None:
                finding_text, finding_is_blocking = status_only_finding
                if finding_is_blocking:
                    block_finding = finding_text
                else:
                    advisory_findings.append(finding_text)

        # 2d. Stopped-lane wait check (BLOCKING), independent of routing.
        # Joined onto any shape block so one re-invocation carries both.
        lane_finding = _stopped_lane_wait_flag(msg_text, cwd)
        if lane_finding is not None:
            block_finding = lane_finding if block_finding is None else lane_finding + "; " + block_finding

        # 3. Operator-decisions per-item sprawl check (DS-151, ADVISORY).
        # The turn-charge volume check that used to run alongside this
        # (DS-151, ADVISORY) was retired in DS-171 - see the module
        # docstring's Purpose section; the rule now lives in the
        # `dinostack` output style. Skipped when the execution-turn shape
        # check already blocked - a blocked turn gets one directive to
        # reshape, not an additional advisory pile-on.
        # _decision_item_sprawl_flag already returns None when no
        # '## Operator decisions' heading is present.
        if block_finding is None:
            decision_sprawl_finding = _decision_item_sprawl_flag(msg_text)
            if decision_sprawl_finding:
                advisory_findings.append(decision_sprawl_finding)

        if block_finding is None and not advisory_findings:
            # Clean turn - reset the shared counter (when engaged) and
            # silent allow, no telemetry.
            if loop_guard_engaged:
                lg.reset_counter(cwd, COUNTER_FILENAME, current_user_msg_count)
            sys.exit(0)

        # Only emit (block OR advisory) if the loop bound can be persisted.
        # When the counter is engaged, persist count+1 BEFORE emitting; if
        # persistence fails (unwritable .agentic/, full disk, etc.), exit 0
        # silently - a finding whose count cannot be recorded loses its
        # loop bound and can cause an unbounded re-invocation loop when
        # stop_hook_active also fails (CC bug #54360). All four checks
        # share ONE counter/cap (DS-156; DS-ANSWERFIRST restored
        # _status_only_flag) - this increment sits on the shared emission
        # path downstream of every branch, so a _status_only_flag block
        # charges it exactly as an _execution_prose_flag block does. A
        # block and an advisory are both "this
        # hook re-invoked the model" events from the loop guard's
        # perspective.
        if loop_guard_engaged:
            new_count = state["count"] + 1
            if not lg.write_counter(cwd, COUNTER_FILENAME, new_count, current_user_msg_count):
                sys.exit(0)

        if block_finding is not None:
            # BLOCKING (DS-156): the same {"decision": "block", "reason":
            # ...} shape hooks/enforce-no-abdication.py uses. Decision
            # print comes FIRST, unconditionally; telemetry is loaded and
            # called only after the decision has reached stdout, wrapped
            # in its own try/except so a raising log_fire can never
            # suppress or follow this decision.
            reason = "TURN-SHAPE: " + block_finding
            print(json.dumps({"decision": "block", "reason": reason}))
            try:
                _load_log_fire()(data, "enforce-turn-shape", "deny", block_finding)
            except Exception:
                pass
            sys.exit(0)

        reason = "; ".join(advisory_findings)
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "Stop",
                        "additionalContext": "TURN-SHAPE: " + reason,
                    }
                }
            )
        )
        try:
            _load_log_fire()(data, "enforce-turn-shape", "allow_advisory", reason)
        except Exception:
            pass
        sys.exit(0)

    except Exception:
        # Defense-in-depth: any unexpected error exits 0 and emits nothing
        # (fail-open). An unexpected exception must NEVER manufacture a
        # spurious {"decision": "block", ...} payload from
        # _execution_prose_flag - the process exit code was already 0 on
        # every other path (DS-156, §9), so this is unchanged from before;
        # what "fail-open" protects here is the BLOCKING payload, not the
        # exit code.
        sys.exit(0)


if __name__ == "__main__":
    main()
