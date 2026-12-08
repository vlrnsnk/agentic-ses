#!/usr/bin/env bash
# block_dangerous.sh - Blocks dangerous commands from being executed

# Read all stdin
stdin=$(cat)

# Extract tool_input.command using python3 (NOT jq)
command=$(python3 -c 'import sys,json; print(json.load(sys.stdin).get("tool_input",{}).get("command",""))' <<< "$stdin")

# Check for dangerous patterns
if echo "$command" | grep -E -q 'rm -rf|git push.*--force|git push.*-f( |$)|cat .*\.env|curl.*\|.*(sh|bash)|sudo'; then
    echo "Blocked dangerous command: $command" >&2
    exit 2
fi

exit 0