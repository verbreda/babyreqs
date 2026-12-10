#!/usr/bin/env bash
# Publish the Markdown files in docs/wiki/ to the GitHub wiki.
#
# Usage:
#   scripts/publish_wiki.sh [message]
#
# Requirements:
#   - the wiki must already exist (create the first page once in the web UI at
#     https://github.com/verbreda/babyreqs/wiki, then this script can push)
#   - git credentials for https://github.com/verbreda/babyreqs.wiki.git
#
# The script never touches the main repository: it clones the wiki into a
# temporary directory, copies the pages and pushes the result.
set -euo pipefail

OWNER_REPO="${WIKI_REPO:-verbreda/babyreqs}"
WIKI_URL="${WIKI_URL:-https://github.com/${OWNER_REPO}.wiki.git}"
MESSAGE="${1:-Update wiki from docs/wiki}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE="${ROOT}/docs/wiki"

if [ ! -d "${SOURCE}" ]; then
    echo "error: ${SOURCE} does not exist" >&2
    exit 1
fi

WORKDIR="$(mktemp -d)"
trap 'rm -rf "${WORKDIR}"' EXIT

if ! git clone --quiet "${WIKI_URL}" "${WORKDIR}/wiki" 2>/dev/null; then
    cat >&2 <<EOF
error: could not clone ${WIKI_URL}

GitHub only creates the wiki repository after the first page is saved in the
web UI. Open
    https://github.com/${OWNER_REPO}/wiki
and click "Create the first page", save anything, then re-run this script.
EOF
    exit 1
fi

cp "${SOURCE}"/*.md "${WORKDIR}/wiki/"
if [ -d "${SOURCE}/images" ]; then
    mkdir -p "${WORKDIR}/wiki/images"
    cp "${SOURCE}"/images/* "${WORKDIR}/wiki/images/"
fi

cd "${WORKDIR}/wiki"
git add --all
if git diff --cached --quiet; then
    echo "wiki is already up to date"
    exit 0
fi

git -c user.name="${GIT_AUTHOR_NAME:-babyreqs bot}" \
    -c user.email="${GIT_AUTHOR_EMAIL:-noreply@github.com}" \
    commit --quiet -m "${MESSAGE}"
git push --quiet origin HEAD
echo "published wiki: https://github.com/${OWNER_REPO}/wiki"
