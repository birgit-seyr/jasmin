#!/usr/bin/env bash
# =============================================================================
# Fail when jasmin-core/react-core/schema.yml breaks the API of the newest
# release, the newest v* tag: an endpoint or a response field removed, an enum
# narrowed, a request field made required. The browser tabs still open on the
# frontend of an earlier release call the new backend after a deploy, so a
# change like that breaks them.
#
# oasdiff compares the two schemas. A deliberate break goes into
# scripts/api_breaking_changes.ignore with its reason; the file's header says
# how. scripts/api_breaking_changes.levels takes rules out of the check
# altogether (one "<rule id> NONE" per line, no comments possible there):
#   response-property-max-length-increased
#     A longer response string breaks no client: the generated one doesn't
#     validate responses.
#
# The tag has to be in the local repository: the backend job in
# .github/workflows/ci.yml fetches it before it runs this script.
#
# Usage: scripts/api_breaking_changes.sh     (or: make api-breaking-changes)
# =============================================================================
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

schema=jasmin-core/react-core/schema.yml

tag=$(git for-each-ref --sort=-v:refname --count=1 --format='%(refname:short)' 'refs/tags/v*')
if [ -z "$tag" ]; then
  echo "api-breaking-changes: no v* tag in this repository; fetch the tags first" >&2
  exit 1
fi
echo "Comparing $schema with release $tag"

git show "$tag:$schema" \
  | docker run --rm -i -v "$PWD:/repo:ro" -w /repo \
      tufin/oasdiff:v1.46.0@sha256:67581554d27e2ea46d16723da327be473d4d5480541f57dabb91fee8a7ae06cf \
      breaking - "$schema" --fail-on ERR \
      --err-ignore scripts/api_breaking_changes.ignore \
      --severity-levels scripts/api_breaking_changes.levels
