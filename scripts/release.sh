#!/usr/bin/env bash
# =============================================================================
# Cut a release: turn CHANGELOG.md's "Unreleased" section into a dated version,
# and HOST-CHANGES.md's too when it lists something, commit that, tag the
# commit and push both to origin.
#
# The tag is vYYYY.MM.DD (UTC date), with .2, .3, ... for a second or third
# release on the same day. A fork pulls from one tag to the next and reads the
# CHANGELOG sections in between; a host application reads HOST-CHANGES.md the
# same way. Deploying stays scripts/update.sh, which takes the pushed commit
# once its CI run is green.
#
# Refuses unless on main, with a clean tree, level with origin/main, with CI
# green for that commit, with the newest run of the E2E suite
# (.github/workflows/e2e.yml) on main green (both asked through the GitHub CLI,
# gh), and with something under "Unreleased".
#
# Usage: scripts/release.sh [--skip-e2e-check]     (or: make release)
#   --skip-e2e-check  release without asking about the E2E suite, with a
#                     warning: for a run that failed on something the release
#                     doesn't touch, or a fix that can't wait for its E2E
#                     run. SKIP_E2E_CHECK=1 in the environment does the same
#                     (SKIP_E2E_CHECK=1 make release).
# =============================================================================
set -euo pipefail

case "${SKIP_E2E_CHECK:-0}" in
  0) skip_e2e=0 ;;
  1) skip_e2e=1 ;;
  *)
    echo "release: SKIP_E2E_CHECK must be 1 (skip the E2E check) or unset, not '${SKIP_E2E_CHECK}'" >&2
    exit 2
    ;;
esac
while [ $# -gt 0 ]; do
  case "$1" in
    --skip-e2e-check)
      skip_e2e=1
      shift
      ;;
    *)
      echo "release: unknown argument '$1'" >&2
      exit 2
      ;;
  esac
done

cd "$(git rev-parse --show-toplevel)"

changelog=CHANGELOG.md
host_changes=HOST-CHANGES.md

# The lines between "## Unreleased" and the next "## " heading of a file.
unreleased_of() {
  awk '/^## Unreleased/ {inside=1; next} /^## / {inside=0} inside' "$1"
}

# A fresh, empty "Unreleased" above the section that becomes the release.
roll_into_release() {
  local file=$1 tmp
  tmp=$(mktemp)
  awk -v tag="$tag" '
    /^## Unreleased/ && !done { print; print ""; print "## " tag; done=1; next }
    { print }
  ' "$file" >"$tmp"
  # cat, not mv: mktemp's file is mode 600, and the file keeps its own mode.
  cat "$tmp" >"$file"
  rm "$tmp"
  git add "$file"
}

branch=$(git rev-parse --abbrev-ref HEAD)
if [ "$branch" != main ]; then
  echo "release: on '$branch', not main" >&2
  exit 1
fi
if [ -n "$(git status --porcelain)" ]; then
  echo "release: the working tree has uncommitted changes" >&2
  exit 1
fi
git fetch --quiet origin main --tags
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
  echo "release: main and origin/main differ; pull or push first (a release commit together with its tag)" >&2
  exit 1
fi

# The release is this commit's code, so its CI has to be green: as in
# scripts/update.sh, the newest run a push of it to main started decides.
head=$(git rev-parse HEAD)
if ! command -v gh >/dev/null 2>&1; then
  echo "release: needs the GitHub CLI (gh) to ask whether CI passed" >&2
  exit 1
fi
if ! run=$(gh run list --workflow ci.yml --commit "$head" --event push --limit 1 \
  --json status,conclusion,url --jq '.[] | "\(.status)/\(.conclusion) \(.url)"'); then
  echo "release: couldn't ask GitHub whether CI passed for ${head:0:7}" >&2
  exit 1
fi
read -r ci_state run_url <<<"${run:-none -}"
if [ "$ci_state" != completed/success ]; then
  echo "release: CI for ${head:0:7} isn't green (${ci_state}) ${run_url}" >&2
  echo "release: run this again once it is; a red run needs a fix pushed first" >&2
  exit 1
fi

# The E2E suite runs on every push to main and nightly, and its newest run there
# decides. HEAD is origin/main and its CI run above is green, so by now that is
# the run its push started, or a later nightly one of the same commit; a red
# run stops the release until a fix is in and a run (gh workflow run e2e.yml)
# is green.
if [ "$skip_e2e" = 1 ]; then
  echo "release: E2E check skipped; look at the newest run of e2e.yml before deploying" >&2
else
  if ! run=$(gh run list --workflow e2e.yml --branch main --limit 1 \
    --json status,conclusion,url --jq '.[] | "\(.status)/\(.conclusion) \(.url)"'); then
    echo "release: couldn't ask GitHub how the newest E2E run on main ended" >&2
    exit 1
  fi
  read -r e2e_state e2e_url <<<"${run:-none -}"
  if [ "$e2e_state" != completed/success ]; then
    echo "release: the newest E2E run on main isn't green (${e2e_state}) ${e2e_url}" >&2
    echo "release: run this again once one is; --skip-e2e-check releases anyway" >&2
    exit 1
  fi
fi

unreleased=$(unreleased_of "$changelog")
if [ -z "$(printf '%s' "$unreleased" | tr -d '[:space:]')" ]; then
  echo "release: nothing under '## Unreleased' in $changelog" >&2
  exit 1
fi

tag="v$(date -u +%Y.%m.%d)"
if git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
  n=2
  while git rev-parse -q --verify "refs/tags/$tag.$n" >/dev/null; do
    n=$((n + 1))
  done
  tag="$tag.$n"
fi

roll_into_release "$changelog"
# A release that gives the host application nothing to do adds no section, so
# every tag heading there means work.
if [ -n "$(unreleased_of "$host_changes" | tr -d '[:space:]')" ]; then
  roll_into_release "$host_changes"
fi

if ! git commit --quiet -m "release $tag"; then
  echo "release: the commit failed; undo the two documents and run this again:" >&2
  echo "           git restore --staged --worktree $changelog $host_changes" >&2
  exit 1
fi
if ! git tag -a "$tag" -m "$tag"; then
  echo "release: the tag failed; undo the release commit and run this again:" >&2
  echo "           git reset --keep HEAD~1" >&2
  exit 1
fi
# Atomic: a tag published without its commit on main would be a release that
# main doesn't contain.
if ! git push --quiet --atomic origin main "$tag"; then
  echo "release: the push failed; the release commit and the tag $tag are only on this machine" >&2
  echo "release: if the connection or the login failed, this finishes the release:" >&2
  echo "           git push --atomic origin main $tag" >&2
  echo "release: if origin/main has moved, undo both, pull and run this again:" >&2
  echo "           git tag -d $tag && git reset --keep HEAD~1 && git pull" >&2
  exit 1
fi

echo "Released $tag. scripts/update.sh on the server deploys it once CI on this commit is green."
