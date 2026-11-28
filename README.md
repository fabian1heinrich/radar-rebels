# radar-rebels

An offline Streamlit app with a pulse-generator bench and an electronic warfare reference catalogue. **RF overlap** opens first. **EOB atlas** displays regional exercise maps. **Library scope** starts the separate workflow for building a desktop edition of the public system records. The app uses a dark theme and sidebar navigation.

## Explore RF and pulse width

The chart shows five fictional lab-generator channels. Each rectangle spans its carrier frequency range horizontally (MHz) and its pulse width range vertically (µs). The dashed regions show where both ranges coincide. Removing channels preserves the axes and the colors so the remaining boxes stay easy to compare.

Try **Copper** and **Cobalt** under **Visible channels**. Their shared rectangle runs from 0.40 to 0.55 MHz and from 125 to 180 µs. Add **Quartz** to see a channel with no intersection. Hover on a rectangle or open **Bench measurements** to read its bounds. The channel selection persists when navigating between the bench and library.

The saved [SQLite database](src/radar_rebels/assets/reference.sqlite) contains the channel ranges in `bench_samples`, the three illustrated intersections in `bench_overlaps` and definitions with provenance in `measurement_references`. The coordinates are invented lab settings, independent of the system catalogue. The axis definitions use the hertz for oscillations per second and pulse width for the elapsed time between the envelope’s half-amplitude crossings. [NIST SI units](https://www.nist.gov/pml/owm/si-units-time) · [Keysight pulse-width definition](https://helpfiles.keysight.com/Standalone_BenchVueSoftware_PW_HelpFiles/PWFGApp/Content/Configure%20Waveforms/Pulse%20Waveform/Pulse%20Width.htm) · [Keysight X-Series guide, p. 193](https://www.keysight.com/cg/en/assets/9018-03689/user-manuals/9018-03689.pdf)

Inspect the shipped file directly from the repository root.

```sh
sqlite3 -readonly src/radar_rebels/assets/reference.sqlite   'SELECT label, rf_min_mhz, rf_max_mhz, width_min_us, width_max_us FROM bench_samples ORDER BY key;'
```

The checked-in [SQL seed](src/radar_rebels/assets/reference.sql) can recreate the database in an empty file for inspection.

## Explore regional EOBs

Open **EOB atlas** in the sidebar and choose an **Exercise area**. Each area has two prepared electronic orders of battle.

| Area | Prepared EOBs |
| --- | --- |
| Germany | DE-A Linden and DE-B Oak |
| Kaliningrad border region | KG-A Amber and KG-B Glass |
| Romania | RO-A Willow and RO-B Reed |
| Baltic–Russian border region | BA-A Birch and BA-B Alder |

One EOB shows four emitters. With both visible, the map shows six distinct emitters, including two shared by the lists. The marker IDs match the emitter register. Each area remembers its selection when you switch away and back. Clear both lists to inspect the geography alone.

The four [local map files](src/radar_rebels/assets/regions/) contain their own land, water, boundaries and labels. The app embeds the selected map directly in the page. Exercise rosters are stored in [SQLite](src/radar_rebels/assets/reference.sqlite). The 24 fictional emitter IDs have schematic display slots; their positions are illustrative.

## Build a reference library

1. Under **Library scope**, select historical reading lists. North Sea and Rhineland together select three system records. The **Reading-list locations in Germany** panel shows the four exercise desks.
2. Choose **Query public catalogue** to inspect the records read from local SQLite. **Build from source** makes a desktop edition directly.
3. To prepare the index first, choose **Choose library jobs**, select jobs and run them. The full example consolidates 16 source-name occurrences into nine entries, flags single-source records, and can run a simulated **EchoScribe** editorial review.
4. Choose **Build SQLite library**. Search for `Gecko` to inspect the SA-8 entry, then choose **Download SQLite library**. The output includes the selected lists, system names, historical context, aliases and provenance. The build is verified and has a SHA-256 checksum.

The catalogue includes the 2K12 Kub (SA-6), 9K33 Osa (SA-8) and S-300V (SA-12). Historical references are stored with the data. The Luftwaffe’s reunification retrospective describes the East German origins of the SA-6 and SA-8 equipment used in the multinational training programme. [Polish Aviation Museum](https://muzeumlotnictwa.pl/en/eksponaty/stacja-wykrywania-i-naprowadzania-surn-1s91m1-2/) · [Bundeswehr retrospective](https://www.bundeswehr.de/de/organisation/luftwaffe/aktuelles/russische-systeme-im-verbund-polygone-bei-der-pilotenausbildung-3084702) · [State Department archive, section I.1](https://1997-2001.state.gov/global/arms/factsheets/missdef/abm_cbm.html)

## Offline deployment

The GitHub Actions workflow builds and tests the image. A manual run produces a transferable Linux amd64 image and checksum. All runtime assets are included. [Container and Kubernetes instructions](docs/container.md)

The four regional maps use Natural Earth geography. The German reading-list map also includes NOAA terrain. The Geist typeface ships under the SIL Open Font License. [Map sources](src/radar_rebels/assets/map-sources.md) · [Font license](src/radar_rebels/static/Geist-OFL.txt)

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
