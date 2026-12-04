#!/bin/sh
set -eu
cd "$(dirname "$0")"
export CONFIG="$PWD/config.json"
exec node node_modules/@professional-wiki/mediawiki-mcp-server/dist/index.js
