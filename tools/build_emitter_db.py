"""Build the synthetic emitter database (emitters.sqlite) deterministically.

Usage: .venv/bin/python tools/build_emitter_db.py [OUTPUT]

Everything here is SYNTHETIC: signal parameters are generic, invented magnitudes and
are not tuned to any real system. Only public system designators and names are used.
"""

import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

SEED = 20260611
DATASET_VERSION = "1.1"
GENERATED_ON = "2026-06-11"
# Reference date for data age; records last observed more than STALE_AFTER_DAYS
# before it count as stale.
AS_OF = "2026-06-11"
STALE_AFTER_DAYS = 730
CLASSIFICATION = "SYNTHETIC / UNCLASSIFIED"
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parents[1] / "src/radar_rebels/assets/emitters.sqlite"
)

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE systems (
    system_id TEXT PRIMARY KEY,
    designator TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    threat_range_km REAL NOT NULL CHECK (threat_range_km >= 0),
    antenna_height_m REAL NOT NULL CHECK (antenna_height_m > 0),
    max_altitude_m REAL NOT NULL CHECK (max_altitude_m > 0)
);
CREATE TABLE emitters (
    emitter_id TEXT PRIMARY KEY,
    system_id TEXT NOT NULL REFERENCES systems (system_id),
    function TEXT NOT NULL,
    label TEXT NOT NULL
);
CREATE TABLE modes (
    mode_id TEXT PRIMARY KEY,
    emitter_id TEXT NOT NULL REFERENCES emitters (emitter_id),
    mode TEXT NOT NULL,
    source TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    rf_min_mhz REAL NOT NULL CHECK (rf_min_mhz > 0),
    rf_max_mhz REAL NOT NULL,
    pw_min_us REAL NOT NULL CHECK (pw_min_us > 0),
    pw_max_us REAL NOT NULL,
    pri_min_us REAL NOT NULL CHECK (pri_min_us > 0),
    pri_max_us REAL NOT NULL,
    erp_dbw REAL NOT NULL CHECK (erp_dbw > 0),
    scan TEXT NOT NULL,
    last_observed TEXT NOT NULL
        -- Calendar check without date(): older SQLite builds (e.g. Debian's 3.40)
        -- return '2026-02-30' unchanged instead of normalising it.
        CHECK (
            last_observed GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
            AND CAST(substr(last_observed, 6, 2) AS INTEGER) BETWEEN 1 AND 12
            AND CAST(substr(last_observed, 9, 2) AS INTEGER) BETWEEN 1 AND
                CASE CAST(substr(last_observed, 6, 2) AS INTEGER)
                    WHEN 2 THEN CASE
                        WHEN CAST(substr(last_observed, 1, 4) AS INTEGER) % 400 = 0 THEN 29
                        WHEN CAST(substr(last_observed, 1, 4) AS INTEGER) % 100 = 0 THEN 28
                        WHEN CAST(substr(last_observed, 1, 4) AS INTEGER) % 4 = 0 THEN 29
                        ELSE 28 END
                    WHEN 4 THEN 30 WHEN 6 THEN 30 WHEN 9 THEN 30 WHEN 11 THEN 30
                    ELSE 31 END
        ),
    source_reliability TEXT NOT NULL CHECK (source_reliability GLOB '[A-F][1-6]'),
    CHECK (rf_min_mhz < rf_max_mhz),
    CHECK (pw_min_us < pw_max_us),
    CHECK (pri_min_us < pri_max_us)
);
CREATE TABLE intercepts (
    intercept_id INTEGER PRIMARY KEY,
    mode_id TEXT NOT NULL REFERENCES modes (mode_id),
    rf_mhz REAL NOT NULL CHECK (rf_mhz > 0),
    pw_us REAL NOT NULL CHECK (pw_us > 0),
    pri_us REAL NOT NULL CHECK (pri_us > 0),
    amplitude_dbm REAL NOT NULL
);
CREATE TABLE sites (
    site_id TEXT PRIMARY KEY,
    system_id TEXT NOT NULL REFERENCES systems (system_id),
    label TEXT NOT NULL,
    lat REAL NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lon REAL NOT NULL CHECK (lon BETWEEN -180 AND 180)
);
CREATE TABLE regions (
    region_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE,
    label TEXT NOT NULL,
    center_lat REAL NOT NULL,
    center_lon REAL NOT NULL,
    zoom REAL NOT NULL CHECK (zoom > 0),
    focus_countries TEXT NOT NULL
);
CREATE TABLE eobs (
    eob_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE,
    label TEXT NOT NULL,
    description TEXT NOT NULL,
    region_id TEXT NOT NULL REFERENCES regions (region_id)
);
CREATE TABLE eob_sites (
    eob_id TEXT NOT NULL REFERENCES eobs (eob_id),
    site_id TEXT NOT NULL REFERENCES sites (site_id),
    PRIMARY KEY (eob_id, site_id)
);
CREATE INDEX emitters_system ON emitters (system_id);
CREATE INDEX modes_emitter ON modes (emitter_id);
CREATE INDEX intercepts_mode ON intercepts (mode_id);
CREATE INDEX sites_system ON sites (system_id);
CREATE INDEX eob_sites_site ON eob_sites (site_id);
CREATE INDEX eobs_region ON eobs (region_id);
"""

# (system_id, designator, name, category, illustrative threat range in km)
SYSTEMS = [
    ("sa6", "SA-6", "2K12 Kub", "Medium-range SAM", 35.0),
    ("sa8", "SA-8", "9K33 Osa", "SHORAD", 12.0),
    ("sa11", "SA-11", "9K37 Buk", "Medium-range SAM", 40.0),
    ("sa13", "SA-13", "9K35 Strela-10", "SHORAD", 10.0),
    ("sa15", "SA-15", "9K331 Tor", "SHORAD", 12.0),
    ("sa17", "SA-17", "9K317 Buk-M2", "Medium-range SAM", 45.0),
    ("sa22", "SA-22", "96K6 Pantsir-S1", "SHORAD", 15.0),
    ("sa20", "SA-20", "S-300PMU2", "Long-range SAM", 200.0),
    ("sa21", "SA-21", "S-400", "Long-range SAM", 250.0),
    ("ewv", "EW-V", "EW radar (VHF)", "Early warning", 0.0),
    ("ews", "EW-S", "EW radar (S-band)", "Early warning", 0.0),
]

# Synthetic per-category ranges for the antenna height (m) and the engagement
# ceiling (m) of a system: illustrative orders of magnitude, not real values.
CATEGORY_PROFILES = {
    "SHORAD": ((4.0, 9.0), (3000.0, 6000.0)),
    "Medium-range SAM": ((6.0, 14.0), (12000.0, 22000.0)),
    "Long-range SAM": ((15.0, 30.0), (25000.0, 30000.0)),
    "Early warning": ((18.0, 35.0), (30000.0, 30000.0)),
}

TA, FC, MG, EW = (
    "Target acquisition",
    "Fire control",
    "Missile guidance",
    "Early warning",
)

# (emitter_id, system_id, function)
EMITTERS = [
    ("SA6-TA", "sa6", TA),
    ("SA6-FC", "sa6", FC),
    ("SA6-MG", "sa6", MG),
    ("SA8-TA", "sa8", TA),
    ("SA8-FC", "sa8", FC),
    ("SA11-TA", "sa11", TA),
    ("SA11-FC", "sa11", FC),
    ("SA11-MG", "sa11", MG),
    ("SA13-TA", "sa13", TA),
    ("SA13-FC", "sa13", FC),
    ("SA15-TA", "sa15", TA),
    ("SA15-FC", "sa15", FC),
    ("SA17-TA", "sa17", TA),
    ("SA17-FC", "sa17", FC),
    ("SA17-MG", "sa17", MG),
    ("SA22-TA", "sa22", TA),
    ("SA22-FC", "sa22", FC),
    ("SA20-TA", "sa20", TA),
    ("SA20-FC", "sa20", FC),
    ("SA20-MG", "sa20", MG),
    ("SA21-TA", "sa21", TA),
    ("SA21-FC", "sa21", FC),
    ("SA21-MG", "sa21", MG),
    ("EWV-1", "ewv", EW),
    ("EWS-1", "ews", EW),
]

# (emitter_id, code, mode name, rf MHz, pw us, pri us, erp dBW, scan): synthetic centres.
# Several modes of different systems are deliberately clustered to create ambiguity.
# Round 3 moved two RF centres so that every EOB keeps a narrowable overlap that does
# not depend on how dedupe resolves the Register B duplicates (only these two modes'
# intercepts and bounds changed; all other values are unchanged):
#   SA22-TA-ACQ 4650 -> 6020 MHz: grazes SA11-TA-ACQ (EOB-E, -W, -KG2, -RO2, -BA2)
#   SA17-MG-GDN 12600 -> 13220 MHz: grazes SA6-MG-GDN (EOB-E, -S, -RO1, -BA1)
MODES = [
    ("SA6-TA", "SRCH", "Search", 2850, 24, 3300, 84, "Circular"),
    ("SA6-TA", "ACQ", "Acquisition", 2910, 12, 1800, 80, "Sector"),
    ("SA6-FC", "TRK", "Track", 9400, 1.2, 480, 76, "Conical"),
    ("SA6-FC", "ILL", "Illumination", 9650, 0.6, 260, 72, "Conical"),
    ("SA6-MG", "GDN", "Guidance", 13400, 5.5, 1100, 58, "Electronic"),
    ("SA6-MG", "UPL", "Uplink", 13650, 2.1, 700, 55, "Electronic"),
    ("SA8-TA", "SRCH", "Search", 5150, 6, 2000, 74, "Circular"),
    ("SA8-TA", "ACQ", "Acquisition", 5320, 3, 1250, 70, "Sector"),
    ("SA8-FC", "TRK", "Track", 15150, 0.4, 220, 66, "Conical"),
    ("SA8-FC", "ENG", "Engage", 14300, 0.9, 330, 64, "Track-while-scan"),
    ("SA11-TA", "SRCH", "Search", 5600, 8, 1500, 80, "Circular"),
    ("SA11-TA", "ACQ", "Acquisition", 6100, 4, 950, 77, "Sector"),
    ("SA11-FC", "TRK", "Track", 10300, 3.2, 900, 79, "Track-while-scan"),
    ("SA11-FC", "ENG", "Engage", 10850, 1.8, 600, 75, "Conical"),
    ("SA11-MG", "GDN", "Guidance", 16300, 7, 1300, 60, "Electronic"),
    ("SA11-MG", "UPL", "Uplink", 16750, 3.5, 820, 58, "Electronic"),
    ("SA13-TA", "SRCH", "Search", 7017, 14, 2400, 72, "Circular"),
    ("SA13-TA", "ACQ", "Acquisition", 7550, 7, 1500, 68, "Sector"),
    ("SA13-FC", "TRK", "Track", 14930, 0.38, 215, 63, "Conical"),
    ("SA13-FC", "RNG", "Ranging", 17100, 0.25, 150, 60, "Conical"),
    ("SA15-TA", "SRCH", "Search", 12100, 0.8, 350, 76, "Electronic"),
    ("SA15-TA", "ACQ", "Acquisition", 11300, 1.6, 520, 74, "Electronic"),
    ("SA15-FC", "TRK", "Track", 9536, 1.15, 490, 73, "Track-while-scan"),
    ("SA15-FC", "ENG", "Engage", 8700, 2.4, 700, 71, "Electronic"),
    ("SA17-TA", "SRCH", "Search", 7120, 13.5, 2450, 83, "Circular"),
    ("SA17-TA", "ACQ", "Acquisition", 6600, 9, 1700, 80, "Sector"),
    ("SA17-FC", "TRK", "Track", 15370, 0.42, 225, 78, "Track-while-scan"),
    ("SA17-FC", "ENG", "Engage", 14700, 0.7, 310, 76, "Electronic"),
    ("SA17-MG", "GDN", "Guidance", 13220, 5, 1000, 57, "Electronic"),
    ("SA17-MG", "UPL", "Uplink", 12950, 2.8, 640, 54, "Electronic"),
    ("SA22-TA", "SRCH", "Search", 5519, 8.3, 1520, 82, "Electronic"),
    ("SA22-TA", "ACQ", "Acquisition", 6020, 4.5, 1100, 79, "Electronic"),
    ("SA22-FC", "TRK", "Track", 12080, 0.82, 345, 74, "Track-while-scan"),
    ("SA22-FC", "ENG", "Engage", 11700, 1.3, 430, 72, "Electronic"),
    ("SA20-TA", "SRCH", "Search", 3320, 32, 3650, 92, "Sector"),
    ("SA20-TA", "ACQ", "Acquisition", 3600, 16, 2200, 90, "Electronic"),
    ("SA20-FC", "TRK", "Track", 8300, 2.8, 780, 88, "Electronic"),
    ("SA20-FC", "ENG", "Engage", 8950, 1.5, 520, 86, "Electronic"),
    ("SA20-MG", "GDN", "Guidance", 10600, 4.4, 980, 64, "Electronic"),
    ("SA20-MG", "UPL", "Uplink", 11050, 2.2, 650, 62, "Electronic"),
    ("SA21-TA", "SRCH", "Search", 2650, 40, 4200, 96, "Electronic"),
    ("SA21-TA", "ACQ", "Acquisition", 3000, 20, 2600, 94, "Electronic"),
    ("SA21-FC", "ENG", "Engage", 10280, 3.1, 920, 92, "Electronic"),
    ("SA21-FC", "TRK", "Track", 9150, 1.9, 610, 90, "Electronic"),
    ("SA21-MG", "GDN", "Guidance", 13900, 6.2, 1250, 66, "Electronic"),
    ("SA21-MG", "UPL", "Uplink", 14400, 3.0, 780, 63, "Electronic"),
    ("EWV-1", "SRCH", "Search", 185, 45, 8200, 96, "Circular"),
    ("EWV-1", "LR", "Long-range search", 240, 58, 9500, 98, "Circular"),
    ("EWS-1", "SRCH", "Search", 3300, 28, 3550, 90, "Circular"),
    ("EWS-1", "HI", "High-rate search", 3150, 10, 1900, 88, "Circular"),
]

# Modes that are recorded a second time by "Register B".
DUPLICATES = [
    ("SA6-FC", "TRK"),
    ("SA11-TA", "SRCH"),
    ("SA13-TA", "SRCH"),
    ("SA15-TA", "SRCH"),
    ("SA17-FC", "TRK"),
    ("SA20-TA", "SRCH"),
]

# Provenance of each duplicated mode as ((Register A), (Register B)), each given as
# (admiralty reliability code, days before AS_OF it was last observed). The pairs
# give the dedupe step a real choice: in four pairs one record is clearly better
# (a better reliability letter, or the other one is stale): two Register B records
# are newer and more reliable, two are older and worse. In the last two pairs the
# letters match and neither is stale, so dedupe falls back to the union: one
# Register B record is newer but less credible, one more credible but older.
DUPLICATE_PROVENANCE = {
    ("SA6-FC", "TRK"): (("C3", 410), ("B2", 58)),  # B newer and more reliable
    ("SA11-TA", "SRCH"): (("B2", 95), ("D4", 905)),  # B older (stale) and worse
    ("SA13-TA", "SRCH"): (("C3", 540), ("B2", 41)),  # B newer and more reliable
    ("SA15-TA", "SRCH"): (("B2", 120), ("C4", 610)),  # B older and worse
    ("SA17-FC", "TRK"): (("B2", 300), ("B3", 33)),  # B newer but less credible
    ("SA20-TA", "SRCH"): (("C3", 88), ("C2", 655)),  # B more credible but older
}
# Further stale records (beyond the stale Register B record above). Together they
# reach every EOB: SA-22 is in all but EOB-RO1, which has SA-6 and EW-V.
STALE_MODES = {"SA22-FC-ENG", "SA6-TA-ACQ", "EWV-1-LR", "SA13-FC-RNG", "SA20-MG-UPL"}
# Further low-reliability records (letter D-F or digit 4-6); SA-17 covers EOB-RO1.
LOW_RELIABILITY_MODES = {"SA22-TA-ACQ": "D3", "SA17-MG-UPL": "C5", "EWS-1-HI": "E2"}
# Codes of the ordinary records: mostly B2 / C2 / C3.
COMMON_RELIABILITY = {
    "B2": 0.35,
    "C2": 0.25,
    "C3": 0.2,
    "B3": 0.1,
    "A2": 0.05,
    "C1": 0.05,
}

REGIONS = [
    ("germany", 1, "Germany", 51.2, 10.4, 5.3, "DEU"),
    ("kaliningrad", 2, "Kaliningrad border region", 54.6, 21.3, 6.6, "RUS,POL,LTU"),
    ("romania", 3, "Romania", 45.9, 25.0, 5.8, "ROU"),
    ("baltics", 4, "Baltic-Russian border region", 57.4, 26.0, 5.6, "EST,LVA,LTU"),
]

# (eob_id, position, label, description, region_id)
EOBS = [
    (
        "EOB-N",
        1,
        "Northern Plain",
        "Fictional laydown across the north German lowlands.",
        "germany",
    ),
    (
        "EOB-E",
        2,
        "Eastern Corridor",
        "Fictional laydown along the eastern approaches.",
        "germany",
    ),
    (
        "EOB-C",
        3,
        "Central Highlands",
        "Fictional laydown over the central uplands.",
        "germany",
    ),
    (
        "EOB-W",
        4,
        "Western Range",
        "Fictional laydown covering the Rhine and Ruhr regions.",
        "germany",
    ),
    (
        "EOB-S",
        5,
        "Southern Range",
        "Fictional laydown across the southern states.",
        "germany",
    ),
    (
        "EOB-KG1",
        6,
        "Pregolya Lowlands",
        "Fictional laydown over the western lowlands of the Kaliningrad region.",
        "kaliningrad",
    ),
    (
        "EOB-KG2",
        7,
        "Neman and Suwalki Uplands",
        "Fictional laydown across the eastern uplands of the Kaliningrad region.",
        "kaliningrad",
    ),
    (
        "EOB-RO1",
        8,
        "Transylvanian Basin",
        "Fictional laydown across the western and central Romanian basin.",
        "romania",
    ),
    (
        "EOB-RO2",
        9,
        "Southern Plain",
        "Fictional laydown over the southern and eastern Romanian plains.",
        "romania",
    ),
    (
        "EOB-BA1",
        10,
        "Lithuanian-Latvian Lowlands",
        "Fictional laydown over the southern Baltic lowlands.",
        "baltics",
    ),
    (
        "EOB-BA2",
        11,
        "Vidzeme and South Estonia",
        "Fictional laydown across the northern Baltic uplands.",
        "baltics",
    ),
]

# Rough (lat_min, lat_max, lon_min, lon_max) of each EOB's German region.
EOB_BOXES = {
    "EOB-N": (52.2, 54.6, 7.0, 13.5),
    "EOB-E": (50.8, 52.8, 11.8, 14.5),
    "EOB-C": (49.6, 51.5, 8.0, 12.0),
    "EOB-W": (49.3, 52.4, 6.4, 8.6),
    "EOB-S": (47.7, 49.8, 8.0, 13.5),
    "EOB-KG1": (54.0, 55.0, 20.6, 22.4),
    "EOB-KG2": (53.95, 55.0, 21.8, 23.5),
    "EOB-RO1": (44.4, 47.6, 22.0, 25.0),
    "EOB-RO2": (44.2, 47.4, 24.6, 27.5),
    "EOB-BA1": (55.5, 57.2, 21.7, 26.4),
    "EOB-BA2": (56.4, 59.0, 24.8, 27.1),
}

# Hand-simplified Germany outline shrunk inward (at least ~20 km from the border),
# as (lon, lat) vertices.
GERMANY_CORE = [
    (8.9, 54.35), (9.5, 54.6), (10.2, 54.35), (12.0, 54.1), (13.6, 53.8),
    (14.2, 52.8), (14.3, 52.0), (14.5, 51.5), (14.4, 51.0), (13.8, 50.8),
    (12.9, 50.5), (12.3, 50.3), (12.6, 49.3), (13.2, 48.8), (13.0, 48.4),
    (11.8, 47.8), (10.5, 47.8), (8.0, 47.9), (8.1, 48.5), (8.3, 49.2),
    (7.4, 49.35), (6.8, 49.5), (6.6, 50.2), (6.5, 51.3), (7.0, 51.7),
    (7.4, 52.2), (7.3, 52.9), (7.7, 53.35), (8.3, 53.5), (8.9, 53.7),
]  # fmt: skip

# Conservative land polygons (lon, lat) of the other regions' areas, shrunk away from
# coasts, lagoons, gulfs and lakes. A region may consist of several parts.
REGION_POLYGONS = {
    "germany": [GERMANY_CORE],
    "kaliningrad": [
        [
            (20.6, 54.45), (20.6, 54.6), (20.9, 54.8), (21.3, 54.85), (21.8, 54.95),
            (22.6, 54.95), (23.3, 54.85), (23.5, 54.4), (23.2, 54.05), (22.4, 53.95),
            (21.2, 53.95), (20.6, 54.05),
        ]
    ],
    "romania": [
        [
            (22.2, 47.4), (23.0, 47.55), (24.0, 47.6), (25.2, 47.6), (26.0, 47.4),
            (26.7, 47.4), (27.0, 47.1), (27.5, 46.4), (27.5, 45.7), (27.4, 45.1),
            (26.8, 44.5), (25.5, 44.2), (24.0, 44.2), (23.0, 44.6), (22.0, 45.2),
            (21.9, 46.0), (21.95, 46.8),
        ]
    ],
    "baltics": [
        [
            (21.8, 55.8), (22.6, 55.6), (24.0, 55.55), (25.5, 55.6), (26.2, 55.9),
            (26.3, 56.3), (25.0, 56.6), (23.8, 56.6), (22.6, 56.65), (21.9, 56.4),
        ],
        [
            (24.9, 57.05), (26.8, 57.05), (27.0, 57.5), (26.6, 57.8), (26.6, 58.5),
            (26.0, 59.0), (25.0, 59.0), (25.0, 58.3), (24.9, 57.6),
        ],
    ],
}  # fmt: skip

# (site_id, system_id, lat, lon, EOBs); one system per site, some shared by two EOBs.
SITES = [
    ("N-01", "sa6", 53.0, 9.2, ("EOB-N",)),
    ("N-02", "sa8", 53.5, 10.0, ("EOB-N",)),
    ("N-03", "ewv", 54.0, 10.3, ("EOB-N",)),
    ("N-04", "sa15", 52.8, 10.8, ("EOB-N",)),
    ("N-05", "sa22", 53.3, 11.5, ("EOB-N",)),
    ("N-06", "sa8", 53.8, 12.2, ("EOB-N",)),
    ("N-07", "sa21", 53.2, 12.9, ("EOB-N",)),
    ("N-08", "sa6", 52.6, 13.3, ("EOB-N", "EOB-E")),
    ("E-01", "sa17", 52.2, 13.8, ("EOB-E",)),
    ("E-02", "sa6", 51.7, 13.6, ("EOB-E",)),
    ("E-03", "sa6", 51.3, 13.9, ("EOB-E",)),
    ("E-04", "ews", 51.0, 13.2, ("EOB-E",)),
    ("E-05", "sa11", 52.5, 13.7, ("EOB-E",)),
    ("E-06", "ewv", 51.5, 12.6, ("EOB-E",)),
    ("E-07", "sa22", 51.0, 11.9, ("EOB-E", "EOB-C")),
    ("C-01", "sa13", 50.6, 9.2, ("EOB-C",)),
    ("C-02", "sa13", 51.1, 9.5, ("EOB-C",)),
    ("C-03", "sa17", 50.9, 10.5, ("EOB-C",)),
    ("C-04", "sa17", 50.5, 10.9, ("EOB-C",)),
    ("C-05", "sa8", 51.4, 10.0, ("EOB-C",)),
    ("C-06", "sa8", 50.2, 8.9, ("EOB-C",)),
    ("C-07", "sa15", 50.6, 8.2, ("EOB-C", "EOB-W")),
    ("C-08", "sa13", 49.75, 9.6, ("EOB-C", "EOB-S")),
    ("W-01", "sa15", 51.4, 7.2, ("EOB-W",)),
    ("W-02", "sa11", 50.9, 7.0, ("EOB-W",)),
    ("W-03", "sa11", 50.2, 7.2, ("EOB-W",)),
    ("W-04", "sa15", 51.7, 7.4, ("EOB-W",)),
    ("W-05", "sa11", 49.8, 7.3, ("EOB-W",)),
    ("W-06", "sa20", 50.0, 7.6, ("EOB-W",)),
    ("W-07", "sa15", 52.0, 8.0, ("EOB-W",)),
    ("W-08", "sa22", 52.3, 8.3, ("EOB-W", "EOB-N")),
    ("S-01", "sa6", 48.4, 11.0, ("EOB-S",)),
    ("S-02", "sa22", 48.9, 10.0, ("EOB-S",)),
    ("S-03", "sa6", 49.3, 11.5, ("EOB-S",)),
    ("S-04", "sa22", 48.5, 9.0, ("EOB-S",)),
    ("S-05", "sa6", 49.0, 12.0, ("EOB-S",)),
    ("S-06", "sa22", 48.1, 11.8, ("EOB-S",)),
    ("S-07", "sa17", 49.5, 9.3, ("EOB-S",)),
    ("S-08", "sa17", 49.4, 8.5, ("EOB-S", "EOB-W")),
    ("KG1-01", "sa6", 54.65, 21.0, ("EOB-KG1",)),
    ("KG1-02", "sa22", 54.5, 21.5, ("EOB-KG1",)),
    ("KG1-03", "ewv", 54.3, 21.2, ("EOB-KG1",)),
    ("KG1-04", "sa15", 54.2, 20.9, ("EOB-KG1",)),
    ("KG1-05", "sa21", 54.4, 21.8, ("EOB-KG1",)),
    ("KG1-06", "sa6", 54.1, 21.4, ("EOB-KG1",)),
    ("KG1-07", "sa13", 54.75, 21.6, ("EOB-KG1",)),
    ("KG1-08", "sa22", 54.3, 22.1, ("EOB-KG1", "EOB-KG2")),
    ("KG2-01", "sa13", 54.7, 22.6, ("EOB-KG2",)),
    ("KG2-02", "sa11", 54.4, 23.0, ("EOB-KG2",)),
    ("KG2-03", "sa17", 54.1, 22.6, ("EOB-KG2",)),
    ("KG2-04", "ews", 54.8, 23.1, ("EOB-KG2",)),
    ("KG2-05", "sa13", 54.2, 23.0, ("EOB-KG2",)),
    ("KG2-06", "sa11", 54.55, 22.2, ("EOB-KG2",)),
    ("RO1-01", "sa6", 47.2, 23.0, ("EOB-RO1",)),
    ("RO1-02", "sa15", 46.5, 23.6, ("EOB-RO1",)),
    ("RO1-03", "sa15", 45.8, 23.0, ("EOB-RO1",)),
    ("RO1-04", "ewv", 47.3, 24.2, ("EOB-RO1",)),
    ("RO1-05", "sa17", 46.0, 24.1, ("EOB-RO1",)),
    ("RO1-06", "sa20", 45.0, 23.2, ("EOB-RO1",)),
    ("RO1-07", "sa6", 46.8, 24.5, ("EOB-RO1",)),
    ("RO1-08", "sa11", 45.9, 24.9, ("EOB-RO1", "EOB-RO2")),
    ("RO2-01", "sa22", 47.0, 26.2, ("EOB-RO2",)),
    ("RO2-02", "sa8", 46.3, 26.7, ("EOB-RO2",)),
    ("RO2-03", "sa13", 45.5, 26.0, ("EOB-RO2",)),
    ("RO2-04", "ews", 44.6, 25.5, ("EOB-RO2",)),
    ("RO2-05", "sa22", 44.8, 26.8, ("EOB-RO2",)),
    ("RO2-06", "sa13", 45.0, 25.0, ("EOB-RO2",)),
    ("BA1-01", "sa6", 55.9, 22.5, ("EOB-BA1",)),
    ("BA1-02", "sa22", 56.3, 22.6, ("EOB-BA1",)),
    ("BA1-03", "ewv", 55.9, 24.0, ("EOB-BA1",)),
    ("BA1-04", "sa15", 56.2, 25.0, ("EOB-BA1",)),
    ("BA1-05", "sa8", 55.8, 25.2, ("EOB-BA1",)),
    ("BA1-06", "sa6", 56.4, 23.5, ("EOB-BA1",)),
    ("BA1-07", "sa15", 55.75, 23.4, ("EOB-BA1",)),
    ("BA1-08", "sa17", 56.45, 25.0, ("EOB-BA1", "EOB-BA2")),
    ("BA2-01", "sa11", 57.3, 25.5, ("EOB-BA2",)),
    ("BA2-02", "sa13", 57.6, 26.2, ("EOB-BA2",)),
    ("BA2-03", "ews", 58.2, 25.8, ("EOB-BA2",)),
    ("BA2-04", "sa20", 58.6, 25.6, ("EOB-BA2",)),
    ("BA2-05", "sa11", 57.2, 26.4, ("EOB-BA2",)),
    ("BA2-06", "sa22", 58.8, 25.5, ("EOB-BA2",)),
    ("BA2-07", "sa13", 57.9, 25.2, ("EOB-BA2",)),
]

PAD = 0.02
LIMITS = {"rf": (100.0, 18000.0), "pw": (0.1, 60.0), "pri": (50.0, 10000.0)}


def point_in_polygon(lat: float, lon: float, polygon=GERMANY_CORE) -> bool:
    """Ray-casting test; polygon vertices are (lon, lat)."""
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def region_of(eob_id: str) -> str:
    return next(e[4] for e in EOBS if e[0] == eob_id)


def in_region(lat: float, lon: float, region_id: str) -> bool:
    return any(point_in_polygon(lat, lon, poly) for poly in REGION_POLYGONS[region_id])


def check_sites() -> None:
    """Assert every site is in its region's land polygon and in its EOBs' boxes."""
    for site_id, _, lat, lon, eob_ids in SITES:
        regions = {region_of(e) for e in eob_ids}
        assert len(regions) == 1, f"{site_id} spans regions"
        assert in_region(lat, lon, regions.pop()), f"{site_id} outside region polygon"
        for eob_id in eob_ids:
            la0, la1, lo0, lo1 = EOB_BOXES[eob_id]
            assert la0 <= lat <= la1 and lo0 <= lon <= lo1, f"{site_id} not in {eob_id}"


def _shift(rng, centre: float, dim: str) -> float:
    """A spurious value clearly away from the centre in one dimension."""
    lo, hi = LIMITS[dim]
    sign = rng.choice([-1.0, 1.0])
    for s in (sign, -sign):
        if dim == "rf":
            value = centre * (1 + s * rng.uniform(0.12, 0.25))
        else:
            value = centre * np.exp(s * rng.uniform(0.5, 1.0))
        if lo <= value <= hi:
            return float(value)
    return float(np.clip(value, lo, hi))


def _intercepts(rng, rf: float, pw: float, pri: float):
    """Draw 90-150 intercepts around a centre, with 3-4 spurious outliers."""
    n = int(rng.integers(90, 151))
    n_out = 3 if n < 120 else 4
    rf_v = rng.normal(rf, 0.005 * rf, n)
    pw_v = pw * np.exp(rng.normal(0, 0.07, n))
    pri_v = pri * np.exp(rng.normal(0, 0.06, n))
    amp = rng.normal(-62, 7, n)
    for k, idx in enumerate(rng.choice(n, n_out, replace=False)):
        dim = ("rf", "pw", "pri")[k % 3]
        if dim == "rf":
            rf_v[idx] = _shift(rng, rf, dim)
        elif dim == "pw":
            pw_v[idx] = _shift(rng, pw, dim)
        else:
            pri_v[idx] = _shift(rng, pri, dim)
    return rf_v, np.clip(pw_v, 0.1, 60.0), np.clip(pri_v, 50.0, 10000.0), amp


def system_profiles(rng) -> dict[str, tuple[float, float]]:
    """Synthetic (antenna_height_m, max_altitude_m) of each system from its category."""
    profiles = {}
    for system_id, *_, category, _ in SYSTEMS:
        (h0, h1), (a0, a1) = CATEGORY_PROFILES[category]
        height = round(float(rng.uniform(h0, h1)) * 2) / 2
        ceiling = round(float(rng.uniform(a0, a1)) / 500) * 500
        profiles[system_id] = (height, float(ceiling))
    return profiles


def mode_provenance(rng, mode_ids: list[str]) -> dict[str, tuple[str, str]]:
    """(last_observed ISO date, source_reliability) of every mode.

    Every mode draws the same number of values, so editing an override never shifts
    the generated values of other modes.
    """
    as_of = date.fromisoformat(AS_OF)
    overrides = {}
    for (emitter_id, code), pair in DUPLICATE_PROVENANCE.items():
        mode_id = f"{emitter_id}-{code}"
        overrides[mode_id], overrides[f"{mode_id}-B"] = pair
    codes, weights = zip(*COMMON_RELIABILITY.items(), strict=True)
    result = {}
    for mode_id in mode_ids:
        reliability = str(rng.choice(codes, p=weights))
        age = int(rng.integers(20, 701))
        stale_age = int(rng.integers(STALE_AFTER_DAYS + 60, 1500))
        if mode_id in STALE_MODES:
            age = stale_age
        reliability = LOW_RELIABILITY_MODES.get(mode_id, reliability)
        reliability, age = overrides.get(mode_id, (reliability, age))
        result[mode_id] = ((as_of - timedelta(days=age)).isoformat(), reliability)
    return result


def build(connection: sqlite3.Connection) -> None:
    """Create the schema and fill it with the deterministic synthetic dataset."""
    check_sites()
    rng = np.random.default_rng(SEED)
    # A separate stream for the provenance and system profile columns, so every
    # value drawn from ``rng`` (bounds, intercepts) stays exactly as before.
    extra_rng = np.random.default_rng([SEED, 1])
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(SCHEMA)
    connection.executemany(
        "INSERT INTO meta VALUES (?, ?)",
        [
            ("dataset_version", DATASET_VERSION),
            ("seed", str(SEED)),
            ("classification", CLASSIFICATION),
            ("generator", "tools/build_emitter_db.py"),
            ("generated_on", GENERATED_ON),
            ("as_of", AS_OF),
        ],
    )
    profiles = system_profiles(extra_rng)
    connection.executemany(
        "INSERT INTO systems VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(*system, *profiles[system[0]]) for system in SYSTEMS],
    )
    designators = {s[0]: s[1] for s in SYSTEMS}
    systems = {e[0]: e[1] for e in EMITTERS}
    connection.executemany(
        "INSERT INTO emitters VALUES (?, ?, ?, ?)",
        [
            (
                eid,
                sid,
                fn,
                f"{designators[sid]} {fn.lower()}"
                if fn != EW
                else f"{next(s[2] for s in SYSTEMS if s[0] == sid)}",
            )
            for eid, sid, fn in EMITTERS
        ],
    )

    mode_rows, intercept_rows = [], []
    next_id = 1

    def add_mode(mode_id, emitter_id, name, source, revision, centre, erp, scan):
        nonlocal next_id
        rf_v, pw_v, pri_v, amp = _intercepts(rng, *centre)
        bounds = []
        for values in (rf_v, pw_v, pri_v):
            bounds += [float(values.min()) * (1 - PAD), float(values.max()) * (1 + PAD)]
        mode_rows.append(
            (
                mode_id,
                emitter_id,
                name,
                source,
                revision,
                *(round(b, 3) for b in bounds),
                erp,
                scan,
            )
        )
        for row in zip(rf_v, pw_v, pri_v, amp, strict=True):
            intercept_rows.append(
                (next_id, mode_id, *(round(float(v), 3) for v in row))
            )
            next_id += 1

    for emitter_id, code, name, rf, pw, pri, erp, scan in MODES:
        revision = int(rng.integers(2, 5))
        add_mode(
            f"{emitter_id}-{code}",
            emitter_id,
            name,
            "Register A",
            revision,
            (rf, pw, pri),
            float(erp),
            scan,
        )
        if (emitter_id, code) in DUPLICATES:
            centre = (
                rf * (1 + rng.normal(0, 0.004)),
                pw * (1 + rng.normal(0, 0.03)),
                pri * (1 + rng.normal(0, 0.03)),
            )
            add_mode(
                f"{emitter_id}-{code}-B",
                emitter_id,
                name,
                "Register B",
                revision - 1,
                centre,
                float(erp),
                scan,
            )

    provenance = mode_provenance(extra_rng, [row[0] for row in mode_rows])
    connection.executemany(
        "INSERT INTO modes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(*row, *provenance[row[0]]) for row in mode_rows],
    )
    connection.executemany(
        "INSERT INTO intercepts VALUES (?,?,?,?,?,?)", intercept_rows
    )
    connection.executemany(
        "INSERT INTO sites VALUES (?, ?, ?, ?, ?)",
        [(sid, sys_, f"Site {sid}", lat, lon) for sid, sys_, lat, lon, _ in SITES],
    )
    connection.executemany("INSERT INTO regions VALUES (?, ?, ?, ?, ?, ?, ?)", REGIONS)
    connection.executemany("INSERT INTO eobs VALUES (?, ?, ?, ?, ?)", EOBS)
    connection.executemany(
        "INSERT INTO eob_sites VALUES (?, ?)",
        [(eob, sid) for sid, _, _, _, eobs in SITES for eob in eobs],
    )
    assert systems  # emitters reference only declared systems (enforced by FK)
    connection.commit()


def write(output: Path) -> None:
    """Build into a temporary file next to OUTPUT, vacuum, then rename atomically."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.name + ".tmp")
    tmp.unlink(missing_ok=True)
    connection = sqlite3.connect(tmp)
    try:
        build(connection)
        connection.execute("VACUUM")
    finally:
        connection.close()
    tmp.replace(output)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    write(target)
    print(f"wrote {target} ({target.stat().st_size} bytes)")
