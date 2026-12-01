# Run radar-rebels offline

The image includes the read-only synthetic emitter database, the offline map data for all four exercise regions, fonts, the headless pipeline configuration (`pipelines/`) and the chart renderer. All data is `SYNTHETIC / UNCLASSIFIED`. Queries and preparation run locally. The app provides the prepared data as UTF-8 CSV with optional gzip compression and a JSON provenance manifest. The mock MDF binary download is a placeholder only; the real binary compile is out of scope. The selected aircraft supplies its filename.

The GitHub Actions workflow **radar-rebels** builds a Linux amd64 image on pull requests and pushes to `main`. On a connected build host it downloads the pinned base images and installs the project’s locked Python dependencies. It runs the test suite, starts the final image with networking disabled, and runs the headless pipeline with networking disabled and a read-only root filesystem.

For a transferable image, choose **Actions → radar-rebels → Run workflow** on GitHub. Download the artifact from the successful run and unzip it. Carry both the compressed image and `SHA256SUMS` into the offline environment.

```sh
sha256sum --check SHA256SUMS
docker load --input radar-rebels-linux-amd64.tar.gz
```

The load command prints the tag, `radar-rebels:<full-git-sha>`. Set `image_tag` to that value and start the server. Open the app at <http://localhost:8501>.

```sh
image_tag=radar-rebels:REPLACE_WITH_COMMIT_SHA
docker run --rm --read-only --tmpfs /tmp --cap-drop ALL \
  --publish 127.0.0.1:8501:8501 "$image_tag"
```

## Headless pipeline

The same image runs the preparation pipeline without the UI. The command writes `prepared.csv` and `manifest.json`. Without a mounted volume they stay in the container’s `/tmp`, so mount a host directory (writable by UID `10001`) at `/out` to keep them.

```sh
docker run --rm --network none --read-only --tmpfs /tmp "$image_tag" \
  python -m radar_rebels.cli run pipelines/example.toml --out /tmp/out
```

The entrypoint of the image starts Streamlit, so the command above replaces it with the `python` command given after the image name. Pass `--operator NAME` to record who ran it. To keep the files:

```sh
mkdir -p out && chmod 777 out
docker run --rm --network none --read-only --tmpfs /tmp --volume "$PWD/out:/out" \
  "$image_tag" python -m radar_rebels.cli run pipelines/example.toml --out /out
```

To verify a run, replay its manifest. The command reruns the recorded configuration and compares the SHA-256 of the prepared CSV; it exits with 0 on a match, 1 on a mismatch and 2 for an invalid manifest. A config downloaded from the app (**Download run config (TOML)**) runs the same way as `pipelines/example.toml` once it is mounted.

```sh
docker run --rm --network none --read-only --tmpfs /tmp --volume "$PWD/out:/out" \
  "$image_tag" python -m radar_rebels.cli replay /out/manifest.json
docker run --rm --network none "$image_tag" python -m radar_rebels.cli jobs
```

## Kubernetes with Helm

The Helm chart in [`charts/radar-rebels`](../charts/radar-rebels) deploys the app as a Deployment, a ClusterIP Service and an optional Ingress. It runs the pod as UID and GID `10001` with a read-only root filesystem, no capabilities, the `RuntimeDefault` seccomp profile and a writable `emptyDir` at `/tmp`. Probes use `/_stcore/health`. The Service uses `sessionAffinity: ClientIP` so a session’s WebSocket stays on one pod. `helm test` checks the Service using the app image itself, so no extra image is needed in the airgap.

Every push to `main` publishes the Linux amd64 runtime image to GHCR as `ghcr.io/fabian1heinrich/radar-rebels:<full-git-sha>`, then the chart as an OCI artifact, versioned `<chart version>-main.<run number>`. The chart's `appVersion`, and therefore its default image tag, is the commit SHA, which matches the image from the same run. Pin both by digest when mirroring them into an internal registry. A manual workflow run also attaches the packaged chart next to the image bundle.

On a connected host, pull the chart and carry the `.tgz` across together with the image bundle:

```sh
helm pull oci://ghcr.io/fabian1heinrich/charts/radar-rebels --version <chart-version>
```

In the offline environment, load the image (see above), push it to the internal registry or preload it on the nodes, then install from the file:

```sh
helm install radar-rebels radar-rebels-<chart-version>.tgz -n <namespace> \
  --set image.repository=<internal-registry>/radar-rebels \
  --set serverAddress=<hostname users visit>
helm test radar-rebels -n <namespace>
```

Use `--set image.pullPolicy=Never` for images preloaded on the nodes. Enable `ingress.enabled` with your controller’s WebSocket settings to expose the app; see [`values.yaml`](../charts/radar-rebels/values.yaml) for every option. Helm checks your values against [`values.schema.json`](../charts/radar-rebels/values.schema.json) on install, upgrade, template and lint, so a misspelled key or invalid value fails before anything is applied. The default `nodeSelector` targets Linux amd64 nodes, which matches the CI image.

