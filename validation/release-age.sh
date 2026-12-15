#!/usr/bin/env bash
set -euo pipefail
work=${DISK:?}
curl --proto '=https' --fail --silent --show-error --location --retry 3 \
  -o "$work/age.tar.gz" https://github.com/FiloSottile/age/releases/download/v1.3.2/age-v1.3.2-linux-amd64.tar.gz
echo "cbe24006683f8eb669266162894b9a522a1af52f2665fbc63a4bb032ed26ac10  $work/age.tar.gz" | sha256sum -c --status
tar -xOzf "$work/age.tar.gz" age/age > "$work/age"
chmod 0755 "$work/age"
rm -- "$work/age.tar.gz"
