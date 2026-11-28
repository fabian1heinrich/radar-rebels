# radar-rebels

An offline Streamlit workspace for exercise EOBs and desktop electronic warfare reference libraries. **EOB workspace** brings the exercise area, prepared EOBs, custom SQL, result list and visualization onto one screen.

## Select and query an exercise

The workspace opens on Germany with both EOBs selected. Choose **Signal bench (lab)** to see RF carrier frequency against pulse width for the fictional generator channels returned by the query. Choose Germany, the Kaliningrad border region, Romania or the Baltic–Russian border region to see the queried fictional emitters on the corresponding local map. Geographical exercises contain identifiers, names, memberships and illustrative marker positions. The lab exercise has two prepared lists and five fictional generator channels.

| Exercise area | Prepared lists |
| --- | --- |
| Signal bench | LAB-A Timing bench and LAB-B Envelope bench |
| Germany | DE-A Linden and DE-B Oak |
| Kaliningrad border region | KG-A Amber and KG-B Glass |
| Romania | RO-A Willow and RO-B Reed |
| Baltic–Russian border region | BA-A Birch and BA-B Alder |

Changing the selected EOBs immediately queries their members. Shared emitters appear once. In a regional area, two selected lists produce six markers. In the lab, Timing bench alone returns Copper, Cobalt and Jade. Both rosters together return all five channels. The chart reads the saved pulse envelopes for those IDs and uses the same axis scales for every selection.

## Use a custom SQL query

Expand **Custom SQL query**. Each exercise has its own read-only table named `emitters`, with columns `emitter_id`, `label` and `eob_id`. Each row represents one list membership. SQL can select any emitter in the current exercise, including one outside the selected EOBs. Return a column named `emitter_id`.

For a complete manual list, choose **Replace list** and run the prefilled query.

```sql
SELECT DISTINCT emitter_id FROM emitters ORDER BY emitter_id;
```

For a two-channel lab example, use **Replace list** with the first query. Then use **Add to list** with the second. The chart changes from one shared area to two, and the register changes from two rows to three.

```sql
SELECT emitter_id FROM emitters WHERE label IN ('Copper', 'Cobalt');
```

```sql
SELECT emitter_id FROM emitters WHERE label = 'Jade';
```

**Restore EOB list** goes back to the prepared selection. Each exercise retains its current result as you navigate. Failed queries preserve the last successful list. All SQL runs against an in-memory copy of the current roster, using the saved [SQLite database](src/radar_rebels/assets/reference.sqlite) as its source. Both the [seed](src/radar_rebels/assets/reference.sql) and [regional maps](src/radar_rebels/assets/regions/) are bundled.

## Build a historical reference library

Open **Historical catalogue**, choose reading lists and select **Query public catalogue**. The default selection includes six Soviet-designed SAM systems. **Build from source** exports the published entries directly. **Choose library jobs** lets you consolidate aliases, flag single-source records, summarize names per publication and simulate an editorial review. With all six systems, alias consolidation takes 27 source-name occurrences to 18 index entries. The compiled database preserves each original spelling and source.

The **Museum collection** adds SA-2 Dvina, SA-3 Pechora and SA-13 Strela-10. For example, the Polish Aviation Museum dates Dvina’s introduction in Poland to 1963, Finland’s Anti-Aircraft Museum documents the Finnish name *ItO-79*, and the Czech Ministry of Defence identifies the Strela-10M variant as SA-13 Gopher. [Polish Aviation Museum](https://muzeumlotnictwa.pl/en/eksponaty/sa-75-dzwina-nato-sa-2-guideline-2/) · [Finnish Anti-Aircraft Museum](https://ilmatorjuntamuseo.fi/ilmatorjuntamuseo/kokoelman_helmet/pechoramissile/) · [Czech Ministry of Defence](https://www.mo.gov.cz/images/id_7001_8000/7420/crapa-en.pdf)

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
