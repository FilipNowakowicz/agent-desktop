#!/usr/bin/env bash
# PreToolUse hook for Bash (Claude Code and Codex): before a `git commit` in
# this repository, run the ruff commands the PR Lint workflow runs and deny the
# commit with ruff's output if they fail. Ruff only; tests are not run here.
#
# Ruff checks the working tree, not the index, so it also sees changes that a
# `git add -A && git commit` has not staged yet when this runs.
#
# A failure of the hook itself (no jq, no uv, a timeout, another repository)
# lets the commit through: CI still runs the same checks.
set -uo pipefail

command -v jq >/dev/null || exit 0
input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null)
cwd=$(printf '%s' "$input" | jq -r '.cwd // empty' 2>/dev/null)
[[ -n $cmd ]] || exit 0

# Only a real `git ... commit` statement, not the words inside a message.
dequoted=$(printf '%s' "$cmd" | sed -E "s/\"[^\"]*\"//g; s/'[^']*'//g")
printf '%s' "$dequoted" | grep -Eq '(^|[;&|(])[[:space:]]*git([[:space:]]+-C[[:space:]]+[^[:space:]]+)*[[:space:]]+commit([[:space:]]|$)' || exit 0

# Where the commit happens: `git -C DIR`, else a leading `cd DIR &&`, else cwd.
dir=$(printf '%s' "$dequoted" | sed -nE 's/.*git[[:space:]]+-C[[:space:]]+([^[:space:]]+)[[:space:]].*commit.*/\1/p' | head -1)
[[ -n $dir ]] || dir=$(printf '%s' "$dequoted" | sed -nE 's/^[[:space:]]*cd[[:space:]]+([^[:space:];&|]+).*/\1/p' | head -1)
dir=${dir/#\~/$HOME}
cd "${cwd:-.}" 2>/dev/null || exit 0
cd "${dir:-.}" 2>/dev/null || exit 0
top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
cd "$top" || exit 0
# Only this repository (or a worktree of it), which carries this hook.
[[ -f .claude/hooks/lint-before-commit.sh ]] || exit 0
command -v uv >/dev/null || exit 0

paths=(src scripts tests benchmarks)
out=$(
  timeout 60 uv run --quiet ruff check "${paths[@]}" 2>&1
  echo "ruff-check-exit=$?"
  timeout 60 uv run --quiet ruff format --check "${paths[@]}" 2>&1
  echo "ruff-format-exit=$?"
)
check_rc=$(sed -n 's/^ruff-check-exit=//p' <<<"$out")
format_rc=$(sed -n 's/^ruff-format-exit=//p' <<<"$out")
# Exit 1 is a lint finding; anything else (124 timeout, uv failure) is the
# hook's own problem and lets the commit through.
[[ $check_rc == 1 || $format_rc == 1 ]] || exit 0

body=$(grep -v '^ruff-\(check\|format\)-exit=' <<<"$out" | tail -n 40)
reason="Lint failed (the same ruff commands as the PR Lint workflow). Fix it, e.g. \`uv run ruff check --fix ${paths[*]}\` and \`uv run ruff format ${paths[*]}\`, then commit again:
$body"
jq -cn --arg r "$reason" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $r}}'
