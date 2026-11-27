#!/usr/bin/env bash
set -euo pipefail
umask 077
builder=bsr03-${GITHUB_RUN_ID}
docker buildx create --name "$builder" --driver docker-container --driver-opt image=moby/buildkit@sha256:baf6138eb8c37644800c7c913fba051e840ebb9ba13eaf92d92ef9a1712d0b4c >/dev/null
for variant in frozen deployment; do
  start=$SECONDS
  if ! docker buildx build --builder "$builder" --platform linux/amd64 --load --provenance=false --sbom=false --build-context "package_source=$PRIVATE/input" -t "bsr03:$variant" "$PRIVATE/$variant" >"$DISK/build.log" 2>&1; then
    python3 validation/linux-pilot/build_reason.py "$DISK/build.log"
    exit 1
  fi
  docker inspect --type=image -f "IMAGE $variant {{.Id}} {{.Size}} {{.Os}}/{{.Architecture}} seconds=$((SECONDS-start))" "bsr03:$variant"
done
