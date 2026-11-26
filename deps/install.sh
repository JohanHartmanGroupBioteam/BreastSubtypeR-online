#!/usr/bin/env bash
set -euo pipefail
spec=/opt/bsr/spec
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
mkdir -p "$R_LIBS" /opt/bsr/provenance
export MAKEFLAGS=-j2
Rscript --vanilla -e 'stopifnot(as.character(getRversion()) == "4.6.2")'

fetch() {
    local url=$1 digest=$2 destination=$3
    curl --fail --silent --show-error --location --retry 3 --connect-timeout 20 \
        --user-agent 'BreastSubtypeR deployment dependency audit' -o "$destination" "$url"
    printf '%s  %s\n' "$digest" "$destination" | sha256sum --check --status
}

# The lock is ordered by Depends, Imports and LinkingTo in the verified source archives.
while IFS=$'\t' read -r package version url digest; do
    tarball="${package}_${version}.tar.gz"
    fetch "$url" "$digest" "$tarball"
    R CMD INSTALL --no-multiarch -l "$R_LIBS" "$tarball" </dev/null
    rm -- "$tarball"
done < <(tail -n +2 "$spec/sources.tsv")

IFS=$'\t' read -r package version revision digest < <(tail -n +2 "$spec/package.tsv")
fetch "https://codeload.github.com/JohanHartmanGroupBioteam/BreastSubtypeR/tar.gz/$revision" "$digest" package.tar.gz
mkdir source
tar -xzf package.tar.gz --strip-components=1 -C source
Rscript --vanilla -e 'd <- read.dcf("source/DESCRIPTION"); stopifnot(d[1,"Package"] == "BreastSubtypeR", d[1,"Version"] == commandArgs(TRUE)[1])' "$version"
R CMD INSTALL --no-multiarch -l "$R_LIBS" source
(cd "$R_LIBS/$package" && sha256sum -c "$spec/assets.sha256")
cp "$spec/package.tsv" /opt/bsr/provenance/
dpkg-query -W -f='${binary:Package}\t${Version}\n' > /opt/bsr/provenance/os-packages.tsv
dpkg-query -W -f='${Version}\n' shiny-server > /opt/bsr/provenance/shiny-server-version
Rscript --vanilla -e 'd <- installed.packages(); write.table(d[,c("Package","Version","LibPath")],"/opt/bsr/provenance/installed-r.tsv",row.names=FALSE,quote=FALSE,sep="\t")'
# Dependencies stay root-owned. Sass copies source modes to worker-owned temporary files.
chmod -R u+rwX,go-w /opt/bsr
