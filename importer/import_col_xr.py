import argparse
import csv
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "backbone.db"

csv.field_size_limit(min(sys.maxsize, 16 * 1024 * 1024))

SCHEMA_SQL = """
PRAGMA page_size = 4096;
PRAGMA foreign_keys = OFF;
PRAGMA temp_store = MEMORY;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS ranks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS kingdoms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS taxa (
    id TEXT PRIMARY KEY,
    parent_id TEXT,
    scientific_name TEXT NOT NULL,
    authorship TEXT,
    rank_id INTEGER REFERENCES ranks(id),
    kingdom_id INTEGER REFERENCES kingdoms(id),
    status TEXT,
    is_extinct INTEGER NOT NULL DEFAULT 0,
    parent_lineage TEXT
);

CREATE INDEX IF NOT EXISTS idx_taxa_parent ON taxa(parent_id);
CREATE INDEX IF NOT EXISTS idx_taxa_name ON taxa(scientific_name);
CREATE INDEX IF NOT EXISTS idx_taxa_kingdom ON taxa(kingdom_id);

CREATE TABLE IF NOT EXISTS taxon_properties (
    taxon_id TEXT NOT NULL,
    prop_name TEXT NOT NULL,
    prop_value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_props_taxon ON taxon_properties(taxon_id);

CREATE TABLE IF NOT EXISTS col_interactions (
    source_id TEXT NOT NULL,
    target_id TEXT,
    target_name TEXT,
    rel_type TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_col_int_src ON col_interactions(source_id);

CREATE VIRTUAL TABLE IF NOT EXISTS taxa_fts USING fts5(
    id UNINDEXED,
    scientific_name,
    parent_lineage,
    content='taxa',
    content_rowid='rowid'
);
"""


def _pick_col(headers: list[str], candidates: tuple[str, ...]) -> str | None:
    lower_map = {h.lower(): h for h in headers}
    for c in candidates:
        if c.lower() in lower_map:
            return lower_map[c.lower()]
    return None


def _get_or_create_id(
    conn: sqlite3.Connection,
    table: str,
    cache: dict[str, int],
    val: str | None,
) -> int | None:
    key = (val or "").strip()
    if not key:
        return None
    if key in cache:
        return cache[key]
    conn.execute(f"INSERT OR IGNORE INTO {table}(name) VALUES (?)", (key,))
    row = conn.execute(f"SELECT id FROM {table} WHERE name = ?", (key,)).fetchone()
    if row:
        cache[key] = row[0]
        return row[0]
    return None


