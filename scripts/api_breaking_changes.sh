#!/usr/bin/env bash
# =============================================================================
# Fail when jasmin-core/react-core/schema.yml breaks the API of the newest
# release, the newest v* tag, or of a commit named as an argument: an endpoint
# or a response field removed, an enum narrowed, a request field made required.
# The browser tabs still open on an earlier frontend call the new backend after
# a deploy, so a change like that breaks them. Production also deploys commits
# between two releases, so a field added after the newest tag may already be in
# use: the arguments name the commit to check for that.
#
# oasdiff compares the two schemas. --flatten-allof merges each allOf first: the
# schema writes a nullable or read-only reference as an allOf with one entry, and
# a change inside an allOf is only a warning. A deliberate break goes into
# scripts/api_breaking_changes.ignore with its reason; the file's header says
# how. scripts/api_breaking_changes.levels takes rules out of the check
# altogether (one "<rule id> NONE" per line, no comments possible there):
#   response-property-max-length-increased
#     A longer response string breaks no client: the generated one doesn't
#     validate responses.
#
# The tag and the commits have to be in the local repository: the backend job in
# .github/workflows/ci.yml fetches them before it runs this script.
#
# Usage: scripts/api_breaking_changes.sh [<commit>...]
#        make api-breaking-changes      (compares with origin/main too)
# =============================================================================
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

schema=jasmin-core/react-core/schema.yml

tag=$(git for-each-ref --sort=-v:refname --count=1 --format='%(refname:short)' 'refs/tags/v*')
if [ -z "$tag" ]; then
  echo "api-breaking-changes: no v* tag in this repository; fetch the tags first" >&2
  exit 1
fi

failed=0
for revision in "$tag" "$@"; do
  echo "Comparing $schema with $revision"
  git show "$revision:$schema" \
    | docker run --rm -i -v "$PWD:/repo:ro" -w /repo \
        tufin/oasdiff:v1.46.0@sha256:67581554d27e2ea46d16723da327be473d4d5480541f57dabb91fee8a7ae06cf \
        breaking - "$schema" --flatten-allof --fail-on ERR \
        --err-ignore scripts/api_breaking_changes.ignore \
        --severity-levels scripts/api_breaking_changes.levels \
    || failed=1
done
exit "$failed"
