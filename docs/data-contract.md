# Emitter data contract

The app reads all emitter data through one small interface, so the bundled
synthetic database can be swapped for another backend without touching the UI,
the pipeline or the CLI.

```
app / pipeline / cli ──> radar_rebels.emitter_db  (stable facade, validates)
                                │
                                └──> radar_rebels.sources.get_source()
                                        ├── SQLiteSource (bundled emitters.sqlite)
                                        ├── SQLiteSource (another file)
                                        └── your backend (implements EmitterSource)
```

Everything in this repository is **SYNTHETIC / UNCLASSIFIED**. Connecting a real
or classified emitter database is out of scope here: that belongs in a separate,
accredited deployment that implements this contract outside this repo.

## Choosing the source

Set the environment variable `RADAR_REBELS_SOURCE`:

| Value | Source |
|---|---|
| unset or empty | the bundled `src/radar_rebels/assets/emitters.sqlite` |
| `sqlite:///abs/path/emitters.sqlite` | another SQLite file with the same schema (absolute path, percent-encode spaces as `%20`) |
| anything else | `ValueError` naming the supported schemes |

A missing SQLite file raises `FileNotFoundError`. SQLite files are always opened
read-only and immutable (`?mode=ro&immutable=1`). The source is cached per
value of the variable; `radar_rebels.sources.reset_source()` clears the cache
(tests, or after replacing a file in place).

To build a compatible SQLite file, start from `tools/build_emitter_db.py`, which
defines the schema and its `CHECK` constraints.

## Implementing another backend

Implement the `radar_rebels.sources.base.EmitterSource` protocol (structural
typing: no base class needed) and return it from `get_source()` by adding a
scheme to `radar_rebels/sources/__init__.py`. Each method returns a pandas
DataFrame with at least the listed columns; the facade validates the frame,
then keeps exactly the contract columns in contract order (extra columns are
dropped). Empty inputs return empty frames that still have the columns.

| Method | One row per | Columns (`*_COLUMNS` in `sources/base.py`) |
|---|---|---|
| `regions()` | region, in display order | `region_id, label, center_lat, center_lon, zoom, focus_countries` (tuple of ADM0_A3 country codes), `eob_count` |
| `eobs(region_id=None)` | EOB, in display order, of one region when given | `eob_id, label, description, site_count, system_count, region_id` |
| `sites(eob_ids=None, *, region_id=None)` | site in any of the EOBs (None: all), sorted by `site_id`; `region_id` narrows further | `site_id, label, system_id, designator, system_name, category, lat, lon, threat_range_km, eob_ids, region_id, antenna_height_m, max_altitude_m` |
| `emitters(eob_ids)` | emitter whose system has a site in the EOBs | `emitter_id, system_id, designator, function, label, site_count, eob_ids` |
| `query_modes(eob_ids, emitter_ids=None)` | mode of those emitters, sorted by system, emitter, mode, source, mode_id | `mode_id, emitter_id, system_id, designator, label, function, mode, source, revision, rf_min_mhz, rf_max_mhz, pw_min_us, pw_max_us, pri_min_us, pri_max_us, erp_dbw, scan, site_count, eob_ids, last_observed, source_reliability` |
| `intercepts(mode_ids)` | intercept of those modes, by `intercept_id` | `intercept_id, mode_id, rf_mhz, pw_us, pri_us, amplitude_dbm` |
| `dataset_info()` | – | dict of strings with at least `dataset_version, classification, as_of, sha256` |

`eob_ids` columns hold a tuple of the requested EOBs (in EOB display order) that
contain the site or emitter. Records of the same emitter and mode name from
different registers are separate rows; the pipeline's dedupe job merges them.

`dataset_info()['sha256']` identifies the exact data behind a run and is written
into every manifest; for SQLite it is the SHA-256 of the file. A backend
without a file must return a stable content hash of the data it serves.

### Units

| Quantity | Unit / format |
|---|---|
| RF (`rf_*_mhz`) | MHz |
| pulse width (`pw_*_us`), PRI (`pri_*_us`) | µs |
| ERP (`erp_dbw`) / amplitude (`amplitude_dbm`) | dBW / dBm |
| `threat_range_km` | km (0 for early-warning radars: no engagement ring) |
| `antenna_height_m`, `max_altitude_m` | m (antenna height above ground; engagement ceiling) |
| `lat`, `lon`, `center_*` | degrees WGS84 |
| `last_observed`, `as_of` | ISO date `YYYY-MM-DD` |
| `source_reliability` | NATO admiralty code: letter A–F (source reliability) + digit 1–6 (information credibility), e.g. `B2` |

A record counts as stale when `last_observed` lies more than 730 days before
`as_of`, and as low reliability when its letter is D–F or its digit is 4–6.

## Validation rules

`radar_rebels.sources.validation` checks every frame the facade returns, in pure
pandas. It collects all problems and raises one `DataContractError` whose
`issues` list names each of them (frame, column, problem, row count and example
IDs), so a new backend can be fixed in one pass.

- Every contract column is present and has no missing values.
- Count and ID columns (`revision`, `site_count`, `system_count`, `eob_count`,
  `intercept_id`) have an integer dtype; measurements have a numeric dtype and
  are finite.
- Text columns hold non-empty strings.
- `eob_ids` and `focus_countries` are non-empty tuples of strings (not lists).
- Each frame's ID column (`region_id`, `eob_id`, `site_id`, `emitter_id`,
  `mode_id`, `intercept_id`) is unique.
- `rf_min_mhz < rf_max_mhz`, `pw_min_us < pw_max_us`, `pri_min_us < pri_max_us`.
- Positive: all mode bounds, intercept `rf_mhz`, `pw_us`, `pri_us`, `revision`,
  emitter and mode `site_count`, `antenna_height_m`, `max_altitude_m`, `zoom`.
  Non-negative: `threat_range_km`, EOB and region counts.
- `lat` / `center_lat` within ±90, `lon` / `center_lon` within ±180.
- `last_observed` is a valid ISO calendar date; `source_reliability` matches
  `[A-F][1-6]`.
- `dataset_info()` has the required keys, string values and an ISO `as_of`.

Empty frames only need the columns. Run the checks on your own frames with
`validation.check_frame(kind, frame)` (returns the issues) or
`validation.validate_frame(kind, frame)` (raises), where `kind` is one of
`regions, eobs, sites, emitters, modes, intercepts`.

## Testing a backend

`tests/test_sources.py` shows the pattern: point `RADAR_REBELS_SOURCE` at the
backend (or monkeypatch `emitter_db.get_source`), call `reset_source()`, and run
the facade functions. Any contract break surfaces as a `DataContractError`.
