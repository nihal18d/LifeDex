import argparse
import csv
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any


def _norm_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def _pick_col(headers: list[str], candidates: list[str]) -> str | None:
    lower_map = {h.lower().strip(): h for h in headers}
    for c in candidates:
        if c.lower() in lower_map:
            return lower_map[c.lower()]
    return None


def _parse_float(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.lower() in {"na", "nan", "null", "-999", "-999.0", "unknown"}:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", text.replace(",", ""))
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def init_traits_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS trait_taxa (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_dataset TEXT NOT NULL,
            source_taxon_id TEXT NOT NULL,
            scientific_name TEXT NOT NULL,
            norm_name TEXT NOT NULL,
            taxon_rank TEXT,
            UNIQUE(source_dataset, source_taxon_id)
        );
        CREATE INDEX IF NOT EXISTS idx_trait_taxa_norm ON trait_taxa(norm_name);

        CREATE TABLE IF NOT EXISTS trait_measurements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_dataset TEXT NOT NULL,
            norm_name TEXT NOT NULL,
            scientific_name TEXT NOT NULL,
            trait_key TEXT NOT NULL,
            raw_value TEXT,
            num_value REAL,
            unit TEXT,
            source_ref TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_trait_meas_norm ON trait_measurements(norm_name);
        CREATE INDEX IF NOT EXISTS idx_trait_meas_key ON trait_measurements(trait_key);

        CREATE TABLE IF NOT EXISTS trait_summaries (
            norm_name TEXT PRIMARY KEY,
            scientific_name TEXT NOT NULL,
            source_dataset TEXT NOT NULL,
            mass_kg_min REAL,
            mass_kg_max REAL,
            size_min_mm REAL,
            size_max_mm REAL,
            lifespan_years REAL,
            traits_json TEXT NOT NULL
        );
        """
    )
    return conn


def import_pzr(pzr_dir: Path, out_db: Path) -> dict[str, Any]:
    t0 = time.time()
    conn = init_traits_db(out_db)

    taxon_file = pzr_dir / "taxon.tab"
    occ_file = pzr_dir / "occurrence.tab"
    mof_file = pzr_dir / "measurement_or_fact.tab"

    id_to_name: dict[str, tuple[str, str, str]] = {}
    taxa_count = 0

    if taxon_file.exists():
        with taxon_file.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            headers = reader.fieldnames or []
            id_col = _pick_col(headers, ["id", "taxonID", "taxon_id", "gbifID"])
            sci_col = _pick_col(headers, ["scientificName", "scientific_name", "acceptedNameUsage", "name"])
            rank_col = _pick_col(headers, ["taxonRank", "taxon_rank", "rank"])
            batch = []
            for row in reader:
                tid = (row.get(id_col or "", "") or "").strip()
                sci = (row.get(sci_col or "", "") or "").strip()
                rank = (row.get(rank_col or "", "") or "").strip() or "species"
                if not sci:
                    continue
                norm = _norm_name(sci)
                key_id = tid or norm
                id_to_name[key_id] = (sci, norm, rank)
                batch.append(("pantheria_pzr", key_id, sci, norm, rank))
                if len(batch) >= 5000:
                    conn.executemany(
                        """
                        INSERT OR IGNORE INTO trait_taxa
                        (source_dataset, source_taxon_id, scientific_name, norm_name, taxon_rank)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        batch,
                    )
                    taxa_count += len(batch)
                    batch.clear()
            if batch:
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO trait_taxa
                    (source_dataset, source_taxon_id, scientific_name, norm_name, taxon_rank)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                taxa_count += len(batch)

    occ_to_taxon: dict[str, str] = {}
    if occ_file.exists():
        with occ_file.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            headers = reader.fieldnames or []
            occ_col = _pick_col(headers, ["occurrenceID", "occurrence_id", "id"])
            tax_col = _pick_col(headers, ["taxonID", "taxon_id", "id"])
            sci_col = _pick_col(headers, ["scientificName", "scientific_name"])
            for row in reader:
                oid = (row.get(occ_col or "", "") or "").strip()
                tid = (row.get(tax_col or "", "") or "").strip()
                sci = (row.get(sci_col or "", "") or "").strip()
                if oid and tid:
                    occ_to_taxon[oid] = tid
                elif oid and sci:
                    norm = _norm_name(sci)
                    id_to_name.setdefault(norm, (sci, norm, "species"))
                    occ_to_taxon[oid] = norm

    meas_count = 0
    per_species: dict[str, dict[str, Any]] = {}

    if mof_file.exists():
        with mof_file.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            headers = reader.fieldnames or []
            tax_col = _pick_col(headers, ["taxonID", "taxon_id", "id"])
            occ_col = _pick_col(headers, ["occurrenceID", "occurrence_id"])
            type_col = _pick_col(headers, ["measurementType", "measurement_type", "traitName", "property"])
            val_col = _pick_col(headers, ["measurementValue", "measurement_value", "value"])
            unit_col = _pick_col(headers, ["measurementUnit", "measurement_unit", "unit"])
            ref_col = _pick_col(headers, ["measurementDeterminedBy", "source", "reference"])

            batch = []
            for row in reader:
                tid = (row.get(tax_col or "", "") or "").strip()
                oid = (row.get(occ_col or "", "") or "").strip()
                resolved_key = tid or occ_to_taxon.get(oid, "")
                if not resolved_key or resolved_key not in id_to_name:
                    continue
                sci, norm, _ = id_to_name[resolved_key]
                t_key = (row.get(type_col or "", "") or "").strip() or "measurement"
                raw_val = (row.get(val_col or "", "") or "").strip()
                unit = (row.get(unit_col or "", "") or "").strip()
                ref = (row.get(ref_col or "", "") or "").strip()
                if not raw_val:
                    continue
                num_val = _parse_float(raw_val)

                batch.append(("pantheria_pzr", norm, sci, t_key, raw_val, num_val, unit, ref))

                entry = per_species.setdefault(
                    norm,
                    {
                        "scientific_name": sci,
                        "mass_g": [],
                        "mass_kg": [],
                        "length_mm": [],
                        "lifespan_yr": [],
                        "traits": {},
                    },
                )
                entry["traits"][t_key] = f"{raw_val} {unit}".strip()
                key_l = t_key.lower()
                unit_l = unit.lower()
                if num_val is not None:
                    if "mass" in key_l or "weight" in key_l:
                        if "kg" in unit_l or "kilogram" in unit_l:
                            entry["mass_kg"].append(num_val)
                        else:
                            entry["mass_g"].append(num_val)
                    elif "length" in key_l or "head-body" in key_l or "body_length" in key_l:
                        if "mm" in unit_l:
                            entry["length_mm"].append(num_val)
                        elif "cm" in unit_l:
                            entry["length_mm"].append(num_val * 10.0)
                        elif "m" == unit_l:
                            entry["length_mm"].append(num_val * 1000.0)
                        else:
                            entry["length_mm"].append(num_val)
                    elif "longevity" in key_l or "lifespan" in key_l:
                        if "month" in unit_l:
                            entry["lifespan_yr"].append(num_val / 12.0)
                        else:
                            entry["lifespan_yr"].append(num_val)

                if len(batch) >= 5000:
                    conn.executemany(
                        """
                        INSERT INTO trait_measurements
                        (source_dataset, norm_name, scientific_name, trait_key, raw_value, num_value, unit, source_ref)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        batch,
                    )
                    meas_count += len(batch)
                    batch.clear()
            if batch:
                conn.executemany(
                    """
                    INSERT INTO trait_measurements
                    (source_dataset, norm_name, scientific_name, trait_key, raw_value, num_value, unit, source_ref)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                meas_count += len(batch)

    summary_batch = []
    for norm, info in per_species.items():
        masses_kg = list(info["mass_kg"]) + [g / 1000.0 for g in info["mass_g"]]
        lengths_mm = info["length_mm"]
        lifespans = info["lifespan_yr"]
        summary_batch.append(
            (
                norm,
                info["scientific_name"],
                "pantheria_pzr",
                min(masses_kg) if masses_kg else None,
                max(masses_kg) if masses_kg else None,
                min(lengths_mm) if lengths_mm else None,
                max(lengths_mm) if lengths_mm else None,
                max(lifespans) if lifespans else None,
                json.dumps(info["traits"], ensure_ascii=False),
            )
        )

    conn.executemany(
        """
        INSERT OR REPLACE INTO trait_summaries
        (norm_name, scientific_name, source_dataset, mass_kg_min, mass_kg_max, size_min_mm, size_max_mm, lifespan_years, traits_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        summary_batch,
    )
    conn.commit()
    conn.close()

    return {
        "source": "pantheria_pzr",
        "output_db": str(out_db),
        "taxa_imported": taxa_count,
        "measurements_imported": meas_count,
        "species_summarized": len(summary_batch),
        "elapsed_sec": round(time.time() - t0, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Import PanTHERIA PZR Darwin Core files into traits.db")
    parser.add_argument("--pzr-dir", default=r"C:\LifeDex\PZR", help="Path to PZR folder")
    parser.add_argument("--out", default=r"C:\LifeDex\data\traits.db", help="Output SQLite DB path")
    args = parser.parse_args()
    result = import_pzr(Path(args.pzr_dir), Path(args.out))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
