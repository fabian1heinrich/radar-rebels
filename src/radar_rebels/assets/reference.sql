-- Run against a new, empty SQLite file to reproduce the bundled reference database.
PRAGMA page_size=4096;
PRAGMA foreign_keys=ON;
BEGIN;
PRAGMA user_version=1;

CREATE TABLE edition (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    code TEXT NOT NULL,
    accessed TEXT NOT NULL
);
CREATE TABLE systems (
    system_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL,
    context TEXT NOT NULL
);
CREATE TABLE reading_lists (
    pack_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE
);
CREATE TABLE list_entries (
    pack_id TEXT NOT NULL REFERENCES reading_lists,
    system_id TEXT NOT NULL REFERENCES systems,
    PRIMARY KEY (pack_id, system_id)
);
CREATE TABLE citations (
    source_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL UNIQUE,
    system_id TEXT NOT NULL REFERENCES systems,
    publisher TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    locator TEXT NOT NULL,
    annotation TEXT NOT NULL,
    labels_json TEXT NOT NULL CHECK (json_type(labels_json) = 'array')
);

-- The generator examples are fictional lab data, independent of the historical catalogue.
CREATE TABLE bench_samples (
    key TEXT PRIMARY KEY,
    label TEXT NOT NULL UNIQUE,
    rf_min_mhz REAL NOT NULL CHECK (rf_min_mhz > 0),
    rf_max_mhz REAL NOT NULL CHECK (rf_max_mhz > rf_min_mhz),
    width_min_us REAL NOT NULL CHECK (width_min_us > 0),
    width_max_us REAL NOT NULL CHECK (width_max_us > width_min_us)
);
CREATE TABLE bench_overlaps (
    left_key TEXT NOT NULL REFERENCES bench_samples(key),
    right_key TEXT NOT NULL REFERENCES bench_samples(key) CHECK (right_key > left_key),
    rf_min_mhz REAL NOT NULL CHECK (rf_min_mhz > 0),
    rf_max_mhz REAL NOT NULL CHECK (rf_max_mhz > rf_min_mhz),
    width_min_us REAL NOT NULL CHECK (width_min_us > 0),
    width_max_us REAL NOT NULL CHECK (width_max_us > width_min_us),
    PRIMARY KEY (left_key, right_key)
);
CREATE TABLE measurement_references (
    reference_id TEXT PRIMARY KEY,
    publisher TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    locator TEXT NOT NULL,
    annotation TEXT NOT NULL
);

INSERT INTO edition VALUES (1, 'RR-2026.11.2', '2026-11-28');

INSERT INTO systems VALUES
    ('SA-6', 1, '2K12 Kub', 'The Polish Aviation Museum traces the Soviet Kub to the early 1960s. In 2021, the Luftwaffe described using an SA-6 inherited from East Germany’s National People’s Army for training.'),
    ('SA-8', 2, '9K33 Osa', 'A 2017 U.S. Air Force photo essay uses the names 9K33 Osa and SA-8 Gecko. A Smithsonian finding aid also lists Romb under the SA-8 heading. In its account of reunification, the Bundeswehr recalls taking over SA-8 equipment and former East German personnel.'),
    ('SA-12', 3, 'S-300V', 'A September 1997 agreement on confidence-building measures records SA-12 as the U.S. designation for the S-300V.');

INSERT INTO reading_lists VALUES
    ('NORTH', 1, 'North Sea', 'LIB-N01'),
    ('RHINE', 2, 'Rhineland', 'LIB-R02'),
    ('ELBE', 3, 'Elbe Valley', 'LIB-E03'),
    ('ALPINE', 4, 'Alpine Foreland', 'LIB-A04');

INSERT INTO list_entries VALUES
    ('NORTH', 'SA-6'),
    ('NORTH', 'SA-8'),
    ('RHINE', 'SA-8'),
    ('RHINE', 'SA-12'),
    ('ELBE', 'SA-6'),
    ('ELBE', 'SA-12'),
    ('ALPINE', 'SA-6'),
    ('ALPINE', 'SA-8'),
    ('ALPINE', 'SA-12');

