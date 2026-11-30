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

## Kubernetes with Helm

The Helm chart in [`charts/radar-rebels`](../charts/radar-rebels) deploys the app as a Deployment, a ClusterIP Service and an optional Ingress. It runs the pod as UID and GID `10001` with a read-only root filesystem, no capabilities, the `RuntimeDefault` seccomp profile and a writable `emptyDir` at `/tmp`. Probes use `/_stcore/health`. The Service uses `sessionAffinity: ClientIP` so a session’s WebSocket stays on one pod. `helm test` checks the Service using the app image itself, so no extra image is needed in the airgap.

Every push to `main` publishes the chart to GHCR as an OCI artifact, versioned `<chart version>-main.<run number>`. Its `appVersion`, and therefore its default image tag, is the commit SHA, which matches the image from the same run. A manual workflow run also attaches the packaged chart next to the image bundle.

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

Use `--set image.pullPolicy=Never` for images preloaded on the nodes. Enable `ingress.enabled` with your controller’s WebSocket settings to expose the app; see [`values.yaml`](../charts/radar-rebels/values.yaml) for every option. The default `nodeSelector` targets Linux amd64 nodes, which matches the CI image.

To build from the checkout on a connected machine for its native architecture, run `docker build --target runtime -t radar-rebels:local .`. Use `radar-rebels:local` as the tag when launching that image.
