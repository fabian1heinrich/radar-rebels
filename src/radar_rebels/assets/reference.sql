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

CREATE TABLE exercise_regions (
    region_id TEXT PRIMARY KEY NOT NULL,
    position INTEGER NOT NULL UNIQUE,
    label TEXT NOT NULL UNIQUE
);
CREATE TABLE exercise_eobs (
    region_id TEXT NOT NULL REFERENCES exercise_regions,
    eob_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (region_id, eob_id),
    UNIQUE (region_id, position)
);
CREATE TABLE exercise_emitters (
    region_id TEXT NOT NULL REFERENCES exercise_regions,
    emitter_id TEXT NOT NULL,
    label TEXT NOT NULL,
    -- Ordinal on a reusable six-slot illustration. All positions are invented.
    schematic_slot INTEGER NOT NULL CHECK (schematic_slot BETWEEN 1 AND 6),
    PRIMARY KEY (region_id, emitter_id),
    UNIQUE (region_id, schematic_slot)
);
CREATE TABLE exercise_memberships (
    region_id TEXT NOT NULL,
    eob_id TEXT NOT NULL,
    emitter_id TEXT NOT NULL,
    PRIMARY KEY (region_id, eob_id, emitter_id),
    FOREIGN KEY (region_id, eob_id) REFERENCES exercise_eobs,
    FOREIGN KEY (region_id, emitter_id) REFERENCES exercise_emitters
);

INSERT INTO edition VALUES (1, 'RR-2026.11.5', '2026-11-28');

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

-- Four map illustrations with independently selectable exercise rosters.
INSERT INTO exercise_regions VALUES
    ('germany', 1, 'Germany'),
    ('kaliningrad', 2, 'Kaliningrad border region'),
    ('romania', 3, 'Romania'),
    ('baltics', 4, 'Baltic–Russian border region');

INSERT INTO exercise_eobs VALUES
    ('germany', 'DE-A', 1, 'Linden'),
    ('germany', 'DE-B', 2, 'Oak'),
    ('kaliningrad', 'KG-A', 1, 'Amber'),
    ('kaliningrad', 'KG-B', 2, 'Glass'),
    ('romania', 'RO-A', 1, 'Willow'),
    ('romania', 'RO-B', 2, 'Reed'),
    ('baltics', 'BA-A', 1, 'Birch'),
    ('baltics', 'BA-B', 2, 'Alder');

INSERT INTO exercise_emitters VALUES
    ('germany', 'DE-01', 'Aster',   1),
    ('germany', 'DE-02', 'Clover',  2),
    ('germany', 'DE-03', 'Poppy',   3),
    ('germany', 'DE-04', 'Sorrel',  4),
    ('germany', 'DE-05', 'Broom',   5),
    ('germany', 'DE-06', 'Mallow',  6),
    ('kaliningrad', 'KG-01', 'Onyx',    1),
    ('kaliningrad', 'KG-02', 'Beryl',   2),
    ('kaliningrad', 'KG-03', 'Agate',   3),
    ('kaliningrad', 'KG-04', 'Flint',   4),
    ('kaliningrad', 'KG-05', 'Jasper',  5),
    ('kaliningrad', 'KG-06', 'Topaz',   6),
    ('romania', 'RO-01', 'Maple',   1),
    ('romania', 'RO-02', 'Hazel',   2),
    ('romania', 'RO-03', 'Spruce',  3),
    ('romania', 'RO-04', 'Cedar',   4),
    ('romania', 'RO-05', 'Beech',   5),
    ('romania', 'RO-06', 'Rowan',   6),
    ('baltics', 'BA-01', 'Sage',    1),
    ('baltics', 'BA-02', 'Thyme',   2),
    ('baltics', 'BA-03', 'Basil',   3),
    ('baltics', 'BA-04', 'Rue',     4),
    ('baltics', 'BA-05', 'Fennel',  5),
    ('baltics', 'BA-06', 'Anise',   6);

-- The first roster contains slots 1–4 and the second 3–6. Shared emitters
-- keep their identity and drawing slot when both rosters are selected.
INSERT INTO exercise_memberships (region_id, eob_id, emitter_id)
SELECT l.region_id, l.eob_id, e.emitter_id
FROM exercise_eobs l JOIN exercise_emitters e USING (region_id)
WHERE (l.position = 1 AND e.schematic_slot <= 4)
   OR (l.position = 2 AND e.schematic_slot >= 3)