To build from the checkout on a connected machine for its native architecture, run `docker build --target runtime -t radar-rebels:local .`. Use `radar-rebels:local` as the tag when launching that image.

## Zarf package

[`zarf/zarf.yaml`](../zarf/zarf.yaml) builds a single airgap file from this checkout. The image and chart come from local sources only: the runtime image is built from the local `Dockerfile` and the chart is packaged from [`charts/radar-rebels`](../charts/radar-rebels). Nothing is pulled from GHCR. The build host needs Zarf v0.83.0 or later and Docker Engine 25 or later, which saves images in the OCI layout that Zarf reads. From the repository root:

```sh
zarf package create zarf --architecture amd64 --set VERSION="$(git rev-parse --short HEAD)" --confirm
```

This writes `zarf-package-radar-rebels-amd64-<VERSION>.tar.zst`. `VERSION` is both the package version and the image tag (`local.internal/radar-rebels:<VERSION>`). Use a new value for every build you deploy; reusing a tag leaves the running pod on the old image. Add a suffix when building uncommitted changes. `--architecture` sets both the platform of the image build and the chart’s `kubernetes.io/arch` node selector. Use `amd64` for the airgap target and `arm64` for, say, kind on Apple Silicon. Building another architecture needs emulation: Docker Desktop includes it, while Linux hosts need QEMU `binfmt`. The saved image stays in `zarf/build/` (git-ignored) and is overwritten on the next build.

Carry the package, the Zarf CLI and the matching Zarf init package into the offline environment. Initialise the cluster once, then deploy:

```sh
zarf init --confirm
zarf package deploy zarf-package-radar-rebels-amd64-<VERSION>.tar.zst --confirm
kubectl -n radar-rebels port-forward svc/radar-rebels 8501:8501
```

Zarf pushes the image to its in-cluster registry and its agent rewrites the pod’s image reference to that registry. It then installs the chart as release `radar-rebels` in namespace `radar-rebels` and waits until the pod is ready. Zarf does not run `helm test`; run `helm test radar-rebels -n radar-rebels` yourself. Chart overrides for the package live in [`zarf/values.yaml`](../zarf/values.yaml), which Zarf renders at deploy time. To enable the ingress or set `serverAddress`, add them there before creating the package.

## Browser test (offline proof)

The CI job **e2e** proves the offline claim in a real browser. It starts the runtime image with a read-only root filesystem and no capabilities. Headless Chromium then drives every screen for all four exercise regions: it selects the region, checks that the map renders, queries the emitter database, runs the preparation jobs, applies the SPECTRA decisions and checks the download buttons. For Germany it also downloads the manifest and the HTML run report, uploads the manifest on **Replay & verify**, expects **MATCH**, and opens the report from `file://` to check that it makes no request at all. The browser records every request and aborts any request or WebSocket addressed to a host other than the app’s own server. The test fails on any such request, on a JavaScript page error, on a console error (apart from a short explicit allowlist in the test) and on a Python exception shown by the app. The chart is published only after this job passes.

The test lives in [`tests_e2e/`](../tests_e2e) and runs from the Dockerfile’s `e2e` target, which adds Playwright and Chromium. The runtime and test images do not contain them. To run it locally against the runtime image:

```sh
docker build --target runtime -t radar-rebels:local .
docker build --target e2e -t radar-rebels-e2e:local .
docker run --detach --name radar-rebels-app --read-only --cap-drop ALL --tmpfs /tmp \
  --publish 127.0.0.1:8501:8501 radar-rebels:local
mkdir -p e2e-out && chmod 777 e2e-out
docker run --rm --network host --shm-size 1g -e RR_SCREENSHOT_DIR=/out \
  --volume "$PWD/e2e-out:/out" radar-rebels-e2e:local
docker rm --force radar-rebels-app
```

`--network host` lets the test container reach the app at `http://127.0.0.1:8501`; set `RR_BASE_URL` to test another address. Docker Desktop on macOS and Windows supports host networking only when it is enabled in its settings. `e2e-out` receives one screenshot per screen and region (`01-scope-<region>.png`, `02-query-<region>.png`, `03-prepare-<region>.png`), for Germany `04-replay-germany.png`, `05-report-germany.png` and the downloaded `manifest-germany.json` and `run-report-germany.html`, a `report-<region>.json` with every host contacted and any foreign request, page error or console error, and a `FAILED-…png` for a failing step.

In CI, the job summary shows the number of foreign requests per region, and the artifact `radar-rebels-e2e-<commit>` holds the screenshots, the reports, `junit.xml` and the app container log. The artifact is uploaded even when the test fails.
