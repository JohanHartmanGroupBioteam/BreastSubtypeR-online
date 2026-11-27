FROM rocker/shiny@sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b

LABEL org.opencontainers.image.title="BreastSubtypeR Online (unpublished integration candidate)" \
      org.opencontainers.image.version="1.7.0" \
      org.opencontainers.image.base.name="docker.io/rocker/shiny:4.6.2" \
      org.opencontainers.image.base.digest="sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b" \
      org.breastsubtyper.package.revision="ba1e04e9381c62e7b1b6c9f76c132f6f7288647b" \
      org.breastsubtyper.package.tree="c6a1f4102a5719d7901cf078a88b2b6fbc564582"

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
    rm -rf /var/lib/apt/lists/* /tmp/bsr-snapshot.list

COPY deps/sources.tsv deps/package.tsv deps/assets.sha256 deps/install.sh deps/verify.R /opt/bsr/spec/
RUN test "$(dpkg-query -W -f='${Version}' shiny-server)" = 1.5.25.1051 && \
    printf '\nR_LIBS=/opt/bsr/library\n' >> "$R_HOME/etc/Renviron.site"
RUN --mount=type=secret,id=candidate_delta,required=true \
    --mount=type=tmpfs,target=/candidate bash /opt/bsr/spec/install.sh
COPY app.R /srv/breastsubtyper/app.R
COPY shiny-server.conf /etc/shiny-server/shiny-server.conf
RUN set -eu; test -x /usr/bin/shiny-server; \
    if [ "$(id -u shiny)" != 999 ]; then usermod -u 999 shiny; fi; \
    install -d -o shiny -g "$(id -gn shiny)" /var/log/shiny-server /var/lib/shiny-server /home/shiny; \
    chown -R shiny:"$(id -gn shiny)" /var/log/shiny-server /var/lib/shiny-server; \
    chmod -R a-w /srv/breastsubtyper; \
    test "$(id -u shiny)" = 999
ENV HOME=/home/shiny
USER 999
RUN Rscript --vanilla /opt/bsr/spec/verify.R
WORKDIR /srv/breastsubtyper
EXPOSE 3838
CMD ["/usr/bin/shiny-server", "/etc/shiny-server/shiny-server.conf"]
