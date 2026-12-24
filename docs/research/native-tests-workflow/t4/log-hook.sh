#!/bin/bash
# appends the event name and task subject to hooks.log; always exit 0 (observer only)
in=$(cat)
echo "$(date -u +%FT%TZ) $(echo "$in" | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d.get("hook_event_name"),repr(d.get("task_subject")))')" >> "$(dirname "$0")/hooks.log"
exit 0
