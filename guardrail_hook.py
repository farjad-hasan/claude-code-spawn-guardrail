#!/usr/bin/env python3
"""Claude Code PreToolUse hook — cap runaway sub-agent spawning.

Stops the "339 sub-agents from one prompt" failure mode (r/ClaudeAI, Jun 2026): the
default general-purpose agent has the Agent tool, so it can recursively fan out —
sub-agents spawning sub-agents, no per-session ceiling — enough to drain a MAX
5-hour quota in minutes (the incident: 339 spawns / ~12M tokens / 87% rate-limited).

This hook enforces a CUMULATIVE per-session cap on Agent spawns (plus an optional
token budget) and DENIES the spawn once the cap is hit, cutting the fan-out at the
root. Depth is not in the PreToolUse payload, but session_id is — so a per-session
count cap is the lever that actually bounds the blast radius (339 -> 5).

Install — copy this file, then add to .claude/settings.json (project or ~/.claude):

  {
    "hooks": {
      "PreToolUse": [
        { "matcher": "Agent|Task",
          "hooks": [ { "type": "command",
                       "command": "python3 ~/.claude/hooks/guardrail_hook.py",
                       "timeout": 5 } ] } ]
    }
  }

Tune via env (all optional):
  CC_MAX_SUBAGENTS    default 5      cumulative Agent spawns allowed per session
  CC_TOKEN_BUDGET     default 0      0 = off; else deny once session est. tokens exceed it
  CC_AGENT_TOKEN_EST  default 36000  per-spawn token estimate for the budget check
"""
import fcntl
import json
import os
import sys
import tempfile
from pathlib import Path

MAX_SUBAGENTS = int(os.environ.get("CC_MAX_SUBAGENTS", "5"))
TOKEN_BUDGET = int(os.environ.get("CC_TOKEN_BUDGET", "0"))
AGENT_TOKEN_EST = int(os.environ.get("CC_AGENT_TOKEN_EST", "36000"))
STATE_DIR = Path(tempfile.gettempdir()) / "cc-spawn-guardrail"


def allow():
    # exit 0 with no stdout JSON -> fall through to the normal permission flow
    sys.exit(0)


def deny(reason: str):
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    sys.exit(0)


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        allow()  # never break the user's session on a bad/empty payload — fail open

    # only governs sub-agent spawns ("Agent"; "Task" is the pre-2.1.63 alias)
    if payload.get("tool_name") not in ("Agent", "Task"):
        allow()

    session_id = payload.get("session_id") or "unknown-session"
    safe = "".join(c if (c.isalnum() or c in "-_") else "_" for c in session_id)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_file = STATE_DIR / f"{safe}.json"

    # read -> decide -> (write only if allowed), all under an exclusive lock
    # because concurrent spawns race on the same session counter.
    with open(state_file, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        raw = f.read().strip()
        try:
            state = json.loads(raw) if raw else {}
        except Exception:
            state = {}
        spawns = int(state.get("spawns", 0))
        tokens = int(state.get("tokens", 0))

        if spawns >= MAX_SUBAGENTS:
            deny(
                f"Sub-agent spawn limit reached ({MAX_SUBAGENTS}/session). "
                f"Blocks runaway recursive fan-out (the 339-agent / quota-drain failure mode). "
                f"Raise CC_MAX_SUBAGENTS, or run the work in separate sessions."
            )
        if TOKEN_BUDGET and tokens + AGENT_TOKEN_EST > TOKEN_BUDGET:
            deny(
                f"Session token budget reached (~{tokens:,}/{TOKEN_BUDGET:,}). "
                f"Spawn denied to protect your quota."
            )

        # allowed -> record this spawn, then fall through to normal permission flow
        f.seek(0)
        f.truncate()
        json.dump({"spawns": spawns + 1, "tokens": tokens + AGENT_TOKEN_EST}, f)
    allow()


if __name__ == "__main__":
    main()
