#!/bin/sh
# The Serve Custom App launcher selects the profile without project environment settings.
export BSR_HOSTED_PROFILE="${BSR_HOSTED_PROFILE-example-only}"
exec /bin/bash /opt/bsr/hosted/start.sh "$@"
