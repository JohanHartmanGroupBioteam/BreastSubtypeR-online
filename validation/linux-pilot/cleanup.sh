#!/usr/bin/env bash
set -euo pipefail
d="$RUNNER_TEMP/bsr03-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
test "$PRIVATE" = "/dev/shm/bsr03-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
for id in $(docker ps -aq --filter "label=bsr03.job=$GITHUB_RUN_ID"); do docker rm -fv "$id" >/dev/null; done
for im in bsr03:frozen bsr03:deployment; do
  if docker image inspect "$im" >/dev/null 2>&1; then docker image rm -f "$im" >/dev/null; fi
done
builder=bsr03-${GITHUB_RUN_ID}
if docker buildx inspect "$builder" >/dev/null 2>&1; then docker buildx rm "$builder" >/dev/null; fi
sudo -n rm -rf -- "$PRIVATE" "$d"
test ! -e "$PRIVATE" && test ! -e "$d"
test -z "$(docker ps -aq --filter "label=bsr03.job=$GITHUB_RUN_ID")"
test -z "$(docker image ls -q bsr03)"
test -z "$(docker volume ls -q --filter "name=buildx_buildkit_${builder}")"
echo "PASS verified private scratch, runner downloads, local images, containers and builder volume removed"
