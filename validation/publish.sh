#!/usr/bin/env bash
set -euo pipefail
umask 077
mode=${1:?publish or verify}
work=${DISK:?}
receipt="$work/handoff/receipt.json"
[[ ${RECEIPT_SHA:?validated receipt checksum required} =~ ^[0-9a-f]{64}$ ]]
test "$RECEIPT_SHA" = "$(sha256sum < "$receipt" | cut -d' ' -f1)"
test ! -e "$work/publication.json"
repo=ghcr.io/johanhartmangroupbioteam/breastsubtyper-online
tag=$(jq -er '.source.tag' "$receipt")
root=$(jq -er '.image.root_digest' "$receipt")
test "$root" = "${ROOT_DIGEST:?approved root digest required}"
platform=$(jq -er '.image.platform_digest' "$receipt")
config=$(jq -er '.image.config_digest' "$receipt")
[[ $tag =~ ^v1\.7\.1-435ddf764d23-[a-f0-9]{40}-r[1-9][0-9]*$ ]]
for d in "$root" "$platform" "$config"; do [[ $d =~ ^sha256:[a-f0-9]{64}$ ]]; done
ref="$repo:$tag"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
raw_digest() { skopeo inspect --raw "$@" | sha256sum | cut -d' ' -f1; }

if [[ $mode == publish ]]; then
    python3 validation/release-control.py transfer
    archive="oci-archive:$work/release.oci.tar"
    test "$root" = "sha256:$(raw_digest "$archive")"
    # Missing-tag confirmation is authenticated. An ambiguous registry response stops the job.
    python3 validation/release-control.py unused "$tag"
    printf '%s' "${GHCR_TOKEN:?}" | skopeo login --authfile "$scratch/auth.json" \
      --username "${GITHUB_ACTOR:?}" --password-stdin ghcr.io >/dev/null
    unset GHCR_TOKEN
    skopeo copy --all --preserve-digests --dest-authfile "$scratch/auth.json" \
      --digestfile "$scratch/written" "$archive" "docker://$ref"
    test "$(cat "$scratch/written")" = "$root"
    rm -- "$scratch/auth.json"
elif [[ $mode != verify ]]; then
    exit 64
fi

# Resolve the tag and digest with anonymous credentials. Pull the complete graph by digest.
test "$root" = "sha256:$(raw_digest --no-creds "docker://$ref")"
test "$root" = "sha256:$(raw_digest --no-creds "docker://$repo@$root")"
skopeo copy --all --preserve-digests --src-no-creds "docker://$repo@$root" "oci:$scratch/pulled:verified"
test "$root" = "sha256:$(raw_digest "oci:$scratch/pulled:verified")"
for d in "$platform" "$config"; do
    test "$d" = "sha256:$(sha256sum "$scratch/pulled/blobs/sha256/${d#sha256:}" | cut -d' ' -f1)"
done
test "$(jq -er '.config.digest' "$scratch/pulled/blobs/sha256/${platform#sha256:}")" = "$config"
test "$root" = "sha256:$(raw_digest --no-creds "docker://$ref")"
jq -n --slurpfile receipt "$receipt" --arg ref "$ref" --arg digest "$root" \
  '{serve_tag:$ref, registry_manifest_digest:$digest, anonymous_pull:true, image:$receipt[0].image, source:$receipt[0].source}' \
  > "$work/publication.json"
cat "$work/publication.json"
if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then
    printf 'Verified Serve tag: \x60%s\x60\n\nVerified registry index: \x60%s@%s\x60\n' "$ref" "$repo" "$root" >> "$GITHUB_STEP_SUMMARY"
fi
