#!/usr/bin/env zsh

function _ccs_vscode_settings_path() {
    if [[ -z "${CCS_VSCODE_SETTINGS_PATH:-}" ]]; then
        print -u2 "CCS_VSCODE_SETTINGS_PATH must point to a private VS Code settings file"
        return 1
    fi

    local path="$CCS_VSCODE_SETTINGS_PATH"
    print -r -- "${path:A}"
}

function _ccs_refuse_git_path() {
    local candidate="$1"
    local probe_dir="${candidate:h}"
    local git_root

    while [[ ! -d "$probe_dir" && "$probe_dir" != / ]]; do
        probe_dir="${probe_dir:h}"
    done
    probe_dir="${probe_dir:A}"

    if git_root="$(git -C "$probe_dir" rev-parse --show-toplevel 2>/dev/null)"; then
        git_root="${git_root:A}"
        if [[ "$candidate" == "$git_root" || "$candidate" == "$git_root"/* ]]; then
            print -u2 "refusing settings path inside Git worktree: $candidate"
            return 1
        fi
    fi
}

function _ccs_use_vscode_claude_profile() (
    local profile="$1"
    local requested_path
    local settings_path
    local settings_dir
    local tmp_json
    local tmp_error
    local backup_path

    umask 077

    if [ -z "$profile" ]; then
        echo "usage: _ccs_use_vscode_claude_profile <profile>"
        return 1
    fi

    if ! command -v ccs >/dev/null 2>&1; then
        echo "ccs is required to export a Claude profile"
        return 1
    fi

    requested_path="${CCS_VSCODE_SETTINGS_PATH:a}"
    _ccs_refuse_git_path "$requested_path" || return 1

    if ! settings_path="$(_ccs_vscode_settings_path)"; then
        return 1
    fi
    _ccs_refuse_git_path "$settings_path" || return 1

    settings_dir="${settings_path:h}"
    mkdir -p -m 700 "$settings_dir"

    if [ ! -f "$settings_path" ]; then
        (umask 077; printf '{}\n' > "$settings_path")
    fi

    tmp_json="$(mktemp "${TMPDIR:-/tmp}/ccs-vscode.XXXXXX")"
    chmod 600 "$tmp_json"
    tmp_error="$(mktemp "${TMPDIR:-/tmp}/ccs-vscode-error.XXXXXX")"
    chmod 600 "$tmp_error"
    if ! ccs env "$profile" --format claude-extension --ide vscode >| "$tmp_json" 2> "$tmp_error"; then
        rm -f "$tmp_json" "$tmp_error"
        print -u2 "ccs profile export failed"
        return 1
    fi

    backup_path="${settings_path}.bak-$(date +%Y-%m-%dT%H-%M-%S)-$$"

    if ! python3 - "$settings_path" "$tmp_json" "$backup_path" <<'PY'
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile

settings_path = pathlib.Path(sys.argv[1])
snippet_path = pathlib.Path(sys.argv[2])
backup_path = pathlib.Path(sys.argv[3])

raw_snippet = snippet_path.read_text()
start = raw_snippet.find("{")
end = raw_snippet.rfind("}")
if start == -1 or end == -1 or end <= start:
    raise SystemExit("failed to parse CCS claude-extension output")

snippet = json.loads(raw_snippet[start:end + 1])
env_vars = snippet["claudeCode.environmentVariables"]
disable_prompt = snippet["claudeCode.disableLoginPrompt"]

settings = settings_path.read_text()
if not settings.strip():
    settings = "{}\n"

indent = "  "
env_value = json.dumps(env_vars, indent=2)
env_lines = env_value.splitlines()
env_block = indent + '"claudeCode.environmentVariables": ' + env_lines[0]
if len(env_lines) > 1:
    env_block += "\n" + "\n".join(indent + line for line in env_lines[1:])
env_block += ","

disable_block = (
    indent
    + '"claudeCode.disableLoginPrompt": '
    + ("true" if disable_prompt else "false")
    + ","
)

env_pattern = re.compile(
    r'(?ms)^[ \t]*"claudeCode\.environmentVariables"\s*:\s*\[(?:.*?)\][ \t]*,?'
)
disable_pattern = re.compile(
    r'(?m)^[ \t]*"claudeCode\.disableLoginPrompt"\s*:\s*(?:true|false)[ \t]*,?'
)

settings, _ = env_pattern.subn(env_block, settings, count=1)
settings, _ = disable_pattern.subn(disable_block, settings, count=1)

missing = []
if '"claudeCode.environmentVariables"' not in settings:
    missing.append(env_block)
if '"claudeCode.disableLoginPrompt"' not in settings:
    missing.append(disable_block)

if missing:
    close_idx = settings.rfind("}")
    if close_idx == -1:
        raise SystemExit("VS Code settings.json does not look valid enough to patch")

    before = settings[:close_idx].rstrip()
    after = settings[close_idx:]

    if before.endswith("{"):
        before += "\n"
    else:
        if not before.endswith(","):
            before += ","
        before += "\n"

    settings = before + "\n".join(missing) + "\n" + after

with backup_path.open("xb") as backup:
    with settings_path.open("rb") as source:
        shutil.copyfileobj(source, backup)
os.chmod(backup_path, 0o600)

fd, temporary_name = tempfile.mkstemp(
    prefix=f".{settings_path.name}.", dir=settings_path.parent
)
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as temporary:
        temporary.write(settings)
        temporary.flush()
        os.fsync(temporary.fileno())
    os.replace(temporary_name, settings_path)
except Exception:
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.unlink(temporary_name)
    except FileNotFoundError:
        pass
    raise
PY
    then
        rm -f "$tmp_json" "$tmp_error"
        return 1
    fi

    rm -f "$tmp_json" "$tmp_error"
    echo "VS Code Claude extension default set to CCS profile: $profile"
    echo "Settings file: $settings_path"
    echo "Backup: $backup_path"
    echo "Reload VS Code: Developer: Reload Window"
)

function use_vscode_claude_ghcp() {
    _ccs_use_vscode_claude_profile ghcp
}

function use_vscode_claude_codex() {
    _ccs_use_vscode_claude_profile codex
}

function use_vscode_claude_claude() {
    _ccs_use_vscode_claude_profile claude
}
