#!/bin/sh
# The Gamemaster's Update button: git pull --ff-only over local edits, then
# the build. Usage: gamemaster_update.sh GIT [COLCON]
# Local edits are put aside with git stash push -u, the pull is fast-forward
# only, and the edits come back with git stash pop. If an edit clashes with
# the new version, the new version wins for that file and the stash is kept.
git=$1
colcon=$2

stashed=
if [ -n "$("$git" status --porcelain)" ]; then
    echo "Local edits found: putting them aside (git stash gamemaster-update)."
    "$git" stash push -u -m gamemaster-update || {
        echo "UPDATE FAILED: could not stash the local edits."
        exit 1
    }
    stashed=1
fi

restore() {
    [ -n "$stashed" ] || return 0
    if "$git" stash pop; then
        echo "Local edits are back."
        return 0
    fi
    files=$("$git" diff --name-only --diff-filter=U)
    for file in $files; do
        "$git" checkout HEAD -- "$file"
    done
    echo "NOTE: your local edits clashed with the new version."
    if [ -n "$files" ]; then
        echo "Kept the new version of:"
        for file in $files; do echo "  $file"; done
    fi
    echo "Your edits are still in the stash 'gamemaster-update'."
    echo "See them with: git stash show -p; bring them back with: git stash pop"
}

if ! "$git" pull --ff-only; then
    echo "UPDATE FAILED: git pull --ff-only could not fast-forward."
    restore
    exit 1
fi
restore

if [ -n "$colcon" ]; then
    "$colcon" build --symlink-install || exit 1
fi
