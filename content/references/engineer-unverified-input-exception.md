<!--
Purpose: The engineer's proceed-anyway exception to the unreadable-input hard
         stop, moved verbatim out of content/agents/engineer.md so a spawn
         whose brief carries no such operator directive does not load it.

Public API: Read-only reference, addressed by its `## Proceed-anyway exception`
            heading. The trigger, a short restatement, and the
            `Status: DONE_WITH_CONCERNS` floor stay inline in
            content/agents/engineer.md §Rules.

Upstream deps: content/references/subagent-protocol.md (`NEEDS_CONTEXT`
               resolution table).

Downstream consumers: content/agents/engineer.md.
-->

# Engineer unverified-input exception

## Proceed-anyway exception

- **If you proceed anyway despite an unverified input** - this should be rare given the hard-stop rule above. The re-spawn that resolves a prior `NEEDS_CONTEXT`/`BLOCKED` return (see `content/references/subagent-protocol.md`'s `NEEDS_CONTEXT` resolution table) delivers a NEW spawn brief to a fresh agent instance with no memory of the prior stop. That resolution table permits the conductor only to re-supply the missing context and re-spawn, or to escalate to the human when it cannot - it never authorizes a re-spawn instructing you to proceed with the gap still open, and this restriction holds whether or not a loop resolution table governs the originating spawn - regardless of which review loop, if any, that table applies to, an initial implementation spawn made outside every such loop is not exempt. This exception is therefore operative only when the follow-up brief's "proceed despite the gap" instruction traces to explicit human direction given after that escalation - not a conductor-composed workaround - and the brief itself explicitly quotes the operator's own directive verbatim, the same way it must quote the exact prior `NEEDS_CONTEXT`/`BLOCKED` return, and names the specific unreadable path. A brief that instead supplies the missing content is the normal resolution and does not invoke this exception - read the content like any other cited path. A brief authorizing inference without naming a specific prior stop and path never qualifies, no matter how it is worded, including in an initial cold spawn - that is the boilerplate case this exception excludes. When this applies: list every specific fact, value, or content you inferred rather than read, in your return summary; mark which parts of your output rest on an inference versus a verified read, do not blend the two silently; and report `Status: DONE_WITH_CONCERNS` at minimum - never `Status: DONE` - for any return carrying inferred content.
