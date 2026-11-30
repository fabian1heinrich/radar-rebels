# radar-rebels

An offline Streamlit proof of concept that shows how an aircraft electronic warfare mission data file (MDF) can be prepared by an automated workflow: pick the EOBs for a mission, query the emitters they contain, clean and de-conflict the parameter data, and export the result with a provenance manifest. All data is synthetic and carries the marking `SYNTHETIC / UNCLASSIFIED`. The app runs fully offline and makes no request to any outside host.

## Run the workflow

The sidebar navigates between **EOB scope**, **Emitter query** and **Prepare & export**. A data-source panel shows the dataset version and `SYNTHETIC / UNCLASSIFIED`.

1. **EOB scope.** Choose the **Exercise area** (Germany, Kaliningrad border region, Romania or Baltic–Russian border region), then select EOBs with the pills. Each region keeps its own selection; Germany starts with EOB-N and EOB-E, the other regions with both of their EOBs. An offline map of the chosen region shows the sites coloured by EOB, a white halo on sites shared by two selected EOBs, and a threat ring per site (none for early-warning radars). A metrics row and the table of expected emitters summarise the selection. Select **Query emitter database**.
2. **Emitter query.** The modes table lists every recorded mode of the expected emitters, with a metrics row for modes, emitters, systems and ambiguous pairs. The **Spectral overlap** card plots the overlapping parameter boxes for the axis pair you choose (**RF × PW**, **RF × PRI** or **PRI × PW**). It shows the top 25 overlaps by score, or all of them with **Show all N overlaps**, and an overlap matrix. Select **Prepare these records**.
3. **Prepare & export.** Tick the jobs and select **Run selected jobs**. The results show before and after metrics, before and after box charts, the run log, the remaining ambiguous pairs and the prepared table. Then download:
   - **Download prepared CSV**, optionally gzip-compressed with **Compress CSV with gzip**.
   - **Download manifest (JSON)**, the provenance record. Enter a name under **Operator (optional)** to include it.
   - **Download mock MDF binary (placeholder)** for the aircraft you choose. It is a placeholder; compiling a real binary is out of scope.

Changing the exercise area clears the query and any preparation. The manifest records the `region_id`.

With the default Germany selection (EOB-N and EOB-E) and all jobs, the ambiguous pairs fall from 113 to 3 (4 before SPECTRA, 3 after the default accepted recommendations).

## Use SQL in the query step

Open **Custom SQL query** on the **Emitter query** screen. The query is sandboxed and read-only. It offers two tables and must return an `emitter_id` column.

- `emitters(emitter_id, label, designator, function, eob_id)`
- `modes(mode_id, emitter_id, designator, mode, rf_min_mhz, rf_max_mhz, pw_min_us, pw_max_us, pri_min_us, pri_max_us)`

Select **Run SQL**, then **Replace list** or **Add to list**. **Restore EOB query** returns to the emitters of the selected EOBs.

```sql
-- only the fire-control emitters
SELECT DISTINCT emitter_id FROM emitters WHERE function = 'Fire control';
```

```sql
-- emitters that have a mode operating in the C band (RF in MHz)
SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz >= 4000 AND rf_max_mhz <= 8000;
```

```sql
-- all SA-6 and SA-11 emitters
SELECT emitter_id FROM emitters WHERE designator IN ('SA-6', 'SA-11');
```

## Preparation jobs and SPECTRA

Jobs run in this order. Each logs a summary and the before and after metrics.

- **Merge duplicate records.** Modes recorded twice (same emitter and mode name, from different registers) are merged into one with the union of their bounds; their intercepts are remapped.
- **Remove outlier intercepts.** Drops intercepts beyond the interquartile-range fences (parameter `k`), then recomputes each mode's bounds from the rest.
- **Tighten parameter ranges.** Sets each mode's bounds to a percentile window of its intercepts (default P5–P95).
- **Mark ambiguities.** Flags pairs of modes from different systems whose RF, PW and PRI intervals all overlap. The score is the product of the three per-axis overlaps (0 to 1).
- **SPECTRA · AI deconfliction (simulated).** Proposes narrowing or flagging modes to resolve the remaining overlaps.

**Job parameters** are in an expander next to the job list.

SPECTRA is human-in-the-loop. It first shows staged progress, then a review table of recommendations (narrow or flag, confidence, rationale, expected effect). Each has an **Accept** checkbox, on by default for confidence of 0.75 or higher. Nothing changes until you select **Apply decisions**; rejected recommendations leave the data untouched. SPECTRA is a deterministic rule-based mock, not a model. The same input always gives the same recommendations.

## Provenance and headless runs

**Download manifest (JSON)** records:

- `run_id`, `classification`, `created_utc`, `app_version`, `operator`
- `dataset`: version, seed, generator and the sha256 of the database file
- `scope`: region, EOB IDs, query origin and any custom SQL
- `steps`: each job with its parameters, summary and before and after metrics
- `metrics`: overall before and after
- `ai`: the recommendations, which were accepted and which rejected
- `outputs`: row count, columns and sha256 of the prepared CSV

