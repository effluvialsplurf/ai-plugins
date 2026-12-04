#!/bin/sh
DATA_ROOT="${LEAN_RUNBOOK_DATA:-$HOME/.cache/lean-runbook}"

if [ -f "$DATA_ROOT/.active-index-v1" ] && [ -d "$DATA_ROOT/active-gates" ]; then
    has_gate=0
    for entry in "$DATA_ROOT/active-gates"/* "$DATA_ROOT/active-gates"/.[!.]* "$DATA_ROOT/active-gates"/..?*; do
        if [ -e "$entry" ]; then
            has_gate=1
            break
        fi
    done
    if [ "$has_gate" -eq 0 ]; then
        harness=""
        prev=""
        for arg in "$@"; do
            if [ "$prev" = "--harness" ]; then
                harness="$arg"
                prev=""
            else
                case "$arg" in
                    --harness) prev="--harness" ;;
                    --harness=*) harness="${arg#--harness=}" ;;
                esac
            fi
        done
        if [ "$harness" = "antigravity" ]; then
            printf '{"decision": "allow"}\n'
        fi
        exit 0
    fi
fi

case "$0" in
    */*) SCRIPT_DIR="${0%/*}" ;;
    *) SCRIPT_DIR="." ;;
esac
exec python3 "$SCRIPT_DIR/runbook.py" hook pre-tool-use "$@"
