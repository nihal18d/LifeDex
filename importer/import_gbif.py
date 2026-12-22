import json
import sqlite3
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "lifedex.db"

RANK_TO_KINGDOM = {
    "PLANTAE": "Plant",
    "FUNGI": "Fungus",
    "ANIMALIA": "Animal",
    "BACTERIA": "Bacteria",
    "CHROMISTA": "Protist",
    "PROTOZOA": "Protist",
}


def import_gbif_species(query: str = "Panthera", limit: int = 50, db_path: Path = DB_PATH) -> int:
    url = "https://api.gbif.org/v1/species/search?" + urllib.parse.urlencode(
        {"q": query, "rank": "SPECIES", "status": "ACCEPTED", "limit": str(min(limit, 200))}
    )
    req = urllib.request.Request(url, headers={"User-Agent": "LifeDex/0.2 (local encyclopedia)"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    results = payload.get("results") or []
    inserted = 0

    conn = sqlite3.connect(db_path)
    try:
        for rec in results:
            sci = (rec.get("canonicalName") or rec.get("scientificName") or "").strip()
            if not sci:
                continue
            common = (rec.get("vernacularName") or sci).strip()
            kingdom = RANK_TO_KINGDOM.get((rec.get("kingdom") or "").upper(), rec.get("kingdom") or "Unclassified")
            extinct = 1 if rec.get("extinct") else 0
            traits = json.dumps(
                {
                    "gbif_key": rec.get("key"),
                    "phylum": rec.get("phylum"),
                    "class": rec.get("class"),
                    "order": rec.get("order"),
                    "family": rec.get("family"),
                },
                ensure_ascii=False,
            )
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO taxa (
                    parent_id, scientific_name, common_name_en, plain_summary,
                    kingdom_group, size_min_mm, size_max_mm, habitat_mask, diet_mask,
                    era_mask, ext_traits, is_extinct, conservation_status
                ) VALUES (NULL, ?, ?, ?, ?, NULL, NULL, 0, 0, 0, ?, ?, NULL)
                """,
                (sci, common, f"Imported from GBIF ({kingdom}).", kingdom, traits, extinct),
            )
            if cur.rowcount > 0:
                inserted += 1

        conn.execute(
            "INSERT INTO import_batches (source, query_params, imported_count) VALUES (?, ?, ?)",
            ("gbif", f"q={query}&limit={limit}", inserted),
        )
        conn.execute("INSERT INTO taxa_fts(taxa_fts) VALUES('rebuild')")
        conn.commit()
    finally:
        conn.close()

    return inserted


if __name__ == "__main__":
    n = import_gbif_species("Aves", limit=30)
    print(f"Imported {n} new GBIF species.")