The same pipeline runs without the UI:

```sh
python -m radar_rebels.cli run pipelines/example.toml --out out/
```

It writes `prepared.csv` and `manifest.json` to `out/`. `--operator NAME` is optional. The command exits with code 2 on an invalid config. A config has a `[scope]` table, `[[steps]]` entries in execution order and an optional `[spectra]` table.

```toml
[scope]
eobs = ["EOB-N", "EOB-E"]

[[steps]]
job = "dedupe"

[[steps]]
job = "outliers"
k = 1.5

[[steps]]
job = "tighten"
lower = 5
upper = 95

[[steps]]
job = "ambiguity"

[spectra]
enabled = true
accept = "min_confidence"   # "all" | "none" | "min_confidence"
min_confidence = 0.75
```

## Synthetic data

No real emitter parameters are used. Sites, EOBs, signal parameters and intercepts are invented by a seeded generator and use only broad, generic ranges. Only public system designators and names (for example SA-6, SA-11, S-400) appear.

The SQLite database `src/radar_rebels/assets/emitters.sqlite` is opened read-only. Its tables:

- `meta`: dataset version, seed, classification, generator.
- `systems` → `emitters` → `modes` → `intercepts`: a system has emitters (early warning, target acquisition, fire control, missile guidance); each emitter has modes with RF, PW and PRI ranges; each mode has intercepts. Some modes appear twice from different sources, and a few percent of intercepts are spurious outliers, so the jobs have something to do.
- `regions`: the four exercise areas with their map view and focus countries.
- `sites`: fictional positions on land, one per deployed system, inside the region's area. In the border regions they may lie on either side of the border.
- `eobs` and `eob_sites`: each region has its own EOBs. Systems, emitters, modes and intercepts are shared, so an EOB in any region queries the same mode catalogue. Some sites belong to two neighbouring EOBs.

| Region | `region_id` | EOBs |
|---|---|---|
| Germany | `germany` | EOB-N, EOB-E, EOB-C, EOB-W, EOB-S |
| Kaliningrad border region | `kaliningrad` | EOB-KG1, EOB-KG2 |
| Romania | `romania` | EOB-RO1, EOB-RO2 |
| Baltic–Russian border region | `baltics` | EOB-BA1, EOB-BA2 |

Rebuild it, deterministically, from the repository root:

```sh
python tools/build_emitter_db.py
```

## Offline deployment

The GitHub Actions workflow builds and tests the image, runs the app and the headless pipeline with networking disabled, and for a manual run produces a transferable Linux amd64 image and checksum. All runtime assets are included. Every push to `main` also publishes a Helm chart to GHCR as an OCI artifact (`oci://ghcr.io/fabian1heinrich/charts/radar-rebels`). See [container and Helm instructions](docs/container.md) and the [chart](charts/radar-rebels).

All map data for all four regions ships in `src/radar_rebels/assets/geo/`. The map uses Natural Earth geography rendered without a tile server, and nothing is fetched at runtime. The Geist typeface ships under the SIL Open Font License. [Map sources](src/radar_rebels/assets/geo/SOURCES.md) · [Font license](src/radar_rebels/static/Geist-OFL.txt)

## Run locally

From the repository root, use [uv](https://docs.astral.sh/uv/getting-started/installation/) to create `.venv` with Python 3.13 and install the app and development tools from `uv.lock`.

```sh
uv sync --locked
```

Alternatively, if Python 3.13 is already installed, you can use its built-in `venv` module and pip. This path resolves dependencies from `pyproject.toml`.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install --group dev -e .
```

After either setup, activate the environment and start the app. Open <http://localhost:8501>.

```sh
source .venv/bin/activate
python -m streamlit run src/radar_rebels/app.py
```

In VS Code with the Python extension installed, open the repository folder and press **F5 → Run Streamlit**. The workspace uses `.venv`, and the **Testing** view discovers the pytest suite.

## Run in GitHub Codespaces

1. Open the repository on GitHub and choose **Code → Codespaces → Create codespace**.
2. When the terminal is ready, start the app from the repository root.

   ```sh
   uv run streamlit run src/radar_rebels/app.py
   ```

3. In the **Ports** tab, open the forwarded address for **Streamlit** on port **8501**. Edits to the app appear when you rerun it in the browser.

The dev container uses Python 3.13 and runs `uv sync --locked` on creation to install the package and its development tools in `.venv`.

## Development

Edit the app in `src/radar_rebels/app.py`. Use `uv add <package>` for runtime dependencies and `uv add --dev <package>` for development tools. Commit both `pyproject.toml` and `uv.lock` when dependencies change.

Run the checks in the activated environment.

```sh
ruff check .
ruff format --check .
python -m pytest
```