ORDER BY l.region_id, l.position, e.schematic_slot;

-- Museum references document names, service history and museum holdings.
INSERT INTO systems VALUES
    ('SA-2', 4, 'SA-75 Dvina', 'The SA-75 Dvina was adopted in the Soviet Union in December 1957. The Polish Aviation Museum dates its introduction in Poland to 1963 and its withdrawal there to the 1990s.'),
    ('SA-3', 5, 'S-125 Pechora', 'Finland catalogued the Pechora as ItO-79 in 1979. The Finnish Anti-Aircraft Museum records that its Finnish service ended in 2000.'),
    ('SA-13', 6, 'Strela-10', 'The Czech Ministry of Defence lists the 9K35 Strela-10M variant under the reporting name SA-13 Gopher in its historical brigade profile.');
INSERT INTO reading_lists VALUES ('MUSEUM', 5, 'Museum collection', 'LIB-M05');
INSERT INTO list_entries VALUES ('MUSEUM','SA-2'),('MUSEUM','SA-3'),('MUSEUM','SA-13');
INSERT INTO citations VALUES
    ('PL-DVINA',8,'SA-2','Polish Aviation Museum','SA-75 Dźwina (NATO: SA-2 Guideline)',
     'https://muzeumlotnictwa.pl/en/eksponaty/sa-75-dzwina-nato-sa-2-guideline-2/', 'Exhibit heading and historical overview',
     'The museum dates Soviet adoption to 1957 and Polish service entry to 1963.', '["SA-75 Dvina","SA-2","Guideline"]'),
    ('USAF-SA2',9,'SA-2','National Museum of the U.S. Air Force','SA-2 Surface-to-Air Missile',
     'https://www.nationalmuseum.af.mil/Visit/Museum-Exhibits/Fact-Sheets/Display/Article/196037/sa-2-surface-to-air-missile/', 'Opening historical paragraph',
     'The museum uses the reporting name Guideline and dates Soviet exports to 1960.', '["SA-2","Guideline"]'),
    ('FI-ITO79',10,'SA-3','Finnish Anti-Aircraft Museum','The first anti-aircraft missiles in Finland and the S-125 Isayev Pechora (SA-3) missile system',
     'https://ilmatorjuntamuseo.fi/ilmatorjuntamuseo/kokoelman_helmet/pechoramissile/', 'Finnish nomenclature following the 1979 delivery',
     'The collection history documents the Finnish designation ItO-79 and the end of Finnish service in 2000.', '["S-125 Pechora","SA-3","ItO-79"]'),
    ('CZ-STRELA',11,'SA-13','Czech Ministry of Defence','25th Anti-aircraft Missile Brigade',
     'https://www.mo.gov.cz/images/id_7001_8000/7420/crapa-en.pdf', '25th Anti-aircraft Missile Brigade, equipment paragraph',
     'The profile pairs the 9K35 Strela-10M variant with the SA-13 Gopher designation.', '["9K35 STRELA-10M","SA-13","Gopher"]');

-- Fixed non-geographic rosters for the pulse-generator bench.
CREATE TABLE bench_rosters (eob_id TEXT PRIMARY KEY NOT NULL, label TEXT NOT NULL);
CREATE TABLE bench_memberships (
    eob_id TEXT NOT NULL REFERENCES bench_rosters,
    channel TEXT NOT NULL REFERENCES bench_samples,
    PRIMARY KEY(eob_id, channel)
);
INSERT INTO bench_rosters VALUES ('LAB-A','Timing bench'), ('LAB-B','Envelope bench');
INSERT INTO bench_memberships VALUES
    ('LAB-A','A'), ('LAB-A','B'), ('LAB-A','C'), ('LAB-B','C'), ('LAB-B','D'), ('LAB-B','E');

