# radar-rebels

An offline Streamlit proof of concept that shows how an aircraft electronic warfare mission data file (MDF) can be prepared by an automated workflow: pick the EOBs for a mission, query the emitters they contain, clean and de-conflict the parameter data, and export the result with a provenance manifest that anyone can replay. All data is synthetic and carries the marking `SYNTHETIC / UNCLASSIFIED`. The app runs fully offline and makes no request to any outside host.

| Feature                              | Where                 | What it gives you                                                                                                                                                      |
| ------------------------------------ | --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Altitude-aware rings                 | EOB scope             | Threat rings at a chosen target altitude: the nominal range cut to the radar horizon, and no ring above a system's engagement ceiling.                                 |
| Data health                          | Emitter query         | Duplicate records, thin modes, estimated outliers, stale and low-reliability records of the query, as of the dataset date.                                             |
| Pair drill-down and linked selection | Emitter query         | Intercepts of one ambiguous pair against both modes' bounds, with a mini-map of the sites that host either system. Map, chart and tables highlight the same selection. |
| Stale and reliability job            | Prepare & export      | Flags old or unreliable records; the duplicate merge keeps the better record.                                                                                          |
| Plugin jobs                          | Prepare & export, CLI | Your own jobs appear with their parameters next to the built-in ones. See [Pipeline job plugins](docs/plugins.md).                                                     |
| Analyst overrides                    | Prepare & export      | Edit a prepared bound with a reason; it runs as the final, recorded step.                                                                                              |
| Config export                        | Prepare & export      | The run as a TOML file that reruns headless.                                                                                                                           |
| Run report                           | Prepare & export      | A self-contained, printable HTML report with map, charts and run log.                                                                                                  |
| Replay & verify                      | Replay & verify, CLI  | Rerun a manifest and compare the SHA-256 of the prepared CSV: MATCH or MISMATCH.                                                                                       |
| Swappable source                     | `RADAR_REBELS_SOURCE` | Point the app at another backend that meets the [emitter data contract](docs/data-contract.md).                                                                        |
| Browser test                         | CI                    | Headless Chromium proves that no screen sends a request to another host. See [Browser test](docs/container.md#browser-test-offline-proof).                             |

## Run the workflow

The sidebar navigates between **EOB scope**, **Emitter query**, **Prepare & export** and **Replay & verify**. A data-source panel shows the dataset version and `SYNTHETIC / UNCLASSIFIED`.

1. **EOB scope.** Choose the **Exercise area** (Germany, Kaliningrad border region, Romania or Baltic–Russian border region), then select EOBs with the pills. Each region keeps its own selection; Germany starts with EOB-N and EOB-E, the other regions with both of their EOBs. An offline map of the chosen region shows the sites coloured by EOB, a white halo on sites shared by two selected EOBs, and a threat ring per site (none for early-warning radars). With **Target altitude** the rings show the range against a target at that height: the shorter of the nominal range and the radar horizon (4/3 earth radius, antenna plus target height), and no ring above the system's ceiling. Sites you pick on the map or in the sites table are highlighted in both. Select **Query emitter database**.
2. **Emitter query.** The modes table lists every recorded mode of the expected emitters, with a metrics row for modes, emitters, systems and ambiguous pairs. The **Data health** card reports duplicates, modes with few intercepts, estimated outliers, and records that are stale or of low source reliability. The **Spectral overlap** card plots the overlapping parameter boxes for the axis pair you choose (**RF × PW**, **RF × PRI** or **PRI × PW**), the top 25 overlaps by score or all of them, and an overlap matrix. Pick a pair for the **Pair drill-down**: its intercepts against both modes' bounds and a mini-map of the sites that host either system. Select **Prepare these records**.
3. **Prepare & export.** Tick the jobs, adjust them under **Job parameters** and select **Run selected jobs**. The results show before and after metrics, before and after box charts, the run log (with job versions), the remaining ambiguous pairs and the prepared table. **Analyst overrides** lets you correct a bound by hand. Then download:
   - **Download prepared CSV**, optionally gzip-compressed with **Compress CSV with gzip**.
   - **Download manifest (JSON)**, the provenance record. Enter a name under **Operator (optional)** to include it.
   - **Download run config (TOML)**, the same run for the command line.
   - **Download run report (HTML)**, a printable report that opens offline.
   - **Download mock MDF binary (placeholder)** for the aircraft you choose. It is a placeholder; compiling a real binary is out of scope.
4. **Replay & verify.** Upload a manifest under **Replay a manifest** to see what it recorded, then select **Replay run**. Or upload a TOML file under **Run a pipeline config** and select **Run config**. See [Replay and verify](#replay-and-verify).

Changing the exercise area, the EOBs, the query, a job or a parameter clears the preparation. The manifest records the `region_id`.

## Use SQL in the query step

Open **Custom SQL query** on the **Emitter query** screen. The query is sandboxed and read-only. It offers two tables and must return an `emitter_id` column.

- `emitters(emitter_id, label, designator, function, eob_id)`
- `modes(mode_id, emitter_id, designator, mode, rf_min_mhz, rf_max_mhz, pw_min_us, pw_max_us, pri_min_us, pri_max_us)`

Select **Run SQL**, then **Replace list** or **Add to list**. **Restore EOB query** returns to the emitters of the selected EOBs. The manifest records the SQL and the emitters it returned, so a replay uses exactly those emitters.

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

- **Flag stale or unreliable records.** Flags records last observed more than `max_age_days` (default 730) before the dataset's reference date, and records whose NATO admiralty code is worse than `min_reliability` (default C3; letter A–F for the source, digit 1–6 for the information).
- **Merge duplicate records.** Modes recorded twice (same emitter and mode name, from different registers) become one. The better record (source reliability, then recency) is kept, and a clearly better one replaces a stale or less reliable duplicate; otherwise the bounds are the union. Intercepts are remapped.
- **Remove outlier intercepts.** Drops intercepts beyond the interquartile-range fences (parameter `k`), then recomputes each mode's bounds from the rest.
- **Tighten parameter ranges.** Sets each mode's bounds to a percentile window of its intercepts (default P5–P95).
- **Mark ambiguities.** Flags pairs of modes from different systems whose RF, PW and PRI intervals all overlap. The score is the product of the three per-axis overlaps (0 to 1).
- **SPECTRA · AI deconfliction (simulated).** Proposes narrowing or flagging modes to resolve the remaining overlaps.

Each job shows its version. **Job parameters** holds one control per parameter, grouped by job, with the limits and help text the job declares; an invalid value is reported next to it and blocks the run. Jobs from [plugins](docs/plugins.md) appear in the same list with their own parameters. `python -m radar_rebels.cli jobs` lists every registered job.

SPECTRA is human-in-the-loop. It first shows staged progress, then a review table of recommendations (narrow or flag, confidence, rationale, expected effect). Each has an **Accept** checkbox, on by default for confidence of 0.75 or higher. Nothing changes until you select **Apply decisions**; rejected recommendations leave the data untouched. SPECTRA is a deterministic rule-based mock, not a model. The same input always gives the same recommendations.

## Analyst overrides

After a run, the **Analyst overrides** card lists the prepared modes. Edit any of the six bounds (RF, PW and PRI minimum and maximum), enter a **Reason** for each changed row and select **Apply overrides**. The run is repeated with the same jobs and SPECTRA decisions, and the overrides are applied last as the **Analyst overrides** step; the metrics, charts, run log and downloads include them. A missing reason or a minimum above its maximum is reported and nothing changes. **Clear overrides** removes them all.

## Provenance and headless runs

**Download manifest (JSON)** (schema `radar-rebels/manifest/v2`) records:

- `run_id`, `classification`, `created_utc`, `app_version`, `operator`
- `dataset`: version, seed, generator, reference date (`as_of`) and the sha256 of the data
- `scope`: region, EOB IDs, query origin, any custom SQL and the emitters it returned
- `config`: the complete run configuration, enough to replay the run
- `steps`: each job with its version, parameters, summary and before and after metrics
- `overrides`: each analyst override with its reason
- `metrics`: overall before and after
- `ai`: the recommendations, which were accepted and which rejected
- `outputs`: row count, columns and sha256 of the prepared CSV

**Download run report (HTML)** renders the same run as one printable page: the region map with the scope, before and after spectrum charts, the metrics, the run log and the overrides. It embeds everything and loads nothing from the network.

The same pipeline runs without the UI. **Download run config (TOML)** gives you the file for the current run, and [`pipelines/example.toml`](pipelines/example.toml) shows every option.

```sh
python -m radar_rebels.cli run pipelines/example.toml --out out/
python -m radar_rebels.cli jobs              # registered jobs and parameters (--json)
```

`run` writes `prepared.csv` and `manifest.json` to `out/`. `--operator NAME` and `--config-out FILE` (the normalised TOML) are optional. The command exits with code 2 on an invalid config. A config has a `[scope]` table, `[[steps]]` entries, an optional `[spectra]` table and optional `[[overrides]]`.

```toml
[scope]
eobs = ["EOB-N", "EOB-E"]

[[steps]]
job = "stale"
max_age_days = 730
min_reliability = "C3"

[[steps]]
job = "dedupe"

[[steps]]
job = "outliers"
k = 1.5

[[steps]]
job = "tighten"
percentiles = [5.0, 95.0]

[[steps]]
job = "ambiguity"

[spectra]
enabled = true
accept = "min_confidence"   # "all" | "none" | "min_confidence" | ["R01", "R03"]
min_confidence = 0.75

[[overrides]]
mode_id = "M-0001"
field = "rf_max_mhz"
value = 9050.0
reason = "Narrowed after analyst review"
```

## Replay and verify

A manifest is a reproducible claim: replaying it rebuilds the scope, jobs, parameters, accepted SPECTRA proposals and overrides, runs them on the current data and compares the SHA-256 of the prepared CSV with the recorded one.

- In the app, open **Replay & verify**. **Replay a manifest** shows the run, its region and EOBs, steps, accepted proposals, overrides and whether the dataset is the current one. **Replay run** shows **MATCH** or **MISMATCH**, both hashes, the differences and the before and after metrics, and offers the replayed CSV. **Run a pipeline config** runs an uploaded TOML file and offers its CSV and manifest.
- On the command line:

  ```sh
  python -m radar_rebels.cli replay out/manifest.json [--out replayed/] [--csv out/prepared.csv]
  ```

  It exits with 0 on a match, 1 on a mismatch and 2 when the manifest is invalid. `--csv` adds row-level differences.

A changed dataset or job version is reported as a difference. Manifests of schema v1 replay on a best-effort basis.

## Synthetic data

No real emitter parameters are used. Sites, EOBs, signal parameters and intercepts are invented by a seeded generator and use only broad, generic ranges. Only public system designators and names (for example SA-6, SA-11, S-400) appear.

The SQLite database `src/radar_rebels/assets/emitters.sqlite` is opened read-only. Its tables:

- `meta`: dataset version, seed, classification, generator and the reference date `as_of`.
- `systems` → `emitters` → `modes` → `intercepts`: a system has emitters (early warning, target acquisition, fire control, missile guidance); each emitter has modes with RF, PW and PRI ranges; each mode has intercepts. Some modes appear twice from different sources, and a few percent of intercepts are spurious outliers, so the jobs have something to do. Systems carry an antenna height and an engagement ceiling; modes carry a `last_observed` date and a `source_reliability` code, and some are stale or unreliable.
- `regions`: the four exercise areas with their map view and focus countries.
- `sites`: fictional positions on land, one per deployed system, inside the region's area. In the border regions they may lie on either side of the border.
- `eobs` and `eob_sites`: each region has its own EOBs. Systems, emitters, modes and intercepts are shared, so an EOB in any region queries the same mode catalogue. Some sites belong to two neighbouring EOBs.

| Region                       | `region_id`   | EOBs                              |
| ---------------------------- | ------------- | --------------------------------- |
| Germany                      | `germany`     | EOB-N, EOB-E, EOB-C, EOB-W, EOB-S |
| Kaliningrad border region    | `kaliningrad` | EOB-KG1, EOB-KG2                  |
| Romania                      | `romania`     | EOB-RO1, EOB-RO2                  |
| Baltic–Russian border region | `baltics`     | EOB-BA1, EOB-BA2                  |

Rebuild it, deterministically, from the repository root:

```sh
python tools/build_emitter_db.py
```

The app reads the data through a source layer. Set `RADAR_REBELS_SOURCE` to use another backend; every result is checked against the [emitter data contract](docs/data-contract.md).

## Offline deployment

The GitHub Actions workflow builds and tests the image, runs the app and the headless pipeline with networking disabled, and for a manual run produces a transferable Linux amd64 image and checksum. All runtime assets are included. A [browser test](docs/container.md#browser-test-offline-proof) drives every screen in headless Chromium, replays a downloaded manifest and opens the run report from disk, and fails on any request to another host. Every push to `main` also publishes the runtime image (`ghcr.io/fabian1heinrich/radar-rebels:<full-git-sha>`) and a Helm chart as an OCI artifact (`oci://ghcr.io/fabian1heinrich/charts/radar-rebels`) to GHCR. See [container and Helm instructions](docs/container.md) and the [chart](charts/radar-rebels).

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
