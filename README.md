# BreastSubtypeR Online

This repository builds and tests a Linux AMD64 container for the BreastSubtypeR Shiny research application. The Dockerfile installs version 1.7.0 from public package commit `a7714c817485edf72cb2ff61879f257dfcdffd67`. The wrapper opens the Shiny application shipped by that package. Source, models, datasets and scientific methods are maintained upstream. [Package source](https://github.com/JohanHartmanGroupBioteam/BreastSubtypeR/tree/a7714c817485edf72cb2ff61879f257dfcdffd67) · [Attribution and licenses](NOTICE.md)

## Build and validate

On a native x86-64 Linux Docker host, use Buildx, Bash, GNU coreutils, curl, Python 3.9+, Node 20+, npm and Chrome or Chromium. The observer requires read access to the host cgroup v2 hierarchy. Run from the deployment repository root.

```bash
docker buildx build --platform linux/amd64 --load -t breastsubtyper-online:prototype .
evidence=$(mktemp -d)
BSR_CHROMIUM="$(command -v google-chrome || command -v chromium)" \
  bash validation/verify.sh breastsubtyper-online:prototype "$evidence"
bash validation/summary.sh "$evidence"
```

The build checks the source archive, dependency and asset hashes. It targets R 4.6.2, Bioconductor 3.24, Shiny 1.15.0 and Shiny Server 1.5.25.1051. The R source lock lists individual versions and SHA-256 digests in installation order. Native packages use a dated Ubuntu snapshot. [Dependency lock](deps/sources.tsv) · [Package pin](deps/package.tsv) · [Asset hashes](deps/assets.sha256)

The smoke test binds Shiny Server to loopback on port 3838. It checks actual cgroup limits and OOM counters for a 2 vCPU, 4,000,000,000-byte container with zero additional swap. In fresh browser sessions it maps and classifies each packaged example with PAM50, renders the package logo and plots, and downloads calls and full metrics. A separate offline R process compares every downloaded field with fresh direct API results. Individual sample rows stay in temporary runner storage.

| Packaged input | Route at this revision | Mapping |
|---|---|---|
| OSLO2-EMIT0, 569 features × 102 samples | Built-in loader for log2(library-protocol-adjusted FPKM + 1) | `RawCounts = FALSE`, `impute = FALSE` |
| TCGA-BRCA, 5,350 features × 100 samples | Select raw counts and upload the package’s three TCGA projections, including the supplied gene lengths | `RawCounts = TRUE`, `impute = FALSE`. The integer values are recount3 G026 gene-level base-pair coverage sums. |

For an interactive research check, keep the service on loopback. The app runs as UID 999 and needs no persistent volume.

```bash
docker run --rm --pull=never --cpus=2 --memory=4000000000 --memory-swap=4000000000 \
  -p 127.0.0.1:3838:3838 breastsubtyper-online:prototype
```

## Manual GitHub Actions build

The build-and-test workflow runs on the standard public Ubuntu 24.04 runner with read-only repository access. It keeps the image on the ephemeral runner and writes aggregate measurements to the job summary. The draft registry workflow is stored under `proposals/` for future review. A successful smoke test establishes the two example workflows under this allocation. Production sizing requires a separate workload benchmark. [Build workflow](.github/workflows/build-test.yml) · [GitHub runner specifications](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) · [Serve Shiny hosting guide](https://serve.scilifelab.se/docs/application-hosting/shiny/)

```bash
gh workflow run build-test.yml --repo JohanHartmanGroupBioteam/BreastSubtypeR-online --ref main
```
