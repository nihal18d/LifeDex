PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS taxa (
    id INTEGER PRIMARY KEY,
    parent_id INTEGER REFERENCES taxa(id) ON DELETE SET NULL,
    scientific_name TEXT NOT NULL UNIQUE,
    common_name_en TEXT NOT NULL,
    taxon_rank TEXT NOT NULL DEFAULT 'species',
    domain_name TEXT,
    lineage_path TEXT,
    plain_summary TEXT,
    kingdom_group TEXT NOT NULL,
    size_min_mm REAL,
    size_max_mm REAL,
    mass_kg_min REAL,
    mass_kg_max REAL,
    lifespan_years REAL,
    top_speed_kmh REAL,
    activity_cycle TEXT,
    reproduction_mode TEXT,
    habitat_summary TEXT,
    diet_summary TEXT,
    era_label TEXT,
    habitat_mask INTEGER NOT NULL DEFAULT 0,
    diet_mask INTEGER NOT NULL DEFAULT 0,
    era_mask INTEGER NOT NULL DEFAULT 0,
    ext_traits TEXT,
    is_extinct INTEGER NOT NULL DEFAULT 0 CHECK (is_extinct IN (0, 1)),
    conservation_status TEXT,
    notes_ecology TEXT
);

CREATE INDEX IF NOT EXISTS idx_taxa_parent ON taxa(parent_id);
CREATE INDEX IF NOT EXISTS idx_taxa_kingdom ON taxa(kingdom_group);
CREATE INDEX IF NOT EXISTS idx_taxa_domain ON taxa(domain_name);
CREATE INDEX IF NOT EXISTS idx_taxa_common_name ON taxa(common_name_en);
CREATE INDEX IF NOT EXISTS idx_taxa_size_min ON taxa(size_min_mm);
CREATE INDEX IF NOT EXISTS idx_taxa_size_max ON taxa(size_max_mm);
CREATE INDEX IF NOT EXISTS idx_taxa_extinct ON taxa(is_extinct);
CREATE INDEX IF NOT EXISTS idx_taxa_status ON taxa(conservation_status);

CREATE TABLE IF NOT EXISTS taxon_facts (
    taxon_id INTEGER NOT NULL REFERENCES taxa(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    fact_key TEXT NOT NULL,
    fact_value TEXT NOT NULL,
    PRIMARY KEY (taxon_id, category, fact_key)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_taxon_facts_taxon ON taxon_facts(taxon_id);

CREATE TABLE IF NOT EXISTS interactions (
    source_id INTEGER NOT NULL REFERENCES taxa(id) ON DELETE CASCADE,
    target_id INTEGER NOT NULL REFERENCES taxa(id) ON DELETE CASCADE,
    rel_type INTEGER NOT NULL CHECK (rel_type BETWEEN 1 AND 5),
    strength INTEGER NOT NULL DEFAULT 2 CHECK (strength BETWEEN 1 AND 3),
    notes TEXT,
    PRIMARY KEY (source_id, target_id, rel_type)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_interactions_target ON interactions(target_id, rel_type);

CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    query_params TEXT,
    imported_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE VIRTUAL TABLE IF NOT EXISTS taxa_fts USING fts5(
    scientific_name,
    common_name_en,
    kingdom_group,
    lineage_path,
    habitat_summary,
    diet_summary,
    era_label,
    plain_summary,
    notes_ecology,
    content='taxa',
    content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS taxa_ai AFTER INSERT ON taxa BEGIN
    INSERT INTO taxa_fts(
        rowid, scientific_name, common_name_en, kingdom_group, lineage_path,
        habitat_summary, diet_summary, era_label, plain_summary, notes_ecology
    ) VALUES (
        new.id, new.scientific_name, new.common_name_en, new.kingdom_group, new.lineage_path,
        new.habitat_summary, new.diet_summary, new.era_label, new.plain_summary, new.notes_ecology
    );
END;

CREATE TRIGGER IF NOT EXISTS taxa_ad AFTER DELETE ON taxa BEGIN
    INSERT INTO taxa_fts(
        taxa_fts, rowid, scientific_name, common_name_en, kingdom_group, lineage_path,
        habitat_summary, diet_summary, era_label, plain_summary, notes_ecology
    ) VALUES (
        'delete', old.id, old.scientific_name, old.common_name_en, old.kingdom_group, old.lineage_path,
        old.habitat_summary, old.diet_summary, old.era_label, old.plain_summary, old.notes_ecology
    );
END;

CREATE TRIGGER IF NOT EXISTS taxa_au AFTER UPDATE ON taxa BEGIN
    INSERT INTO taxa_fts(
        taxa_fts, rowid, scientific_name, common_name_en, kingdom_group, lineage_path,
        habitat_summary, diet_summary, era_label, plain_summary, notes_ecology
    ) VALUES (
        'delete', old.id, old.scientific_name, old.common_name_en, old.kingdom_group, old.lineage_path,
        old.habitat_summary, old.diet_summary, old.era_label, old.plain_summary, old.notes_ecology
    );
    INSERT INTO taxa_fts(
        rowid, scientific_name, common_name_en, kingdom_group, lineage_path,
        habitat_summary, diet_summary, era_label, plain_summary, notes_ecology
    ) VALUES (
        new.id, new.scientific_name, new.common_name_en, new.kingdom_group, new.lineage_path,
        new.habitat_summary, new.diet_summary, new.era_label, new.plain_summary, new.notes_ecology
    );
END;
