# Run radar-rebels offline

The offline workspace builds a portable SQLite reference library from public historical records on radars and surface-to-air systems. The image includes the populated reference.sqlite database. The RF bench reads the five fictional generator channels from that file. The EOB workspace reads its regional and lab rosters from the same database. Manual SQL selections run against a local in-memory copy of the chosen roster. All four regional SVG maps, the fonts and the chart renderer are packaged with the image and served locally.

The GitHub Actions workflow **radar-rebels** builds a Linux amd64 image on pull requests and pushes to `main`. On a connected build host it downloads the pinned base images and installs the project’s locked Python dependencies. It runs the test suite and starts the final image with networking disabled.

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

For Kubernetes, import the image into your internal registry or preload it into each eligible node’s container runtime. Use the exact image tag and `imagePullPolicy: IfNotPresent` for an internal registry, or `Never` for preloaded images. For the CI image, schedule the pod on Linux amd64 nodes. The Streamlit server listens on port `8501` and serves liveness and readiness checks over HTTP at `/_stcore/health`. Set `STREAMLIT_BROWSER_SERVER_ADDRESS` to the internal hostname users visit. Route WebSocket traffic to the same pod for the duration of a session.

The image runs as UID and GID `10001`. A read-only root filesystem needs a writable `emptyDir` at `/tmp`. The historical system records, map, browser assets, and Python runtime ship inside the image.

To build from the checkout on a connected machine for its native architecture, run `docker build --target runtime -t radar-rebels:local .`. Use `radar-rebels:local` as the tag when launching that image.
