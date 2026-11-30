import pytest

from radar_rebels import emitter_db
from radar_rebels.roster_query import RosterQueryError, select_ids

EOBS = ["EOB-N", "EOB-E"]
EMITTERS = emitter_db.emitters(EOBS)
MODES = emitter_db.query_modes(EOBS)


def ids(statement):
    return select_ids(statement, EMITTERS, MODES)


def test_selects_from_emitters_and_modes():
    everything = ids("SELECT DISTINCT emitter_id FROM emitters ORDER BY emitter_id")
    assert everything == tuple(sorted(EMITTERS.emitter_id))
    high = ids("SELECT DISTINCT emitter_id FROM modes WHERE rf_min_mhz > 8000")
    assert set(high) == set(MODES[MODES.rf_min_mhz > 8000].emitter_id)
    first = EMITTERS.iloc[0]
    assert ids(
        f"SELECT * FROM emitters WHERE lower(label) = lower('{first.label}')"
    ) == (first.emitter_id,)
    memberships = ids(f"SELECT emitter_id FROM emitters WHERE eob_id = '{EOBS[0]}'")
    assert set(memberships) <= set(everything)


@pytest.mark.parametrize(
    "statement",
    [
        "",
        "DELETE FROM emitters",
        "SELECT * FROM systems",
        "SELECT name AS emitter_id FROM pragma_table_info('emitters')",
        "SELECT label FROM emitters",
        "SELECT 'unknown' AS emitter_id",
        "SELECT emitter_id FROM emitters; SELECT 1",
        "SELECT emitter_id, emitter_id FROM modes",
        "ATTACH DATABASE 'x.db' AS x",
        "SELECT load_extension('x')",
    ],
)
def test_invalid_or_unsafe_statements_are_rejected(statement):
    with pytest.raises(RosterQueryError):
        ids(statement)


def test_row_limit_asks_for_distinct():
    with pytest.raises(RosterQueryError, match="DISTINCT"):
        ids(" UNION ALL ".join(["SELECT emitter_id FROM modes"] * 7))
