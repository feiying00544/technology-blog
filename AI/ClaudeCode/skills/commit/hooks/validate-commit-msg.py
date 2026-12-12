"""PreToolUse hook for commit message validation.

Validates that git commit messages follow [Action][Module]Summary format
and prohibits Co-Authored-By trailers.

Reads hook input JSON from stdin, outputs decision JSON to stdout.

Usage in .claude/settings.local.json:
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python .claude/hooks/validate-commit-msg.py"
          }
        ]
      }
    ]
  }
}
"""
import sys
import json
import re


def main():
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        sys.exit(0)

    command = data.get("tool_input", {}).get("command", "")

    commit = re.search(
        r"(?:^|[;&|])\s*git\s+(?:-C\s+(?:'[^']*'|\"[^\"]*\"|[^\s]+)\s+)*commit(?:\s|$)",
        command,
    )
    if not commit:
        sys.exit(0)

    command = command[commit.start():]

    # Prohibit Co-Authored-By
    if "co-authored-by" in command.lower():
        deny("Co-Authored-By lines are prohibited in this project")

    msg = extract_message(command)
    if not msg:
        sys.exit(0)

    first_line = msg.strip().split("\n")[0].strip()
    pattern = r"^\[(Fix|Modify|Add|Remove)\]\[[A-Za-z,]+\].+"
    if not re.match(pattern, first_line):
        deny(
            "Commit message must match format: [Action][Module]Summary. "
            f"Valid actions: Fix, Modify, Add, Remove. Got: {first_line}"
        )

    sys.exit(0)


def extract_message(command):
    """Extract commit message from various quoting styles."""
    # heredoc: cat <<'EOF'\n...\nEOF
    heredoc_match = re.search(r"<<'EOF'\n(.+?)\nEOF", command, re.DOTALL)
    if heredoc_match:
        return heredoc_match.group(1).strip()

    # Handle direct -m and --message values without executing shell input.
    message = re.search(
        r"(?:^|\s)(?:--message(?:=|\s+)|-m(?:\s+|(?=\S)))(?:'([^']*)'|\"([^\"]*)\"|([^\s;&|]+))",
        command,
    )
    if message:
        return next((part for part in message.groups() if part is not None), None)

    return None


def deny(reason):
    """Print deny decision and exit."""
    result = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    print(json.dumps(result))
    sys.exit(0)


if __name__ == "__main__":
    main()
