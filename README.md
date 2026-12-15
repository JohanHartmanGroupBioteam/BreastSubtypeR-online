# BreastSubtypeR Online hosted example pilot

This BreastSubtypeR 1.7.1 deployment candidate runs the package-native Shiny application with both packaged examples. The package pin identifies the approved GitHub devel commit, tree verification and source archive. The deployment uses the public Git source independently of Bioconductor distribution. The image uses R 4.6.2, Bioconductor 3.24, Shiny 1.15.0 and Caddy 2.11.9. [Package pin](deps/package.tsv) · [Dependency lock](deps/sources.tsv) · [Asset checksums](deps/assets.sha256) · [Attribution](NOTICE.md)

## Reproduce a private pilot

Use an approved private Linux AMD64 Docker host and an empty named build context. Run these commands from this deployment checkout with access to the public package repository.

```bash
python3 hosted/package-context.py "$PRIVATE/package-input" --public
docker buildx build --platform linux/amd64 --load --provenance=false --sbom=false \
  --build-arg "BSR_DEPLOYMENT_REVISION=$(git rev-parse HEAD)" \
  --build-context "package_source=$PRIVATE/package-input" -t breastsubtyper:private-pilot .
docker run --rm --cpus=2 --memory=4000000000 --memory-swap=4000000000 \
  --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges \
  -p 127.0.0.1:3838:3838 --entrypoint /bin/sh breastsubtyper:private-pilot -c './start-script.sh;'
```

The supervisor starts a loopback R worker, waits for its HTTP endpoint and then opens Caddy on port 3838. The image health check uses the gateway. Only the supervisor is a supported application entry point. The standard Custom App startup script selects example-only at UID/GID 1000:1000. Its outer /bin/sh is the pinned Bash executable. Direct Docker entrypoint use requires the explicit example-only profile. The installed package carries an image-only marker that guards native UI and server startup even under vanilla R. The ordinary package installation retains local uploads and custom PAM50 references.

## Inputs and operations

| Packaged example | Expression | Mapping |
|---|---|---|
| OSLO2-EMIT0, 569 × 102 | Log2(library-protocol-adjusted FPKM + 1) | Normalized, RawCounts false, impute false |
| TCGA-BRCA, 5350 × 100 | Integer recount3 G026 gene-level coverage sums, with Length annotation | RawCounts true, impute false |

Select an example, preprocess it and choose a classifier. Hosted PAM50 supports built-in reference medians. The pilot accepts whole-number cIHC.itr requests from 10 through 100. The ceiling is fixed at 100, including when AUTO selects the iterative classifier with its existing default.

The gateway rejects write methods and upload URLs. Its read route replaces any inbound request body before forwarding. The application accepts trusted packaged inputs. Shiny can allocate a temporary upload job over its WebSocket even when the HTTP body is refused. A one-byte Shiny declaration limit reduces ordinary initialization allocations. Empty or one-byte declarations remain eligible. One worker serves all sessions and can delay one user while another computes. The supervisor gives each instance a private working directory and samples scratch independently of R. The candidate stop budgets are 64 MiB and 4,096 entries. Sampling permits overshoot and does not provide a filesystem quota. The 128 MiB / 8,192-inode tmpfs and read-only root used in earlier validation were supplied by Docker. Production ingress, isolation, storage and retention require platform verification. Serve provides no guaranteed ephemeral-storage quota. Choose Storage = None. A pilot requires explicit acceptance of VM-dependent storage and instance-wide restart risk.

Keep pilot access restricted to approved testers. Source, cohort eligibility, registry distribution and Serve ingress remain independent approval gates. The registry publication template remains inactive.
