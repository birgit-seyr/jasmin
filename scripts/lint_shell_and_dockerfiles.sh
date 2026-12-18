#!/usr/bin/env bash
# =============================================================================
# Lint the shell scripts with shellcheck and the Dockerfiles with hadolint:
# the tracked ones, and the new ones git would add.
#
# The shellcheck run reports warnings and errors (--severity=warning). Where a check is
# wrong for one line, the line above it switches it off with the reason:
#   # shellcheck disable=SC2086  # <why the code is right>
# hadolint reads .hadolint.yaml; a rule wrong for one instruction is switched
# off the same way, above the instruction:
#   # hadolint ignore=DL3003  # <why the instruction is right>
#
# The gateway job in .github/workflows/ci.yml runs this script.
#
# Usage: scripts/lint_shell_and_dockerfiles.sh     (or: make lint-shell)
# =============================================================================
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

git ls-files -z --cached --others --exclude-standard '*.sh' \
  | xargs -0 docker run --rm -v "$PWD:/mnt:ro" -w /mnt \
      koalaman/shellcheck:v0.11.0@sha256:61862eba1fcf09a484ebcc6feea46f1782532571a34ed51fedf90dd25f925a8d \
      --severity=warning

git ls-files -z --cached --others --exclude-standard '*Dockerfile' \
  | xargs -0 docker run --rm -v "$PWD:/mnt:ro" -w /mnt \
      hadolint/hadolint:v2.14.0@sha256:27086352fd5e1907ea2b934eb1023f217c5ae087992eb59fde121dce9c9ff21e \
      hadolint
