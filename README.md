# claude-code-spawn-guardrail

A Claude Code `PreToolUse` hook that stops a single prompt from recursively spawning
**runaway sub-agents** and draining your usage quota.

## The problem

Claude Code's default general-purpose agent has the `Agent` tool — so it can spawn
sub-agents, and those sub-agents can spawn their own, recursively. A single research
prompt has been reported to fan out to **339 sub-agents in ~10 minutes**, exhausting a
MAX 5-hour usage window — with ~87% of those agents hitting rate limits and returning
nothing. There's no per-session ceiling on how many sub-agents one turn can create.

## What this does

A `PreToolUse` hook that enforces a **cumulative per-session cap** on sub-agent (`Agent`)
spawns, plus an optional token budget. Once the cap is hit, the next spawn is **denied** —
cutting the recursive fan-out at the root before it can run away.

```
Guardrail OFF:  1 prompt → Agent ×2 → ×9 → ×38 → … → 339 sub-agents · quota EXHAUSTED
Guardrail ON:   1 prompt → 5 Agents allowed → 6th spawn DENIED → fan-out stopped · quota intact
```

## Why a count cap, not a depth cap

The `PreToolUse` payload doesn't expose recursion depth — but it does carry `session_id`.
Capping the **total** number of sub-agent spawns per session is the lever that actually
bounds the blast radius (339 → 5), and it needs no transcript walking.

## Install

1. Copy the hook into your hooks dir:
   ```bash
   mkdir -p ~/.claude/hooks
   cp guardrail_hook.py ~/.claude/hooks/guardrail_hook.py
   ```
2. Register it in `.claude/settings.json` (project-level or `~/.claude/settings.json`) —
   see [`settings.example.json`](settings.example.json):
   ```json
   {
     "hooks": {
       "PreToolUse": [
         { "matcher": "Agent|Task",
           "hooks": [ { "type": "command",
                        "command": "python3 ~/.claude/hooks/guardrail_hook.py",
                        "timeout": 5 } ] } ]
     }
   }
   ```

That's it — no dependencies (Python 3 stdlib only).

## Configure (environment variables)

| Var | Default | Meaning |
|---|---|---|
| `CC_MAX_SUBAGENTS` | `5` | cumulative `Agent` spawns allowed per session |
| `CC_TOKEN_BUDGET` | `0` | `0` = off; otherwise deny once estimated session tokens exceed it |
| `CC_AGENT_TOKEN_EST` | `36000` | per-spawn token estimate used for the budget check |

## How it works

- Only governs the sub-agent spawn tool (`Agent`; `Task` is the pre-2.1.63 alias). Every
  other tool call passes straight through.
- Keeps a small per-`session_id` counter file under your system temp dir, guarded by an
  exclusive `flock` so concurrent spawns can't race the count.
- Denies via the documented contract:
  `{"hookSpecificOutput": {"permissionDecision": "deny", ...}}`.
- **Fail-open**: a malformed or empty payload never blocks your session.

## Limitations

- Caps **total spawns per session**, not true recursion depth (depth isn't in the hook
  payload). That's the point — total count is what bounds a runaway.
- The cap is per session; start a new session (or raise `CC_MAX_SUBAGENTS`) for genuinely
  large fan-out work.
- If Claude Code ships native spawn caps, this becomes redundant — which would be a good
  outcome.

## License

MIT — see [LICENSE](LICENSE).
