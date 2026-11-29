case $- in
    *i*) ;;
    *) return 0 ;;
esac
[ "${_liquid_ctl_hook_loaded-}" != 1 ] || return 0

_liquid_ctl_start() {
    _liquid_ctl_cmd=$1
    _liquid_ctl_started=${EPOCHSECONDS:-${EPOCHREALTIME%%.*}}
}

_liquid_ctl_prompt() {
    local previous_status=$? elapsed now
    _liquid_ctl_armed=0
    if [ -n "${_liquid_ctl_started-}" ] && [ -n "${_liquid_ctl_cmd-}" ]; then
        now=${EPOCHSECONDS:-${EPOCHREALTIME%%.*}}
        elapsed=$((now - _liquid_ctl_started))
        if [ "$elapsed" -ge 15 ]; then
            (liquid-ctl push term-task --title 'Terminal command finished' --subtitle "${elapsed}s" --ttl 12 >/dev/null 2>&1 &) </dev/null
        fi
    fi
    unset _liquid_ctl_cmd _liquid_ctl_started
    return "$previous_status"
}

if [ -n "${ZSH_VERSION-}" ]; then
    zmodload zsh/datetime 2>/dev/null || return 0
    autoload -Uz add-zsh-hook
    _liquid_ctl_prompt_zsh() { _liquid_ctl_prompt || :; }
    add-zsh-hook preexec _liquid_ctl_start
    add-zsh-hook precmd _liquid_ctl_prompt_zsh
elif [ -n "${BASH_VERSION-}" ] && [ -n "${EPOCHREALTIME-}" ]; then
    if [ "${__bp_imported-}" = defined ]; then
        declare -a 'preexec_functions+=(_liquid_ctl_start)' 'precmd_functions+=(_liquid_ctl_prompt)'
    elif [ -z "$(trap -p DEBUG)" ]; then
        _liquid_ctl_armed=0
        _liquid_ctl_arm() { local previous_status=$?; _liquid_ctl_armed=1; return "$previous_status"; }
        declare -a 'PROMPT_COMMAND=(_liquid_ctl_prompt "${PROMPT_COMMAND[@]}" _liquid_ctl_arm)'
        trap 'if [ "${_liquid_ctl_armed-}" = 1 ] && [ "${BASH_COMMAND}" != _liquid_ctl_prompt ]; then _liquid_ctl_armed=0; _liquid_ctl_start "$BASH_COMMAND"; fi' DEBUG
    fi
fi
_liquid_ctl_hook_loaded=1