def import_name_usage(
    conn: sqlite3.Connection,
    path: Path,
    include_synonyms: bool,
    batch_size: int = 10000,
) -> int:
    rank_cache: dict[str, int] = {}
    kingdom_cache: dict[str, int] = {}
    imported = 0
    batch: list[tuple] = []

    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        headers = reader.fieldnames or []
        col_id = _pick_col(headers, ("col:id", "id", "taxonID"))
        col_parent = _pick_col(headers, ("col:parentID", "parentID", "parent_id"))
        col_name = _pick_col(headers, ("col:scientificName", "scientificName", "name"))
        col_auth = _pick_col(headers, ("col:authorship", "authorship"))
        col_rank = _pick_col(headers, ("col:rank", "rank", "taxonRank"))
        col_status = _pick_col(headers, ("col:status", "status", "taxonomicStatus"))
        col_extinct = _pick_col(headers, ("col:extinct", "extinct"))
        col_kingdom = _pick_col(headers, ("col:kingdom", "kingdom"))
        col_lineage = _pick_col(headers, ("col:classification", "lineage", "higherClassification"))

        if not col_id or not col_name:
            raise RuntimeError(f"Missing required columns in NameUsage.tsv: {headers[:15]}")

        conn.execute("BEGIN")
        for row in reader:
            status = (row.get(col_status) or "").strip().lower() if col_status else "accepted"
            if not include_synonyms and status and status not in ("accepted", "provisionally accepted"):
                continue

            tid = (row.get(col_id) or "").strip()
            sci = (row.get(col_name) or "").strip()
            if not tid or not sci:
                continue

            parent_id = (row.get(col_parent) or "").strip() or None if col_parent else None
            auth = (row.get(col_auth) or "").strip() or None if col_auth else None
            rank_id = _get_or_create_id(conn, "ranks", rank_cache, row.get(col_rank) if col_rank else None)
            kingdom_id = _get_or_create_id(conn, "kingdoms", kingdom_cache, row.get(col_kingdom) if col_kingdom else None)
            ext_raw = (row.get(col_extinct) or "").strip().lower() if col_extinct else ""
            is_extinct = 1 if ext_raw in ("true", "1", "yes", "t") else 0
            lineage = (row.get(col_lineage) or "").strip() or None if col_lineage else None

            batch.append((tid, parent_id, sci, auth, rank_id, kingdom_id, status or None, is_extinct, lineage))
            if len(batch) >= batch_size:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO taxa
                    (id, parent_id, scientific_name, authorship, rank_id, kingdom_id, status, is_extinct, parent_lineage)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                imported += len(batch)
                batch.clear()
                conn.commit()
                conn.execute("BEGIN")
                if imported % 250000 == 0:
                    print(f"  imported {imported:,} taxa...")

        if batch:
            conn.executemany(
                """
                INSERT OR REPLACE INTO taxa
                (id, parent_id, scientific_name, authorship, rank_id, kingdom_id, status, is_extinct, parent_lineage)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            imported += len(batch)
        conn.commit()

    return imported


def import_optional_props(conn: sqlite3.Connection, path: Path, batch_size: int = 10000) -> int:
    if not path.exists():
        return 0
    imported = 0
    batch: list[tuple[str, str, str]] = []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        headers = reader.fieldnames or []
        c_tid = _pick_col(headers, ("col:taxonID", "taxonID", "id"))
        c_name = _pick_col(headers, ("col:name", "name", "property"))
        c_val = _pick_col(headers, ("col:value", "value"))
        if not (c_tid and c_name and c_val):
            return 0
        conn.execute("BEGIN")
        for row in reader:
            tid = (row.get(c_tid) or "").strip()
            pname = (row.get(c_name) or "").strip()
            pval = (row.get(c_val) or "").strip()
            if tid and pname and pval:
                batch.append((tid, pname, pval))
            if len(batch) >= batch_size:
                conn.executemany(
                    "INSERT INTO taxon_properties(taxon_id, prop_name, prop_value) VALUES (?, ?, ?)",
                    batch,
                )
                imported += len(batch)
                batch.clear()
                conn.commit()
                conn.execute("BEGIN")
        if batch:
            conn.executemany(
                "INSERT INTO taxon_properties(taxon_id, prop_name, prop_value) VALUES (?, ?, ?)",
                batch,
            )
            imported += len(batch)
        conn.commit()
    return imported


def import_optional_interactions(conn: sqlite3.Connection, path: Path, batch_size: int = 10000) -> int:
    if not path.exists():
        return 0
    imported = 0
    batch: list[tuple[str, str | None, str | None, str]] = []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        headers = reader.fieldnames or []
        c_src = _pick_col(headers, ("col:taxonID", "taxonID", "sourceID"))
        c_tgt = _pick_col(headers, ("col:relatedTaxonID", "relatedTaxonID", "targetID"))
        c_name = _pick_col(headers, ("col:relatedTaxonScientificName", "relatedTaxonName", "name"))
        c_rel = _pick_col(headers, ("col:type", "type", "interactionType"))
        if not (c_src and c_rel):
            return 0
        conn.execute("BEGIN")
        for row in reader:
            src = (row.get(c_src) or "").strip()
            rel = (row.get(c_rel) or "").strip()
            tgt = (row.get(c_tgt) or "").strip() or None if c_tgt else None
            tname = (row.get(c_name) or "").strip() or None if c_name else None
            if src and rel:
                batch.append((src, tgt, tname, rel))
            if len(batch) >= batch_size:
                conn.executemany(
                    "INSERT INTO col_interactions(source_id, target_id, target_name, rel_type) VALUES (?, ?, ?, ?)",
                    batch,
                )
                imported += len(batch)
                batch.clear()
                conn.commit()
                conn.execute("BEGIN")
        if batch:
            conn.executemany(
                "INSERT INTO col_interactions(source_id, target_id, target_name, rel_type) VALUES (?, ?, ?, ?)",
                batch,
            )
            imported += len(batch)
        conn.commit()
    return imported


def main() -> None:
    parser = argparse.ArgumentParser(description="Stream COL XR TSVs into SQLite backbone.db")
    parser.add_argument("--col-dir", required=True, type=Path, help="Folder containing NameUsage.tsv")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output SQLite path")
    parser.add_argument("--include-synonyms", action="store_true", help="Keep synonym rows (much larger DB)")
    parser.add_argument("--skip-fts", action="store_true", help="Skip FTS5 rebuild for faster/smaller DB")
    args = parser.parse_args()

    name_usage = args.col_dir / "NameUsage.tsv"
    if not name_usage.exists():
        raise FileNotFoundError(f"NameUsage.tsv not found in {args.col_dir}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()

    conn = sqlite3.connect(args.out)
    try:
        conn.executescript(SCHEMA_SQL)
        taxa_count = import_name_usage(conn, name_usage, include_synonyms=args.include_synonyms)
        props_count = import_optional_props(conn, args.col_dir / "TaxonProperty.tsv")
        int_count = import_optional_interactions(conn, args.col_dir / "SpeciesInteraction.tsv")

        if not args.skip_fts:
            print("Rebuilding FTS5 index...")
            conn.execute("INSERT INTO taxa_fts(taxa_fts) VALUES('rebuild')")
            conn.commit()

        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        conn.execute("PRAGMA optimize;")
        conn.commit()

        meta = {
            "source": "COL Extended 2026-11-20 XR",
            "taxa_imported": taxa_count,
            "properties_imported": props_count,
            "interactions_imported": int_count,
            "elapsed_sec": round(time.monotonic() - t0, 1),
        }
        print(json.dumps(meta, indent=2))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
