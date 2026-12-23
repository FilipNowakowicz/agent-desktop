#!/bin/sh
# Check one behaviour of a desktop application in a private desktop, without a model.
#
#     sh check.sh PYTHON [OUTPUT]
#
# The application is IDLE, started with PYTHON. The behaviour: Replace All with direction
# Up and Wrap around off replaces every match above the cursor. Exits 0 if it does and 1
# if not. Screenshots go to OUTPUT. Needs agent-desktop, its runtime and jq.
set -eu

python=$1
output=${2:-app-check-output}
mkdir -p "$output"
work=$(mktemp -d)
session=
finish() {
    [ -z "$session" ] || agent-desktop destroy "$session" >/dev/null
    rm -r "$work"
}
trap finish EXIT

for n in 1 2 3 4 5 6 7 8; do
    echo "basket_$n = \"apple\""
done >"$work/fruit.py"

session=$(agent-desktop create | jq -r .session)
agent-desktop launch "$session" -- "$python" -m idlelib "$work/fruit.py" >/dev/null
agent-desktop wait "$session" --title fruit.py --stable-ms 500 --timeout 30 |
    jq -e .satisfied >/dev/null || { echo "The window did not open" >&2; exit 1; }

# Keys only: coordinates change with fonts and window sizes.
result=$(agent-desktop actions "$session" '[
  {"action": "key", "key": "ctrl+End"},
  {"action": "key", "key": "ctrl+r"},
  {"action": "wait", "title": "Replace Dialog", "stable_ms": 300},
  {"action": "type", "text": "apple\tpear\t\t\t\t"},
  {"action": "key", "key": "space"},
  {"action": "key", "key": "Tab"},
  {"action": "key", "key": "space"},
  {"action": "type", "text": "\t\t\t\t\t\t"},
  {"action": "screenshot"},
  {"action": "key", "key": "space"},
  {"action": "wait", "title": "Replace Dialog", "gone": true, "stable_ms": 300},
  {"action": "key", "key": "ctrl+s"},
  {"action": "wait", "stable_ms": 500}
]' --timeout 60 --screenshot)
echo "$result" >"$output/result.json"
n=0
echo "$result" | jq -r '.screenshots[]?.path, .screenshot.path // empty' | while read -r path; do
    n=$((n + 1))
    cp "$path" "$output/screen-$n.png"
done
echo "$result" | jq -e '.stopped == null' >/dev/null || {
    echo "The steps stopped early: $(echo "$result" | jq -c .stopped)" >&2
    exit 1
}

# The saved file is the evidence; the screenshots are for people.
replaced=$(grep -c pear "$work/fruit.py" || true)
echo "Replaced $replaced of 8"
[ "$replaced" = 8 ]
