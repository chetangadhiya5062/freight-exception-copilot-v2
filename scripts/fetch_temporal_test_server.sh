#!/usr/bin/env bash
# Fetch the pinned Temporal time-skipping test server into .temporal/<version>/ (git-ignored).
# The sha256 is the asset digest GitHub shows on the sdk-java v1.40.0 release. Temporal publishes
# no separate checksum file, so it was copied on first look (trust on first use, ADR-037).
set -euo pipefail
VERSION="1.40.0"
SHA256="524465a96274831e004326f6e2f2a5f3ef9aaed72c2069cf16c1d64b8b1ec3ca"
ASSET="temporal-test-server_${VERSION}_linux_amd64.tar.gz"
URL="https://github.com/temporalio/sdk-java/releases/download/v${VERSION}/${ASSET}"
DIR="$(cd "$(dirname "$0")/.." && pwd)/.temporal/${VERSION}"
BIN="${DIR}/temporal-test-server"

check() { echo "${SHA256}  $1" | sha256sum --check --quiet -; }

if [ -x "${BIN}" ] && [ -f "${DIR}/${ASSET}" ] && check "${DIR}/${ASSET}"; then
  echo "temporal-test-server ${VERSION}: ready (${BIN})"
  exit 0
fi
mkdir -p "${DIR}"
curl -fsSL -o "${DIR}/${ASSET}" "${URL}"
check "${DIR}/${ASSET}" || { echo "sha256 mismatch for ${ASSET}" >&2; rm -f "${DIR}/${ASSET}"; exit 1; }
tar -xzf "${DIR}/${ASSET}" -C "${DIR}" --strip-components=1
chmod +x "${BIN}"
echo "temporal-test-server ${VERSION}: fetched (${BIN})"
