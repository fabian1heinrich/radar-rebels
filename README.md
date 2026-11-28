# radar-rebels

An offline Streamlit classroom exercise for a German Air Force electronic warfare scenario. Select fictional exercise EOBs, query a local handbook catalogue, run editorial checks and download a desktop debrief. The app opens in dark mode with workflow navigation in the sidebar.

## Walk through the exercise

1. Select **North Sea** and **Rhineland** in the EOB library. The offline Germany map highlights two fictional regional exercise desks. Each pack references four cards. Both include EW-101, so the query returns seven distinct cards.
2. Choose **Query catalogue**. Inspect the source table and the boxes on the citation chart. A pair of cards overlaps when both cite a common handbook page in the same edition. The expandable RF and pulse-width example illustrates the analogous geometry using two unscaled rectangles.
3. Choose **Review jobs**. **Verify page citations** narrows draft ranges to the handbook index. **Flag ambiguous references** lists cards sharing a citation. **Summarize editorial ratings** takes the median of three clarity scores. **EchoScribe · simulated AI** produces a review note using fixed local rules. With all four jobs, overlapping pairs fall from 14 to 3 in the default exercise.
4. Open **Debrief** and download the ZIP. Open `review.csv` for the reviewed records and `manifest.json` for the source identifier, exercise codes, methods, counts and SHA-256 checksum. The app reads the ZIP back and verifies it against the selected exercise. Changing EOB packs requires a new query. Changing jobs requires a new review.

In an operational workflow, the electronic order of battle (EOB) describes expected emitters and sensors, and a mission data file (MDF) supplies onboard equipment with mission-specific data. The classroom catalogue covers handbook references and their review history. The map pins denote fictional training desks. The bundled briefing notes explain EOB, MDF and signal vocabulary, including the Bundeswehr term *Elektronische Kampfführung* (EloKa). [Bundeswehr terminology FAQ](https://www.bundeswehr.de/de/organisation/cyber-und-informationsraum/aktuelles/faq-cir)

## Offline deployment

The container carries the sample catalogue, map, chart renderer, fonts and Python dependencies. The GitHub Actions workflow builds and tests the image. A manual run produces a transferable Linux amd64 image archive and checksum. [Container and Kubernetes instructions](docs/container.md)

The map uses Natural Earth boundaries and NOAA terrain. The Geist typeface ships under the SIL Open Font License. [Map sources](src/radar_rebels/assets/map-sources.md) · [Font license](src/radar_rebels/static/Geist-OFL.txt)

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
