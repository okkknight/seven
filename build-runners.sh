#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p dist
for target in "${@:-linux/amd64}"; do
  os=${target%/*}; arch=${target#*/}; suffix=""; [[ "$os" != windows ]] || suffix=.exe
  (cd runner && CGO_ENABLED=0 GOOS="$os" GOARCH="$arch" go build -trimpath -o "../dist/runner-$os-$arch$suffix" .)
done