-- Historical identities and exhibit histories. Source spellings are kept in citations.
INSERT INTO systems VALUES
    ('P-15', 7, 'P-15 radar', 'The Finnish Anti-Aircraft Museum inventories this vehicle-mounted radar in its outdoor collection. Its Finnish catalogue prints the designation as P15.'),
    ('P-18', 8, 'P-18 radar', 'The Finnish Anti-Aircraft Museum lists P18 among the vehicle-mounted acquisition radars in its outdoor exhibition.'),
    ('AN/TPS-1E', 9, 'AN/TPS-1E', 'Finland used this acquisition radar from 1963 to 1990. Selenia of Italy manufactured the US design, and the antenna mast was made in Finland. Finnish crews knew the radar as Tepsu.'),
    ('FuMG65', 10, 'Würzburg Riese', 'After the Second World War, a Dutch team converted a German Würzburg Riese antenna into a radio telescope. With it, the Kootwijk team observed interstellar hydrogen on 11 May 1951 and subsequently mapped the spiral structure of the Milky Way.'),
    ('SCR-270B', 11, 'SCR-270B mobile radar', 'Redwood National Park dates the installation of a mobile SCR-270B antenna at the former B-71 aircraft-warning station to the first half of 1943.'),
    ('SCR-271', 12, 'SCR-271 fixed radar', 'The US National Park Service documents the SCR-271 as the permanent successor to the mobile set at B-71. Its service there ended when the station took on an emergency rescue role in July 1944.'),
    ('SCR-588', 13, 'SCR-588 aircraft-warning radar', 'In its history of Santa Barbara Island, the US National Park Service identifies an L-35 type SCR-588 at the island’s wartime aircraft-warning station. The island joined the coastal warning network in 1942.'),
    ('SA-11', 14, 'Buk-M1', 'The Finnish Anti-Aircraft Museum gives 1996 to 2015 as the Finnish service period for Buk-M1. Finland used the designation ItO-96. The museum indexes this missile system under SA-11 and Gadfly.');

INSERT INTO reading_lists VALUES ('EXHIBITS', 6, 'Air defence exhibits', 'LIB-X06');
INSERT INTO list_entries VALUES
    ('EXHIBITS','P-15'), ('EXHIBITS','P-18'), ('EXHIBITS','AN/TPS-1E'), ('EXHIBITS','FuMG65'),
    ('EXHIBITS','SCR-270B'), ('EXHIBITS','SCR-271'), ('EXHIBITS','SCR-588'), ('EXHIBITS','SA-11');

INSERT INTO citations VALUES
    ('FI-P15',12,'P-15','Finnish Anti-Aircraft Museum','Tutkat',
     'https://ilmatorjuntamuseo.fi/ilmatorjuntamuseo/kokoelmat/tutkat/', 'Outdoor radar collection, third paragraph',
     'The collection description uses the spelling P15 for the vehicle-mounted exhibit.', '["P15"]'),
    ('FI-P18',13,'P-18','Finnish Anti-Aircraft Museum','Kokoelmat',
     'https://ilmatorjuntamuseo.fi/ilmatorjuntamuseo/kokoelmat/', 'Outdoor collection inventory, vehicle-mounted radars',
     'The inventory uses the unhyphenated spelling P18.', '["P18"]'),
    ('FI-TPS',14,'AN/TPS-1E','Finnish Anti-Aircraft Museum','Target acquisition radar AN/TPS-1E',
     'https://ilmatorjuntamuseo.fi/ilmatorjuntamuseo/kokoelman_helmet/antps1e/', 'Outdoor exhibit, manufacture and service history',
     'The exhibit identifies the Italian manufacturer, Finnish mast and Finnish service dates.', '["AN/TPS-1E"]'),
    ('FI-TEPSU',15,'AN/TPS-1E','Finnish Anti-Aircraft Museum','Tutkat',
     'https://ilmatorjuntamuseo.fi/ilmatorjuntamuseo/kokoelmat/tutkat/', 'Outdoor radar collection, opening paragraphs',
     'The museum records Tepsu as the Finnish nickname, inflected as Tepsua in the text.', '["AN/TPS-1E","Tepsu"]'),
    ('NL-WURZBURG',16,'FuMG65','CAMRAS · Dwingeloo Radio Telescope','Würzburg that revealed Milky Way spirals found back',
     'https://www.camras.nl/en/blog/2022/wurzburg-that-revealed-milky-way-spirals-found-back/', 'History and Restoration sections',
     'The foundation identifies the German radar type and traces the antenna through its later use in astronomy.', '["Würzburg Riese","FuMG65"]'),
    ('US-B71-270',17,'SCR-270B','US National Park Service','World War II Radar Station: B-71',
     'https://www.nps.gov/places/redwoodradarstation.htm', 'Operations Building, antenna installation in 1943',
     'The station history names the mobile set in use in 1943.', '["SCR-270B"]'),
    ('US-B71-271',18,'SCR-271','US National Park Service','Radar Station B-71: Cultural Landscapes Inventory',
     'https://irma.nps.gov/DataStore/FileSource/Get/2209539?filename=REDW_Radar_Station_B-71_CLI_certified.pdf', 'Chronology, page 13, 1943–1944',
     'The inventory records the change from a mobile set to a permanent SCR-271.', '["SCR-271"]'),
    ('US-B71-RESCUE',19,'SCR-271','US National Park Service','World War II Radar Station: B-71',
     'https://www.nps.gov/places/redwoodradarstation.htm', 'End of Service',
     'The park dates the removal of the SCR-271 to the station’s conversion to rescue duties.', '["SCR-271"]'),
    ('US-ISLAND',20,'SCR-588','US National Park Service','Military Station',
     'https://www.nps.gov/places/000/military-station.htm', 'More Information, Santa Barbara Island aircraft-warning station',
     'The park calls the island’s set an L-35 type SCR-588.', '["SCR-588","L-35"]'),
    ('FI-BUK',21,'SA-11','Finnish Anti-Aircraft Museum','The BUK system in Finland',
     'https://ilmatorjuntamuseo.fi/ilmatorjuntamuseo/kokoelman_helmet/bukinenglish/', 'Exhibit heading and Finnish service history',
     'The exhibit records the Finnish service period and names for the museum’s Buk system.', '["BUKM1","SA-11","GADFLY","ItO-96"]');

