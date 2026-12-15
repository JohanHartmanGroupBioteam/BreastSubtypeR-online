FROM rocker/shiny@sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b

LABEL org.opencontainers.image.title="BreastSubtypeR Online (hosted example candidate)" \
      org.opencontainers.image.version="1.7.1" \
      org.opencontainers.image.base.name="docker.io/rocker/shiny:4.6.2" \
      org.opencontainers.image.base.digest="sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b" \
      org.breastsubtyper.package.revision="435ddf764d239c7483f9506c5c4180b744c2ac05" \
      org.breastsubtyper.package.tree="07dfa8a7082f39f56c309d9c1b645b699026ae79"

USER 0
ENV R_LIBS=/opt/bsr/library
# Signed, dated Ubuntu sources for native build requirements. The base supplies Shiny Server.
RUN set -eu; test "$(dpkg --print-architecture)" = amd64; \
    . /etc/os-release; test "$VERSION_CODENAME" = resolute; \
    for suite in resolute resolute-updates resolute-security; do \
      echo "deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg check-valid-until=no] https://snapshot.ubuntu.com/ubuntu/20261120T000000Z/ $suite main universe"; \
    done > /tmp/bsr-snapshot.list; \
    apt-get -o Dir::Etc::sourcelist=/tmp/bsr-snapshot.list -o Dir::Etc::sourceparts=- update; \
    DEBIAN_FRONTEND=noninteractive apt-get -o Dir::Etc::sourcelist=/tmp/bsr-snapshot.list \
      -o Dir::Etc::sourceparts=- install -y --no-install-recommends \
      ca-certificates=20260816ubuntu0.26.04.2 curl=8.18.0-1ubuntu2.8 build-essential=12.12ubuntu2.26.04.2 \
      gfortran=4:15.2.0-5ubuntu1 pkg-config=2.5.1-4 cmake=4.2.3-2ubuntu2 perl=5.40.1-7ubuntu0.4 \
      libicu-dev=78.2-2ubuntu1 libpng-dev=1.6.57-1ubuntu0.1 libuv1-dev=1.51.0-2ubuntu1 \
      zlib1g-dev=1:1.3.dfsg+really1.3.1-1ubuntu3.2 libxt-dev=1:1.2.1-1.3build1; \
    rm -rf /var/lib/apt/lists/* /tmp/bsr-snapshot.list; \
    rm -f /var/log/alternatives.log /var/log/apt/eipp.log.xz /var/log/apt/history.log /var/log/apt/term.log /var/log/dpkg.log

COPY deps/sources.tsv deps/package.tsv deps/assets.sha256 deps/install.sh deps/verify.R /opt/bsr/spec/
RUN test "$(dpkg-query -W -f='${Version}' shiny-server)" = 1.5.25.1051 && \
    printf '\nR_LIBS=/opt/bsr/library\n' >> "$R_HOME/etc/Renviron.site"
RUN --mount=type=bind,from=package_source,target=/bsr-input,readonly bash /opt/bsr/spec/install.sh
# Fixed official Caddy binary. Only the executable and its license survive this layer.
RUN set -eu; cd /tmp; curl -fsSL --retry 3 -o gateway.tgz https://github.com/caddyserver/caddy/releases/download/v2.11.9/caddy_2.11.9_linux_amd64.tar.gz; \
    echo '5b8cb7faf8726a2028ad96a66e54e6e81e8f361bc6175e5d22bbd997cc5177fb  gateway.tgz' | sha256sum --check --status; \
    tar -xzf gateway.tgz caddy LICENSE; install -m 0755 caddy /usr/local/bin/caddy; \
    install -D -m 0644 LICENSE /usr/share/doc/bsr-caddy/LICENSE; rm caddy LICENSE gateway.tgz
COPY hosted/Caddyfile hosted/start.sh hosted/worker.R hosted/watch-scratch.py /opt/bsr/hosted/
COPY COPYING NOTICE.md /opt/bsr/notices/
COPY app.R /srv/breastsubtyper/app.R
COPY --chmod=0555 hosted/start-script.sh /srv/breastsubtyper/start-script.sh
COPY shiny-server.conf /etc/shiny-server/shiny-server.conf
RUN set -eu; test -x /usr/bin/shiny-server; \
    install -d -m 0555 /opt/bsr/home; \
    rm -rf /srv/shiny-server /opt/shiny-server/samples; \
    install -d -m 0555 /srv/shiny-server; \
    install -m 0444 /dev/null /opt/bsr/library/BreastSubtypeR/HOSTED-ONLY; \
    chmod -R a-w /srv/breastsubtyper
# All package installation is complete. The Serve shell must exec the supervisor as PID 1.
ARG BSR_DEPLOYMENT_REVISION
RUN set -eu; test -x /usr/bin/dash; test -x /usr/bin/bash; test "$(readlink /bin/sh)" = dash; \
    ln -sfn bash /usr/bin/sh; \
    printf '%s\n' "$BSR_DEPLOYMENT_REVISION" | grep -Exq '[0-9a-f]{40}'; \
    printf '%s\n' "$BSR_DEPLOYMENT_REVISION" > /opt/bsr/spec/deployment-revision; \
    install -d -m 0700 -o 1000 -g 1000 /tmp/bsr-hosted; \
    chmod o-w /tmp /var/tmp /run/lock /var/lib/pebble/default
LABEL org.opencontainers.image.revision="$BSR_DEPLOYMENT_REVISION"
ENV HOME=/opt/bsr/home TMPDIR=/tmp/bsr-hosted
USER 1000:1000
RUN Rscript --vanilla /opt/bsr/spec/verify.R
WORKDIR /srv/breastsubtyper
EXPOSE 3838
HEALTHCHECK --interval=30s --timeout=5s --start-period=100s --retries=3 CMD curl --noproxy '*' -fsS --max-time 4 -o /dev/null http://127.0.0.1:3838/
ENTRYPOINT ["/bin/bash", "/opt/bsr/hosted/start.sh"]
CMD []