INSERT INTO citations VALUES
    ('PL-MUSEUM', 1, 'SA-6', 'Polish Aviation Museum', 'Detection and guidance station SURN 1S91M1', 'https://muzeumlotnictwa.pl/en/eksponaty/stacja-wykrywania-i-naprowadzania-surn-1s91m1-2/', 'Collection entry, opening two paragraphs', 'The museum identifies its exhibit as part of the 2K12 Kub and dates the family’s development to the early 1960s.', '["2K12 Kub", "SA-6", "Gainful"]'),
    ('CZ-WHITEPAPER', 2, 'SA-6', 'Czech Ministry of Defence', 'Bílá kniha o obraně', 'https://vlada.gov.cz/assets/ppov/brs/dokumenty/bila_kniha_o_obrane.pdf', '2011 edition, p. 157, entry for 2K12 KUB', 'The ministry’s list of abbreviations uses the capitalized spelling KUB and gives the SA-6 name.', '["2K12 KUB", "SA-6", "Gainful"]'),
    ('DE-LUFTWAFFE', 3, 'SA-6', 'Bundeswehr · Luftwaffe', 'Flugabwehrraketensystem SA-6', 'https://www.bundeswehr.de/de/organisation/luftwaffe/aktuelles/ace21-sa-6-5090012', '31 May 2021, historical overview', 'The Luftwaffe described the transfer of the SA-6 from the former East German armed forces and its subsequent use in training.', '["SA-6"]'),
    ('USAF-PHOTO', 4, 'SA-8', 'U.S. Air Force · 20th Fighter Wing Public Affairs', 'An up-close look at the 20th FW mission', 'https://www.shaw.af.mil/News/Article-Display/Article/1060804/an-up-close-look-at-the-20th-fw-mission/', '26 January 2017, photo captions', 'Captions in the photo essay give both the Osa designation and the Gecko name.', '["9K33 Osa", "SA-8", "Gecko"]'),
    ('US-NASM', 5, 'SA-8', 'Smithsonian National Air and Space Museum', 'National Air and Space Museum Technical Reference Files: Space History', 'https://sirismm.si.edu/EADpdfs/NASM.XXXX.1183.O.pdf', 'Series O, p. 375, archival heading OS-020560-01', 'The finding aid lists Romb and Gecko as access terms under its SA-8 document folder.', '["SA-8", "Romb", "Gecko"]'),
    ('DE-POLYGONE', 6, 'SA-8', 'Bundeswehr · Luftwaffe', 'Wiedervereinigung: Verbund POLYGONE bei der Pilotenausbildung', 'https://www.bundeswehr.de/de/organisation/luftwaffe/aktuelles/russische-systeme-im-verbund-polygone-bei-der-pilotenausbildung-3084702', 'Historical introduction, paragraph beginning “Neben dem Personal”', 'The Bundeswehr reports that it took over SA-8 equipment as well as personnel during German reunification.', '["SA-8"]'),
    ('US-STATE', 7, 'SA-12', 'U.S. Department of State', 'Agreement on Confidence-Building Measures Related to Systems to Counter Ballistic Missiles Other Than Strategic Ballistic Missiles', 'https://1997-2001.state.gov/global/arms/factsheets/missdef/abm_cbm.html', '26 September 1997, General Provisions, section I.1', 'The agreement identifies SA-12 as the American name for the system it calls S-300V.', '["S-300V", "SA-12"]');

INSERT INTO bench_samples VALUES
    ('A', 'Copper', 0.20, 0.55, 80, 180),
    ('B', 'Cobalt', 0.40, 0.82, 125, 250),
    ('C', 'Jade',   0.70, 1.02, 205, 315),
    ('D', 'Violet', 0.90, 1.18, 120, 235),
    ('E', 'Quartz', 1.30, 1.60, 65, 140);

-- Authored intersections used for annotations on the five-example lab chart.
INSERT INTO bench_overlaps VALUES
    ('A', 'B', 0.40, 0.55, 125, 180),
    ('B', 'C', 0.70, 0.82, 205, 250),
    ('C', 'D', 0.90, 1.02, 205, 235);

-- Bibliography for axis definitions. None of these publications supplies fixture ranges.
INSERT INTO measurement_references VALUES
    ('NIST-TIME', 'National Institute of Standards and Technology', 'SI Units – Time',
     'https://www.nist.gov/pml/owm/si-units-time', 'Frequency and its unit',
     'Hertz expresses the number of cycles completed in one second.'),
    ('KEYSIGHT-WIDTH', 'Keysight Technologies', 'BenchVue · Pulse Width',
     'https://helpfiles.keysight.com/Standalone_BenchVueSoftware_PW_HelpFiles/PWFGApp/Content/Configure%20Waveforms/Pulse%20Waveform/Pulse%20Width.htm',
     'Pulse Width, opening paragraph',
     'Pulse width is the time between the rising and falling edges at half amplitude.'),
    ('KEYSIGHT-X', 'Keysight Technologies', 'X-Series Signal Generators User’s Guide',
     'https://www.keysight.com/cg/en/assets/9018-03689/user-manuals/9018-03689.pdf',
     'Pulse Modulation, pp. 193–194',
     'The bench generator example sets its carrier frequency and modulation pulse width separately.');

COMMIT;