-- Local register metadata for the fictional regional exercise records.
CREATE TABLE exercise_record_details (
    region_id TEXT NOT NULL,
    emitter_id TEXT NOT NULL,
    source_batch TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    PRIMARY KEY (region_id, emitter_id),
    FOREIGN KEY (region_id, emitter_id) REFERENCES exercise_emitters
);
INSERT INTO exercise_record_details
SELECT region_id, emitter_id,
       CASE WHEN schematic_slot IN (3, 4) THEN 'Cross-list update' ELSE 'Initial register' END,
       CASE WHEN schematic_slot IN (3, 4) THEN 2 ELSE 1 END
FROM exercise_emitters;

-- Second tabletop recording. Both the generator windows and the single
-- annotated intersection are authored fixtures for the replay job.
CREATE TABLE bench_repeat_samples (
    key TEXT PRIMARY KEY NOT NULL REFERENCES bench_samples(key),
    rf_min_mhz REAL NOT NULL CHECK (rf_min_mhz > 0),
    rf_max_mhz REAL NOT NULL CHECK (rf_max_mhz > rf_min_mhz),
    width_min_us REAL NOT NULL CHECK (width_min_us > 0),
    width_max_us REAL NOT NULL CHECK (width_max_us > width_min_us)
);
INSERT INTO bench_repeat_samples VALUES
    ('A', 0.30, 0.50, 100, 165), ('B', 0.45, 0.75, 140, 230),
    ('C', 0.84, 0.89, 230, 275), ('D', 0.98, 1.10, 145, 190),
    ('E', 1.35, 1.50, 70, 115);
CREATE TABLE bench_repeat_overlaps (
    left_key TEXT NOT NULL REFERENCES bench_repeat_samples(key),
    right_key TEXT NOT NULL REFERENCES bench_repeat_samples(key) CHECK (right_key > left_key),
    rf_min_mhz REAL NOT NULL, rf_max_mhz REAL NOT NULL CHECK (rf_max_mhz > rf_min_mhz),
    width_min_us REAL NOT NULL, width_max_us REAL NOT NULL CHECK (width_max_us > width_min_us),
    PRIMARY KEY (left_key, right_key)
);
INSERT INTO bench_repeat_overlaps VALUES ('A', 'B', 0.45, 0.50, 140, 165);

COMMIT;
