#!/usr/bin/env bash
set -euo pipefail
repo=ghcr.io/johanhartmangroupbioteam/breastsubtyper-online
ref="$repo:${TAG:?missing approved release tag}"
archive="oci-archive:${RUNNER_TEMP:?}/release.oci.tar"
auth=$(mktemp -d)
trap 'rm -rf -- "$auth"' EXIT
export REGISTRY_AUTH_FILE="$auth/auth.json"
printf '%s' "${GHCR_TOKEN:?}" | skopeo login --username "${GITHUB_ACTOR:?}" --password-stdin ghcr.io >/dev/null
unset GHCR_TOKEN
if skopeo inspect --raw "docker://$ref" >/dev/null 2>"$auth/check"; then
    echo 'Release tag already exists; refusing to overwrite it.' >&2
    exit 1
fi
# Authentication, network and policy errors must stop publication.
grep -Eiq 'manifest unknown|name unknown|MANIFEST_UNKNOWN|NAME_UNKNOWN' "$auth/check" || {
    cat "$auth/check" >&2
    exit 1
}
expected=$(jq -er '."containerimage.digest"' "$RUNNER_TEMP/build-metadata.json")
archive_digest="sha256:$(skopeo inspect --raw "$archive" | sha256sum | cut -d' ' -f1)"
test "$expected" = "$archive_digest"
skopeo copy --all --preserve-digests --digestfile "$auth/digest" "$archive" "docker://$ref"
remote_digest="sha256:$(skopeo inspect --raw "docker://$ref" | sha256sum | cut -d' ' -f1)"
test "$expected" = "$remote_digest"
test "$expected" = "$(cat "$auth/digest")"
printf 'Approved release: `%s`\n\nRegistry digest: `%s@%s`\n' "$ref" "$repo" "$remote_digest" >> "$GITHUB_STEP_SUMMARY"
