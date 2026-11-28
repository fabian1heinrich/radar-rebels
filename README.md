# radar-rebels

An offline Streamlit proof of concept for an electronic warfare mission-data exercise. A selected EOB supplies the expected emitter IDs. The local query returns a dataframe, jobs prepare those rows, and the download contains the prepared dataframe.

## Run an exercise

1. Open **EOB scope**. Choose Germany, the Kaliningrad border region, Romania, the Baltic–Russian border region or **Signal bench (lab)**. Select one or more EOBs. The regional map and expected emitter list show the selection.
2. Select **Query emitter database**. The app fetches the selected EOB memberships from its bundled SQLite register. Each row carries the emitter ID, name, EOB and either the regional register metadata or the lab measurements. The bench query also displays RF carrier frequency against pulse width.
3. Select **Prepare these records**. Choose jobs and run them. With both German EOBs selected, merging the eight source rows produces six emitters and preserves the two shared memberships. Clearing all jobs lets you pass the source rows through. **Echo Prism** simulates a membership review.
4. Inspect the prepared dataframe and select **Download CSV**. The UTF-8 CSV contains the displayed rows and columns. **Compress CSV with gzip** offers the same data in a smaller file. In **German Air Force aircraft**, choose a label for the separate **Download mock binary (2 MB)** file. Its payload is exactly 2,000,000 zero bytes.

On the signal bench, the preparation view plots RF against pulse width for the queried channels. After a job runs, a second chart shows the prepared dataframe on the same axes. **Mean of two runs** averages each channel’s corresponding lower and upper bounds. With all five channels, the initial readings have three overlapping pairs, the mean has two, and **Use repeat run** has one. Each chart shows the shared intervals and the median span on each axis. The regional views display the same five-channel lab example alongside the roster workflow.

## Use SQL in the query step

Open **Custom SQL query** on the **Emitter query** screen. The read-only table `emitters(emitter_id, label, eob_id)` contains all memberships in the current exercise area. To fetch the complete list manually, choose **Replace list** and run the prefilled query.

```sql
SELECT DISTINCT emitter_id FROM emitters ORDER BY emitter_id;
```

For a lab example, replace the result with Copper and Cobalt, then choose **Add to list** and query Jade.

```sql
SELECT emitter_id FROM emitters WHERE label IN ('Copper', 'Cobalt');
```

```sql
SELECT emitter_id FROM emitters WHERE label = 'Jade';
```

SQL selects emitter IDs. Replace retrieves their memberships in the area. Add appends the memberships of new IDs. **Restore EOB query** fetches the records from the selected EOBs again. Changing scope clears the query and its preparation. Changing the query rows or selected jobs clears the previous download.

The [source database](src/radar_rebels/assets/reference.sqlite), its [reproducible seed](src/radar_rebels/assets/reference.sql), regional maps and both fictional bench runs ship with the app. The database also retains the previously collected public historical references.

## Offline deployment

The GitHub Actions workflow builds and tests the image. A manual run produces a transferable Linux amd64 image and checksum. All runtime assets are included. [Container and Kubernetes instructions](docs/container.md)

The four regional maps use Natural Earth geography. The Geist typeface ships under the SIL Open Font License. [Map sources](src/radar_rebels/assets/map-sources.md) · [Font license](src/radar_rebels/static/Geist-OFL.txt)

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
