# Pipeline job plugins

The data-preparation pipeline (`radar_rebels.pipeline`) runs registered jobs in a fixed
execution order. Built-in jobs and plugin jobs use the same registry, so a plugin job
shows up in the app's job list, in `python -m radar_rebels.cli jobs`, in run configs
(TOML) and in manifests, and it can be replayed like any other job.

All data is SYNTHETIC / UNCLASSIFIED.

## Writing a job

A job is a function `fn(modes, intercepts, *, <params>) -> StepOutput`:

- `modes` has one row per emitter mode (the columns of `emitter_db.query_modes`, plus
  any columns added by earlier jobs). `intercepts` has one row per intercept
  (`intercept_id, mode_id, rf_mhz, pw_us, pri_us, amplitude_dbm`).
- Return `StepOutput(modes, intercepts, summary, details)`: the new tables, a
  one-sentence summary for the run log and a `details` DataFrame for drill-down.
- Do not modify the inputs in place; return copies.
- Be deterministic. A replay compares the SHA-256 of the prepared CSV, so the same
  input and parameters must give byte-identical output.
- To read run-level facts, add a keyword parameter `context`. It is a mapping with
  `as_of`, the dataset reference date (ISO date).

Register it with `@register_job`:

```python
from radar_rebels.pipeline import Param, StepOutput, register_job


@register_job(
    "drop_sparse",  # key: used in TOML, manifests, UI keys
    "Drop modes with too few intercepts",  # name shown in the app and the run log
    "Removes modes backed by fewer intercepts than the minimum.",
    params=(
        Param(
            "min_intercepts",
            "int",
            5,
            "Minimum intercepts",
            help="Modes with fewer intercepts are dropped.",
            min=0,
            max=1000,
            step=1,
        ),
    ),
    order=25,  # execution position, see below
    version="1",  # bump when the output changes for the same input
)
def drop_sparse(modes, intercepts, *, min_intercepts=5): ...
```

A complete example is in [`examples/plugins/rr_example_jobs.py`](../examples/plugins/rr_example_jobs.py).

### Execution order

Jobs run in ascending `order`, whatever order a config lists them in:

| order | job |
|---|---|
| 5 | `stale`: flag stale or unreliable records |
| 10 | `dedupe`: merge duplicate records |
| 20 | `outliers`: remove outlier intercepts |
| 30 | `tighten`: tighten parameter ranges |
| 40 | `ambiguity`: mark ambiguities |
| 90 | `spectra`: simulated AI deconfliction (operator review) |
| last | analyst overrides (not a job; see `[[overrides]]` in the run config) |

If a job that runs after `ambiguity` changes the bounds, the ambiguity columns are
recomputed automatically.

### Parameters

`Param(key, kind, default, label, help="", min=None, max=None, step=None, choices=None)`

| kind | value | notes |
|---|---|---|
| `float` | number | `min` / `max` / `step` |
| `int` | whole number | `min` / `max` / `step` |
| `bool` | `true` / `false` | |
| `choice` | one of `choices` | |
| `range` | `(lo, hi)` pair, `lo < hi` | `min` / `max` bound both ends; TOML `key = [lo, hi]` |

`validate_params(job_key, params)` coerces values, fills defaults and raises
`ValueError` for unknown parameters or out-of-range values. The app renders its
controls from this metadata.

## Loading plugins

Plugins are discovered once, when `radar_rebels.pipeline` is imported:

1. **Entry points** in the group `radar_rebels.jobs`. In the plugin's `pyproject.toml`:

   ```toml
   [project.entry-points."radar_rebels.jobs"]
   example = "rr_example_jobs"
   ```

2. **Environment variable** `RADAR_REBELS_JOB_MODULES`: comma-separated module names
   to import, for example:

   ```sh
   PYTHONPATH=examples/plugins RADAR_REBELS_JOB_MODULES=rr_example_jobs \
       python -m radar_rebels.cli jobs
   ```

A plugin that fails to import or to register (for example because its key is already
taken by another module) is skipped with a `RuntimeWarning`; the app keeps working.
`python -m radar_rebels.cli jobs` lists every job with its version, order, origin and
parameters, and reports skipped plugins.

## Using a plugin job in a run config

```toml
[[steps]]
job = "drop_sparse"
min_intercepts = 10
```

The manifest records the job's key, version and parameters. Replaying a manifest needs
the same plugin installed; otherwise `replay` exits with code 2 and names the missing
job.
