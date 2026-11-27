# Feldatlas

Feldatlas is an offline Streamlit demonstration of batch data preparation. Select regional weather plans, query a fixed synthetic catalogue, process station measurements and download a verified binary snapshot.

## Try the workflow

1. Keep **North Sea coast** and **Rhine valley** selected and press **Query station catalogue**. The map highlights eight stations. The catalogue returns 384 hourly temperature and relative-humidity observations from 12–13 May 2026 UTC.
2. Inspect the source measurements and range boxes, then choose **Processing**. Select **Correct humidity bias**, **Trim range outliers**, **Flag shared ranges**, and **Cirrus Lens · simulated AI**. The simulated job creates notes from fixed rules and runs entirely locally.
3. Run the jobs. Each station keeps all 48 source samples. The prepared display bounds use the 10th and 90th percentiles when trimming is selected. The default survey has 28 overlapping pairs before processing and 12 with all four jobs.
4. Choose **Review export** and download the `.wxobs` archive. It contains the prepared station summaries, units, source identifier, survey window, and job manifest. Changing plans invalidates query and processing results. Changing jobs invalidates the prepared export.

Read a saved archive with the same desktop decoder used by the app. The decoder checks the version and embedded payload checksum.

```sh
python -c 'import sys; from pathlib import Path; from radar_rebels.weather import read_snapshot; print(read_snapshot(Path(sys.argv[1]).read_bytes())["dataset"])' path/to/survey.wxobs
```

## Offline deployment

The container includes the station fixture, vector map, font, chart renderer and Python dependencies. The GitHub Actions workflow builds and tests the image, and manual runs produce a transferable Linux amd64 image tarball and checksum. [Container and Kubernetes instructions](docs/container.md)

The map uses Natural Earth boundaries and NOAA terrain. The Bricolage Grotesque display font ships under the SIL Open Font License. [Map sources](src/radar_rebels/assets/map-sources.md) · [Font license](src/radar_rebels/static/Bricolage-OFL.txt)

## Run in GitHub Codespaces

1. Open the repository on GitHub and choose **Code → Codespaces → Create codespace**.
2. When the terminal is ready, start the app from the repository root.

   ```sh
   uv run streamlit run src/radar_rebels/app.py
   ```

3. In the **Ports** tab, open the forwarded address for **Streamlit** on port **8501**. Edits to the app appear when you rerun it in the browser.

The dev container uses Python 3.13 and runs `uv sync --locked` on creation to install the package and its development tools in `.venv`.

## Run locally

With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, run these commands from the repository root and open <http://localhost:8501>.

```sh
uv sync --locked
uv run streamlit run src/radar_rebels/app.py
```

## Development

Edit the app in `src/radar_rebels/app.py`. Use `uv add <package>` for runtime dependencies and `uv add --dev <package>` for development tools. Commit both `pyproject.toml` and `uv.lock` when dependencies change.

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
```
