#!/usr/bin/env bash

set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
helper="$repo_root/zsh/.config/zsh/ccs_vscode_functions.zsh"
tmp_root=$(mktemp -d)
trap 'rm -rf "$tmp_root"' EXIT

worktree="$tmp_root/worktree"
private="$tmp_root/private"
mkdir -p "$worktree" "$private"
git -C "$worktree" init -q
git -C "$worktree" config user.name Test
git -C "$worktree" config user.email test@example.invalid
git -C "$worktree" config commit.gpgsign false

tracked="$worktree/settings.json"
printf '%s\n' '{"editor.fontSize": 12}' > "$tracked"
git -C "$worktree" add settings.json
git -C "$worktree" commit -qm tracked-settings

run_helper() {
    local settings_path="$1" marker="$2" output status
    if output=$(
        CCS_VSCODE_SETTINGS_PATH="$settings_path" \
        CCS_MARKER="$marker" \
        TMPPREFIX="$tmp_root/zsh-tmp." \
        zsh -f -c '
            ccs() {
                : > "$CCS_MARKER"
                print -r -- "prefix {\"claudeCode.environmentVariables\": [{\"name\": \"ANTHROPIC_API_KEY\", \"value\": \"dummy\"}], \"claudeCode.disableLoginPrompt\": true} suffix"
            }
            source "$1"
            use_vscode_claude_codex
        ' zsh "$helper" 2>&1
    ); then
        status=0
    else
        status=$?
    fi
    printf '%s\n' "$output"
    return "$status"
}

if output=$(
    unset CCS_VSCODE_SETTINGS_PATH
    CCS_MARKER="$tmp_root/missing-marker" TMPPREFIX="$tmp_root/zsh-tmp." \
        zsh -f -c '
            ccs() { : > "$CCS_MARKER"; }
            source "$1"
            use_vscode_claude_codex
        ' zsh "$helper" 2>&1
); then
    printf 'missing explicit path unexpectedly succeeded:\n%s\n' "$output" >&2
    exit 1
fi
[[ ! -e "$tmp_root/missing-marker" ]]

tracked_marker="$tmp_root/tracked-marker"
if output=$(run_helper "$tracked" "$tracked_marker"); then
    printf 'tracked settings path unexpectedly succeeded:\n%s\n' "$output" >&2
    exit 1
fi
[[ ! -e "$tracked_marker" ]]

symlink_path="$private/link-to-tracked.json"
ln -s "$tracked" "$symlink_path"
symlink_marker="$tmp_root/symlink-marker"
if output=$(run_helper "$symlink_path" "$symlink_marker"); then
    printf 'symlink to tracked settings unexpectedly succeeded:\n%s\n' "$output" >&2
    exit 1
fi
[[ ! -e "$symlink_marker" ]]

inside_symlink="$worktree/link-to-private.json"
ln -s "$private/through-worktree.json" "$inside_symlink"
inside_marker="$tmp_root/inside-marker"
if output=$(run_helper "$inside_symlink" "$inside_marker"); then
    printf 'symlink inside tracked worktree unexpectedly succeeded:\n%s\n' "$output" >&2
    exit 1
fi
[[ ! -e "$inside_marker" ]]

failure_settings="$private/failure.json"
if output=$(
    CCS_VSCODE_SETTINGS_PATH="$failure_settings" \
    TMPPREFIX="$tmp_root/zsh-tmp." \
        zsh -f -c '
            ccs() {
                print -u2 -- "secret-dummy-from-ccs"
                return 23
            }
            source "$1"
            use_vscode_claude_codex
        ' zsh "$helper" 2>&1
); then
    printf 'failing CCS export unexpectedly succeeded:\n%s\n' "$output" >&2
    exit 1
fi
[[ "$output" != *secret-dummy-from-ccs* ]]

private_settings="$private/settings.json"
private_marker="$tmp_root/private-marker"
output=$(run_helper "$private_settings" "$private_marker")
[[ -e "$private_marker" ]]
[[ "$output" != *dummy* ]]
grep -q 'claudeCode.environmentVariables' "$private_settings"
grep -q 'claudeCode.disableLoginPrompt' "$private_settings"
[[ "$(stat -c '%a' "$private_settings" 2>/dev/null || stat -f '%Lp' "$private_settings")" == 600 ]]
backup_path=$(sed -n 's/^Backup: //p' <<< "$output")
[[ -n "$backup_path" && -f "$backup_path" ]]
[[ "$(stat -c '%a' "$backup_path" 2>/dev/null || stat -f '%Lp' "$backup_path")" == 600 ]]
[[ -z "$(find "$private" -maxdepth 1 -name '.*.settings.json.*' -print -quit)" ]]

printf '%s\n' 'CCS VS Code helper smoke checks passed.'
