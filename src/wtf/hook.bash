# WTF integration for bash. Add this line to ~/.bashrc:
#
#     eval "$(wtf hook bash)"
#
# It remembers the last command that failed (command line, exit status, folder
# and time) for `wtf hook last`. It cannot see output, and records none.

__wtf_prompt() {
    local status=$? entry number started command
    # History entries look like "  501  1700000000 make build".
    entry=$(HISTTIMEFORMAT='%s ' builtin history 1)
    if [[ $entry =~ ^[[:space:]]*([0-9]+)[*]?[[:space:]]+([0-9]+)[[:space:]](.*)$ ]]; then
        number=${BASH_REMATCH[1]} started=${BASH_REMATCH[2]} command=${BASH_REMATCH[3]}
    else
        number=none
    fi
    # At the first prompt the newest entry is from an earlier session. An
    # unchanged number means nothing was run, as after pressing Enter.
    if [[ -n ${__wtf_seen-} && $number != "$__wtf_seen" ]]; then
        case $status in
            0 | 130) ;; # it succeeded, or the user pressed Ctrl-C
            *)
                # In the background, so that the prompt does not wait. The
                # command goes through stdin, where `ps` cannot show it.
                (printf '%s' "$command" |
                    command wtf hook record --status "$status" --started "$started" \
                        >/dev/null 2>&1 &)
                ;;
        esac
    fi
    __wtf_seen=$number
    return "$status" # for the rest of PROMPT_COMMAND and the prompt itself
}

if [[ ${PROMPT_COMMAND-} != *__wtf_prompt* ]]; then
    # First in line, because the exit status is only right at the start.
    PROMPT_COMMAND="__wtf_prompt${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
fi
