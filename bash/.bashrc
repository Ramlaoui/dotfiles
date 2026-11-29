#!/usr/bin/env bash

# Establish only the default XDG lookup when the caller has not supplied one.
_shell_config=${XDG_CONFIG_HOME:-${HOME:-.}/.config}/shell
[[ -r "$_shell_config/env" ]] && source -- "$_shell_config/env"
_shell_config=${XDG_CONFIG_HOME:-${HOME:-.}/.config}/shell

# Local host settings are explicit and optional.
[[ -r "${HOME:-.}/.bashrc.local" ]] && source -- "${HOME:-.}/.bashrc.local"

# Non-interactive shells still receive the shared environment above.
[[ $- != *i* ]] && return

# Load ble.sh early so it can wrap the readline-compatible settings below.
# Delay ble.sh in background tmux panes so restored layouts can start cheaply.
_lazyble_path=${XDG_DATA_HOME:-${HOME:-.}/.local/share}/blesh/ble.sh
if [[ -r $_lazyble_path ]] && { [[ -z ${TMUX_PANE-} ]] ||
    [[ $(tmux display -p -t "$TMUX_PANE" '#{pane_active}#{window_active}#{session_attached}' 2>/dev/null) == 11[1-9]* ]]; }; then
    source -- "$_lazyble_path" --attach=none
fi

# Shared aliases/functions are optional when only Bash is deployed.
[[ -r "$_shell_config/aliases" ]] && source -- "$_shell_config/aliases"
[[ -r "$_shell_config/functions" ]] && source -- "$_shell_config/functions"

# Bash-only additions remain in the Bash package.
_shell_bash_config=${XDG_CONFIG_HOME:-${HOME:-.}/.config}/bash
[[ -r "$_shell_bash_config/.bash_aliases" ]] && source -- "$_shell_bash_config/.bash_aliases"
[[ -r "$_shell_bash_config/.bash_functions" ]] && source -- "$_shell_bash_config/.bash_functions"

if command -v starship >/dev/null 2>&1; then
    eval "$(starship init bash)"
else
    PS1='\[\033[01;32m\]\u@\h\[\033[00m\]:\[\033[01;34m\]\w\[\033[00m\]\$ '
fi

HISTCONTROL=ignoredups
HISTSIZE=10000
HISTFILESIZE=20000
shopt -s histappend
shopt -s checkwinsize

if [[ -r /etc/bash_completion ]]; then
    source -- /etc/bash_completion
fi

if [[ -z ${BLE_VERSION-} ]] && command -v fzf >/dev/null 2>&1; then
    source <(fzf --bash)
fi

[[ ${BLE_VERSION-} || ! -r "${HOME:-.}/.fzf.bash" ]] || source -- "${HOME:-.}/.fzf.bash"
[[ ! -r "${HOME:-.}/.local/bin/env" ]] || source -- "${HOME:-.}/.local/bin/env"

_lazyble_setup() {
    if command -v fzf >/dev/null 2>&1; then
        ble-import -d integration/fzf-completion
        ble-import -d integration/fzf-key-bindings
    fi
    ble-bind -m vi_imap -f 'C-m' 'accept-line syntax'
    ble-bind -m vi_imap -f 'RET' 'accept-line syntax'
    ble-bind -m vi_imap -f 'C-j' 'accept-line syntax'
    ble-bind -m vi_nmap -f 'C-m' 'accept-line syntax'
    ble-bind -m vi_nmap -f 'RET' 'accept-line syntax'
    ble-bind -m vi_nmap -f 'C-j' 'accept-line syntax'
    ble-bind -m vi_imap -f 'C-c' discard-line
    ble-bind -m vi_nmap -f 'C-c' discard-line
    ble-attach
}

if [[ ${BLE_VERSION-} ]]; then
    _lazyble_setup
elif [[ -r $_lazyble_path ]]; then
    # Deferred: the first prompt is the shell starting; the second follows a command.
    # Runs at top level (not in a function) so ble.sh's globals stay global.
    _lazyble_prompts=0
    _lazyble_prompt='if ((++_lazyble_prompts == 2)); then source -- "$_lazyble_path" --attach=none && _lazyble_setup; fi'
    if (( BASH_VERSINFO[0] > 5 || (BASH_VERSINFO[0] == 5 && BASH_VERSINFO[1] >= 1) )); then
        PROMPT_COMMAND+=("$_lazyble_prompt")
    else
        PROMPT_COMMAND="${PROMPT_COMMAND:+$PROMPT_COMMAND$'\n'}$_lazyble_prompt"
    fi
    unset _lazyble_prompt
fi

unset _shell_config _shell_bash_config
