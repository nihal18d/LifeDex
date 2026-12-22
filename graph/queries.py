import json
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "lifedex.db"
BACKBONE_PATH = ROOT / "data" / "backbone.db"
TRAITS_PATH = ROOT / "data" / "traits.db"

REL_LABELS = {
    1: "prey",
    2: "predator",
    3: "scavenger",
    4: "symbiont",
    5: "host_parasite",
}

HABITAT_BITS = {
    1: "marine",
    2: "freshwater",
    4: "terrestrial",
    8: "aerial_arboreal",
    16: "host_internal",
}

DIET_BITS = {
    1: "autotroph",
    2: "herbivore",
    4: "carnivore",
    8: "omnivore",
    16: "saprotroph",
}

ERA_BITS = {
    1: "micro_cellular",
    2: "paleozoic",
    4: "mesozoic",
    8: "cenozoic_modern",
}

SORT_CLAUSES = {
    "name": "t.common_name_en ASC",
    "name_desc": "t.common_name_en DESC",
    "size_asc": "COALESCE(t.size_min_mm, 1e18) ASC, t.common_name_en ASC",
    "size_desc": "COALESCE(t.size_max_mm, -1) DESC, t.common_name_en ASC",
    "extinct_first": "t.is_extinct DESC, t.common_name_en ASC",
    "completeness_desc": "t.common_name_en ASC",
}


def decode_mask(value: int | None, mapping: dict[int, str]) -> list[str]:
    if not value:
        return []
    return [label for bit, label in mapping.items() if value & bit]


def _norm_name(name: str) -> str:
    return " ".join(str(name or "").strip().lower().split())


def compute_completeness(row: dict[str, Any]) -> tuple[int, list[str]]:
    fields = {
        "plain_summary": bool(row.get("plain_summary")),
        "size_range": row.get("size_min_mm") is not None and row.get("size_max_mm") is not None,
        "mass_range": row.get("mass_kg_min") is not None or row.get("mass_kg_max") is not None,
        "lineage_path": bool(row.get("lineage_path")),
        "habitat_mask": bool(row.get("habitat_mask")),
        "diet_mask": bool(row.get("diet_mask")),
        "era_mask": bool(row.get("era_mask")),
        "ext_traits": bool(row.get("ext_traits")),
        "conservation_status": bool(row.get("conservation_status")),
        "notes_ecology": bool(row.get("notes_ecology")),
    }
    missing = [k for k, ok in fields.items() if not ok]
    pct = round((sum(1 for ok in fields.values() if ok) / len(fields)) * 100)
    return pct, missing


def _parse_lineage_steps(lineage: str | None, kingdom: str) -> list[dict[str, Any]]:
    if not lineage:
        return []
    steps = [
        part.strip()
        for part in lineage.replace(">", "|").replace(";", "|").split("|")
        if part.strip()
    ]
    return [
        {
            "id": step,
            "common_name_en": step,
            "scientific_name": step,
            "kingdom_group": kingdom,
            "is_extinct": 0,
        }
        for step in steps[:-1]
    ]


def _attach_sqlite_db(conn: sqlite3.Connection, schema: str, db_path: Path) -> None:
    if not db_path.exists() or db_path.stat().st_size <= 0:
        return
    try:
        resolved = str(db_path.resolve()).replace("'", "''")
        conn.execute(f"ATTACH DATABASE '{resolved}' AS {schema}")
    except sqlite3.OperationalError:
        pass


def get_connection(
    db_path: Path = DB_PATH,
    attach_backbone: bool = True,
    backbone_path: Path = BACKBONE_PATH,
    attach_traits: bool = True,
    traits_path: Path = TRAITS_PATH,
) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if attach_backbone:
        _attach_sqlite_db(conn, "bb", backbone_path)
    if attach_traits:
        _attach_sqlite_db(conn, "tr", traits_path)
    return conn


def _has_attached_table(conn: sqlite3.Connection, schema: str, table: str) -> bool:
    if schema != "main":
        attached = {row[1] for row in conn.execute("PRAGMA database_list").fetchall()}
        if schema not in attached:
            return False
    catalog = "sqlite_master" if schema == "main" else "sqlite_schema"
    try:
        row = conn.execute(
            f"SELECT 1 FROM {schema}.{catalog} WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
        return row is not None
    except sqlite3.OperationalError:
        return False


def _row_to_taxon(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["source"] = item.get("source") or "lifedex"
    item["habitats"] = decode_mask(item.get("habitat_mask"), HABITAT_BITS)
    item["diets"] = decode_mask(item.get("diet_mask"), DIET_BITS)
    item["eras"] = decode_mask(item.get("era_mask"), ERA_BITS)

    raw_traits = item.get("ext_traits")
    if raw_traits:
        try:
            item["ext_traits_parsed"] = json.loads(raw_traits)
        except json.JSONDecodeError:
            item["ext_traits_parsed"] = {"_raw": raw_traits}
    else:
        item["ext_traits_parsed"] = {}

    item["conservation_display"] = item.get("conservation_status") or "Unrecorded"
    pct, missing = compute_completeness(item)
    item["completeness"] = pct
    item["missing_fields"] = missing
    return item


def get_database_overview(
    db_path: Path = DB_PATH,
    backbone_path: Path = BACKBONE_PATH,
    traits_path: Path = TRAITS_PATH,
) -> dict[str, Any]:
    with get_connection(
        db_path=db_path,
        attach_backbone=True,
        backbone_path=backbone_path,
        attach_traits=True,
        traits_path=traits_path,
    ) as conn:
        total_taxa = conn.execute("SELECT COUNT(*) FROM taxa").fetchone()[0]
        total_extinct = conn.execute("SELECT COUNT(*) FROM taxa WHERE is_extinct = 1").fetchone()[0]
        total_edges = conn.execute("SELECT COUNT(*) FROM interactions").fetchone()[0]
        try:
            total_facts = conn.execute("SELECT COUNT(*) FROM taxon_facts").fetchone()[0]
        except sqlite3.OperationalError:
            total_facts = 0

        kingdom_rows = conn.execute(
            """
            SELECT kingdom_group, COUNT(*) AS cnt, COALESCE(SUM(is_extinct), 0) AS extinct_cnt
            FROM taxa
            GROUP BY kingdom_group
            ORDER BY cnt DESC, kingdom_group ASC
            """
        ).fetchall()

        try:
            batches = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, source, query_params, imported_count, created_at
                    FROM import_batches
                    ORDER BY id DESC
                    LIMIT 25
                    """
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            batches = []

        backbone_info: dict[str, Any] = {
            "attached": False,
            "path": str(backbone_path),
            "size_mb": round(backbone_path.stat().st_size / 1_048_576, 1) if backbone_path.exists() else 0.0,
            "taxa": 0,
            "properties": 0,
            "interactions": 0,
        }
        if _has_attached_table(conn, "bb", "taxa"):
            backbone_info["attached"] = True
            backbone_info["taxa"] = conn.execute("SELECT COUNT(*) FROM bb.taxa").fetchone()[0]
            if _has_attached_table(conn, "bb", "taxon_properties"):
                backbone_info["properties"] = conn.execute("SELECT COUNT(*) FROM bb.taxon_properties").fetchone()[0]
            if _has_attached_table(conn, "bb", "col_interactions"):
                backbone_info["interactions"] = conn.execute("SELECT COUNT(*) FROM bb.col_interactions").fetchone()[0]

        traits_info: dict[str, Any] = {
            "attached": False,
            "path": str(traits_path),
            "size_mb": round(traits_path.stat().st_size / 1_048_576, 1) if traits_path.exists() else 0.0,
            "taxa": 0,
            "measurements": 0,
            "summaries": 0,
        }
        if _has_attached_table(conn, "tr", "trait_summaries"):
            traits_info["attached"] = True
            traits_info["summaries"] = conn.execute("SELECT COUNT(*) FROM tr.trait_summaries").fetchone()[0]
            if _has_attached_table(conn, "tr", "trait_taxa"):
                traits_info["taxa"] = conn.execute("SELECT COUNT(*) FROM tr.trait_taxa").fetchone()[0]
            if _has_attached_table(conn, "tr", "trait_measurements"):
                traits_info["measurements"] = conn.execute("SELECT COUNT(*) FROM tr.trait_measurements").fetchone()[0]

    return {
        "total_taxa": total_taxa,
        "total_extinct": total_extinct,
        "total_edges": total_edges,
        "total_facts": total_facts,
        "kingdom_counts": [dict(r) for r in kingdom_rows],
        "batches": batches,
        "backbone": backbone_info,
        "traits": traits_info,
    }


def list_backbone_facets(
    db_path: Path = DB_PATH,
    backbone_path: Path = BACKBONE_PATH,
) -> dict[str, list[str]]:
    if not backbone_path.exists():
        return {"kingdoms": [], "ranks": [], "statuses": []}
    with get_connection(db_path=db_path, attach_backbone=True, backbone_path=backbone_path, attach_traits=False) as conn:
        if not _has_attached_table(conn, "bb", "taxa"):
            return {"kingdoms": [], "ranks": [], "statuses": []}
        kingdoms = [
            r[0]
            for r in conn.execute("SELECT name FROM bb.kingdoms ORDER BY name ASC LIMIT 100").fetchall()
            if r[0]
        ]
        ranks = [
            r[0]
            for r in conn.execute("SELECT name FROM bb.ranks ORDER BY name ASC LIMIT 100").fetchall()
            if r[0]
        ]
        statuses = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT status FROM bb.taxa WHERE status IS NOT NULL AND status != '' ORDER BY status ASC LIMIT 50"
            ).fetchall()
            if r[0]
        ]
        return {"kingdoms": kingdoms, "ranks": ranks, "statuses": statuses}


def search_taxa(
    query: str = "",
    kingdom_group: str | None = None,
    include_extinct: bool = True,
    sort_by: str = "name",
    limit: int = 5000,
    offset: int = 0,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    cleaned = query.strip()
    params: list[Any] = []
    order_sql = SORT_CLAUSES.get(sort_by, SORT_CLAUSES["name"])
    safe_limit = max(1, min(10000, int(limit)))
    safe_offset = max(0, int(offset))

    with get_connection(db_path=db_path, attach_backbone=False, attach_traits=False) as conn:
        if cleaned:
            fts_query = " ".join(f'"{tok.replace(chr(34), "")}"*' for tok in cleaned.split() if tok)
            sql = """
                SELECT t.*
                FROM taxa_fts f
                JOIN taxa t ON t.id = f.rowid
                WHERE taxa_fts MATCH ?
            """
            params.append(fts_query)
            if kingdom_group:
                sql += " AND t.kingdom_group = ?"
                params.append(kingdom_group)
            if not include_extinct:
                sql += " AND t.is_extinct = 0"
            sql += f" ORDER BY bm25(taxa_fts), {order_sql} LIMIT ? OFFSET ?"
            params.extend([safe_limit, safe_offset])
            rows = conn.execute(sql, params).fetchall()
        else:
            sql = "SELECT t.* FROM taxa t WHERE 1=1"
            if kingdom_group:
                sql += " AND t.kingdom_group = ?"
                params.append(kingdom_group)
            if not include_extinct:
                sql += " AND t.is_extinct = 0"
            sql += f" ORDER BY {order_sql} LIMIT ? OFFSET ?"
            params.extend([safe_limit, safe_offset])
            rows = conn.execute(sql, params).fetchall()

        items = [_row_to_taxon(r) for r in rows]
        if sort_by == "completeness_desc":
            items.sort(key=lambda x: (-x["completeness"], x["common_name_en"]))
        return items


def _build_fts_query(cleaned: str) -> str:
    tokens = [tok.replace('"', "").replace("*", "").strip() for tok in cleaned.split()]
    tokens = [t for t in tokens if t]
    return " ".join(f'"{t}"*' for t in tokens)


def search_backbone(
    query: str = "",
    kingdom: str | None = None,
    rank: str | None = None,
    status: str | None = None,
    authorship_q: str = "",
    lineage_q: str = "",
    has_interactions: bool = False,
    include_extinct: bool = True,
    sort_by: str = "name",
    limit: int = 100,
    offset: int = 0,
    db_path: Path = DB_PATH,
    backbone_path: Path = BACKBONE_PATH,
) -> dict[str, Any]:
    if not backbone_path.exists():
        return {"items": [], "total": 0, "has_more": False, "attached": False}

    cleaned = query.strip()
    auth_clean = authorship_q.strip()
    lin_clean = lineage_q.strip()
    safe_limit = max(1, min(250, int(limit)))
    safe_offset = max(0, int(offset))

    with get_connection(db_path=db_path, attach_backbone=True, backbone_path=backbone_path, attach_traits=False) as conn:
        if not _has_attached_table(conn, "bb", "taxa"):
            return {"items": [], "total": 0, "has_more": False, "attached": False}

        where_parts: list[str] = []
        params: list[Any] = []

        if not include_extinct:
            where_parts.append("t.is_extinct = 0")
        if kingdom:
            where_parts.append("k.name = ?")
            params.append(kingdom)
        if rank:
            where_parts.append("r.name = ?")
            params.append(rank)
        if status:
            where_parts.append("t.status = ?")
            params.append(status.lower())
        if auth_clean:
            where_parts.append("t.authorship LIKE ?")
            params.append(f"%{auth_clean}%")
        if lin_clean:
            where_parts.append("t.parent_lineage LIKE ?")
            params.append(f"%{lin_clean}%")
        if has_interactions and _has_attached_table(conn, "bb", "col_interactions"):
            where_parts.append("EXISTS (SELECT 1 FROM bb.col_interactions ci WHERE ci.source_id = t.id)")

        use_fts = bool(cleaned) and _has_attached_table(conn, "bb", "taxa_fts")
        fts_q = _build_fts_query(cleaned) if use_fts else ""
        has_more = False
        rows: list[sqlite3.Row] = []

        order_fts = {
            "name": "bm25(bb.taxa_fts), t.scientific_name ASC",
            "name_desc": "bm25(bb.taxa_fts), t.scientific_name DESC",
            "rank": "r.name ASC, t.scientific_name ASC",
            "kingdom": "k.name ASC, t.scientific_name ASC",
            "extinct_first": "t.is_extinct DESC, t.scientific_name ASC",
            "completeness_desc": (
                " (CASE WHEN t.authorship IS NOT NULL THEN 1 ELSE 0 END"
                " + CASE WHEN t.parent_lineage IS NOT NULL THEN 1 ELSE 0 END"
                " + CASE WHEN r.name IS NOT NULL THEN 1 ELSE 0 END"
                " + CASE WHEN k.name IS NOT NULL THEN 1 ELSE 0 END) DESC, t.scientific_name ASC"
            ),
        }.get(sort_by, "bm25(bb.taxa_fts), t.scientific_name ASC")

        order_plain = {
            "name": "t.scientific_name ASC",
            "name_desc": "t.scientific_name DESC",
            "rank": "r.name ASC, t.scientific_name ASC",
            "kingdom": "k.name ASC, t.scientific_name ASC",
            "extinct_first": "t.is_extinct DESC, t.scientific_name ASC",
            "completeness_desc": (
                " (CASE WHEN t.authorship IS NOT NULL THEN 1 ELSE 0 END"
                " + CASE WHEN t.parent_lineage IS NOT NULL THEN 1 ELSE 0 END"
                " + CASE WHEN r.name IS NOT NULL THEN 1 ELSE 0 END"
                " + CASE WHEN k.name IS NOT NULL THEN 1 ELSE 0 END) DESC, t.scientific_name ASC"
            ),
        }.get(sort_by, "t.scientific_name ASC")

        if use_fts and fts_q:
            where_sql = (" AND " + " AND ".join(where_parts)) if where_parts else ""
            try:
                rows = conn.execute(
                    f"""
                    SELECT
                        t.id, t.parent_id, t.scientific_name, t.authorship,
                        t.status, t.is_extinct, t.parent_lineage,
                        r.name AS taxon_rank, k.name AS kingdom_name
                    FROM bb.taxa_fts f
                    JOIN bb.taxa t ON t.rowid = f.rowid
                    LEFT JOIN bb.ranks r ON r.id = t.rank_id
                    LEFT JOIN bb.kingdoms k ON k.id = t.kingdom_id
                    WHERE bb.taxa_fts MATCH ? {where_sql}
                    ORDER BY {order_fts}
                    LIMIT ? OFFSET ?
                    """,
                    [fts_q, *params, safe_limit + 1, safe_offset],
                ).fetchall()
                has_more = len(rows) > safe_limit
                rows = rows[:safe_limit]
                total = (
                    conn.execute("SELECT COUNT(*) FROM bb.taxa").fetchone()[0]
                    if (not where_parts and safe_offset == 0 and not has_more)
                    else (safe_offset + len(rows) + (safe_limit if has_more else 0))
                )
            except sqlite3.OperationalError:
                use_fts = False

        if not use_fts:
            if cleaned:
                where_parts.append("t.scientific_name LIKE ?")
                params.append(f"%{cleaned}%")
            where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
            rows = conn.execute(
                f"""
                SELECT
                    t.id, t.parent_id, t.scientific_name, t.authorship,
                    t.status, t.is_extinct, t.parent_lineage,
                    r.name AS taxon_rank, k.name AS kingdom_name
                FROM bb.taxa t
                LEFT JOIN bb.ranks r ON r.id = t.rank_id
                LEFT JOIN bb.kingdoms k ON k.id = t.kingdom_id
                {where_sql}
                ORDER BY {order_plain}
                LIMIT ? OFFSET ?
                """,
                [*params, safe_limit + 1, safe_offset],
            ).fetchall()
            has_more = len(rows) > safe_limit
            rows = rows[:safe_limit]
            total = (
                conn.execute("SELECT COUNT(*) FROM bb.taxa").fetchone()[0]
                if not where_parts
                else (safe_offset + len(rows) + (safe_limit if has_more else 0))
            )

        items: list[dict[str, Any]] = []
        for r in rows:
            kingdom_name = r["kingdom_name"] or "Unplaced"
            lineage = r["parent_lineage"] or ""
            checks = [
                bool(r["scientific_name"]),
                bool(r["authorship"]),
                bool(r["taxon_rank"]),
                bool(r["kingdom_name"]),
                bool(lineage),
            ]
            pct = round((sum(1 for c in checks if c) / len(checks)) * 100)
            items.append(
                {
                    "id": r["id"],
                    "col_id": r["id"],
                    "parent_id": r["parent_id"],
                    "scientific_name": r["scientific_name"],
                    "common_name_en": r["scientific_name"],
                    "authorship": r["authorship"],
                    "taxon_rank": r["taxon_rank"] or "taxon",
                    "kingdom_group": kingdom_name,
                    "lineage_path": lineage,
                    "status": r["status"],
                    "is_extinct": int(r["is_extinct"] or 0),
                    "source": "col_xr",
                    "completeness": pct,
                }
            )
        return {"items": items, "total": total, "has_more": has_more, "attached": True}


def get_backbone_taxon(
    col_id: str,
    db_path: Path = DB_PATH,
    backbone_path: Path = BACKBONE_PATH,
    traits_path: Path = TRAITS_PATH,
) -> dict[str, Any] | None:
    if not backbone_path.exists():
        return None
    with get_connection(
        db_path=db_path,
        attach_backbone=True,
        backbone_path=backbone_path,
        attach_traits=True,
        traits_path=traits_path,
    ) as conn:
        if not _has_attached_table(conn, "bb", "taxa"):
            return None
        row = conn.execute(
            """
            SELECT
                t.id, t.parent_id, t.scientific_name, t.authorship,
                t.status, t.is_extinct, t.parent_lineage,
                r.name AS taxon_rank, k.name AS kingdom_name
            FROM bb.taxa t
            LEFT JOIN bb.ranks r ON r.id = t.rank_id
            LEFT JOIN bb.kingdoms k ON k.id = t.kingdom_id
            WHERE t.id = ?
            """,
            (col_id,),
        ).fetchone()
        if not row:
            return None

        curated_row = conn.execute(
            "SELECT id FROM main.taxa WHERE lower(scientific_name) = lower(?) LIMIT 1",
            (row["scientific_name"],),
        ).fetchone()
        if curated_row:
            dossier = get_taxon_dossier(curated_row["id"], db_path=db_path)
            if dossier:
                dossier["col_id"] = row["id"]
                dossier["source"] = "lifedex+col_xr"
                return dossier

        props = []
        if _has_attached_table(conn, "bb", "taxon_properties"):
            props = [
                dict(p)
                for p in conn.execute(
                    "SELECT prop_name, prop_value FROM bb.taxon_properties WHERE taxon_id = ? LIMIT 200",
                    (col_id,),
                ).fetchall()
            ]

        edges = []
        if _has_attached_table(conn, "bb", "col_interactions"):
            raw_edges = conn.execute(
                """
                SELECT target_id, target_name, rel_type
                FROM bb.col_interactions
                WHERE source_id = ?
                LIMIT 200
                """,
                (col_id,),
            ).fetchall()
            for e in raw_edges:
                rel_raw = (e["rel_type"] or "symbiont").lower()
                rel = (
                    "predator" if "predat" in rel_raw
                    else "prey" if "prey" in rel_raw
                    else "scavenger" if "scaveng" in rel_raw
                    else "host_parasite" if ("parasit" in rel_raw or "host" in rel_raw)
                    else "symbiont"
                )
                edges.append(
                    {
                        "direction": "outgoing",
                        "rel_type": 4,
                        "relation": rel,
                        "strength": 2,
                        "notes": f"COL XR: {e['rel_type']}",
                        "other_id": e["target_id"] or col_id,
                        "other_name": e["target_name"] or e["target_id"] or "Unknown",
                        "other_sci": e["target_name"] or "",
                    }
                )

        parent = None
        if row["parent_id"]:
            p_row = conn.execute(
                "SELECT id, scientific_name, is_extinct FROM bb.taxa WHERE id = ?",
                (row["parent_id"],),
            ).fetchone()
            if p_row:
                parent = {
                    "id": p_row["id"],
                    "common_name_en": p_row["scientific_name"],
                    "scientific_name": p_row["scientific_name"],
                    "kingdom_group": row["kingdom_name"] or "Unplaced",
                    "is_extinct": p_row["is_extinct"],
                }

        children = [
            {
                "id": c["id"],
                "common_name_en": c["scientific_name"],
                "scientific_name": c["scientific_name"],
                "kingdom_group": row["kingdom_name"] or "Unplaced",
                "is_extinct": c["is_extinct"],
            }
            for c in conn.execute(
                "SELECT id, scientific_name, is_extinct FROM bb.taxa WHERE parent_id = ? LIMIT 40",
                (col_id,),
            ).fetchall()
        ]

        trait_summary = None
        matched_trait_name = None
        if _has_attached_table(conn, "tr", "trait_summaries"):
            norm_sci = _norm_name(row["scientific_name"])
            candidates = [norm_sci]
            parts = norm_sci.split()
            if len(parts) >= 2:
                candidates.append(" ".join(parts[:2]))
            for cand in candidates:
                trait_summary = conn.execute(
                    "SELECT * FROM tr.trait_summaries WHERE norm_name = ? LIMIT 1",
                    (cand,),
                ).fetchone()
                if trait_summary:
                    matched_trait_name = cand
                    break

        ext_traits: dict[str, Any] = {
            "authorship": row["authorship"],
            "status": row["status"],
        }
        size_min_mm = None
        size_max_mm = None
        mass_kg_min = None
        mass_kg_max = None
        lifespan_years = None
        source_label = "col_xr"

        if trait_summary:
            source_label = "col_xr+pantheria_pzr"
            size_min_mm = trait_summary["size_min_mm"]
            size_max_mm = trait_summary["size_max_mm"]
            mass_kg_min = trait_summary["mass_kg_min"]
            mass_kg_max = trait_summary["mass_kg_max"]
            lifespan_years = trait_summary["lifespan_years"]
            if matched_trait_name and matched_trait_name != _norm_name(row["scientific_name"]):
                ext_traits["trait_match_basis"] = f"parent_species:{matched_trait_name}"
            try:
                parsed_pzr = json.loads(trait_summary["traits_json"] or "{}")
                if isinstance(parsed_pzr, dict):
                    ext_traits.update(parsed_pzr)
            except json.JSONDecodeError:
                pass

        kingdom = row["kingdom_name"] or "Unplaced"
        lineage = row["parent_lineage"] or ""
        parsed_ancestors = _parse_lineage_steps(lineage, kingdom)

        missing_fields: list[str] = []
        if size_min_mm is None and size_max_mm is None:
            missing_fields.append("size_range")
        if mass_kg_min is None and mass_kg_max is None:
            missing_fields.append("mass_range")
        if lifespan_years is None:
            missing_fields.append("lifespan_years")
        missing_fields.extend(["habitat_mask", "diet_mask", "era_mask", "notes_ecology"])

        filled_count = sum(
            1
            for ok in [
                bool(row["scientific_name"]),
                bool(lineage),
                size_min_mm is not None or size_max_mm is not None,
                mass_kg_min is not None or mass_kg_max is not None,
                lifespan_years is not None,
                bool(edges),
            ]
            if ok
        )
        completeness = round((filled_count / 6) * 100)

        summary_prefix = (
            "COL XR + PanTHERIA PZR backbone entry"
            if trait_summary
            else "COL Extended 2026-11-20 XR backbone entry"
        )

        return {
            "id": row["id"],
            "col_id": row["id"],
            "parent_id": row["parent_id"],
            "scientific_name": row["scientific_name"],
            "common_name_en": row["scientific_name"],
            "authorship": row["authorship"],
            "taxon_rank": row["taxon_rank"] or "taxon",
            "domain_name": None,
            "lineage_path": lineage,
            "plain_summary": f"{summary_prefix} ({row['status'] or 'accepted'}). Checking cached/verified enrichment for summary & conservation status.",
            "kingdom_group": kingdom,
            "size_min_mm": size_min_mm,
            "size_max_mm": size_max_mm,
            "mass_kg_min": mass_kg_min,
            "mass_kg_max": mass_kg_max,
            "lifespan_years": lifespan_years,
            "top_speed_kmh": None,
            "activity_cycle": None,
            "reproduction_mode": None,
            "habitat_summary": None,
            "diet_summary": None,
            "era_label": None,
            "habitat_mask": 0,
            "diet_mask": 0,
            "era_mask": 0,
            "habitats": [],
            "diets": [],
            "eras": [],
            "ext_traits_parsed": ext_traits,
            "conservation_display": "Unrecorded",
            "is_extinct": int(row["is_extinct"] or 0),
            "notes_ecology": None,
            "source": source_label,
            "completeness": completeness,
            "missing_fields": missing_fields,
            "facts": [
                {"category": "col_property", "fact_key": p["prop_name"], "fact_value": p["prop_value"]}
                for p in props
            ],
            "interactions": edges,
            "ancestors": parsed_ancestors if parsed_ancestors else ([parent] if parent else []),
            "children": children,
            "siblings": [],
        }


def get_taxon_dossier(taxon_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_connection(db_path=db_path, attach_backbone=False, attach_traits=False) as conn:
        row = conn.execute("SELECT * FROM taxa WHERE id = ?", (taxon_id,)).fetchone()
        if not row:
            return None

        dossier = _row_to_taxon(row)

        try:
            edges = conn.execute(
                """
                SELECT
                    i.source_id, i.target_id, i.rel_type, i.strength, i.notes,
                    src.common_name_en AS source_name, src.scientific_name AS source_sci,
                    dst.common_name_en AS target_name, dst.scientific_name AS target_sci
                FROM interactions i
                JOIN taxa src ON src.id = i.source_id
                JOIN taxa dst ON dst.id = i.target_id
                WHERE i.source_id = ? OR i.target_id = ?
                """,
                (taxon_id, taxon_id),
            ).fetchall()
            has_extra = True
        except sqlite3.OperationalError:
            edges = conn.execute(
                """
                SELECT
                    i.source_id, i.target_id, i.rel_type,
                    src.common_name_en AS source_name, src.scientific_name AS source_sci,
                    dst.common_name_en AS target_name, dst.scientific_name AS target_sci
                FROM interactions i
                JOIN taxa src ON src.id = i.source_id
                JOIN taxa dst ON dst.id = i.target_id
                WHERE i.source_id = ? OR i.target_id = ?
                """,
                (taxon_id, taxon_id),
            ).fetchall()
            has_extra = False

        links = []
        for e in edges:
            outgoing = e["source_id"] == taxon_id
            links.append(
                {
                    "direction": "outgoing" if outgoing else "incoming",
                    "rel_type": e["rel_type"],
                    "relation": REL_LABELS.get(e["rel_type"], "related"),
                    "strength": e["strength"] if (has_extra and e["strength"] is not None) else 2,
                    "notes": (e["notes"] or "") if has_extra else "",
                    "other_id": e["target_id"] if outgoing else e["source_id"],
                    "other_name": e["target_name"] if outgoing else e["source_name"],
                    "other_sci": e["target_sci"] if outgoing else e["source_sci"],
                }
            )
        dossier["interactions"] = links

        try:
            fact_rows = conn.execute(
                "SELECT category, fact_key, fact_value FROM taxon_facts WHERE taxon_id = ? ORDER BY category, fact_key",
                (taxon_id,),
            ).fetchall()
            dossier["facts"] = [dict(f) for f in fact_rows]
        except sqlite3.OperationalError:
            dossier["facts"] = []

        children = conn.execute(
            """
            SELECT id, common_name_en, scientific_name, kingdom_group, is_extinct
            FROM taxa WHERE parent_id = ? ORDER BY common_name_en
            """,
            (taxon_id,),
        ).fetchall()
        dossier["children"] = [dict(c) for c in children]

        if row["parent_id"] is not None:
            siblings = conn.execute(
                """
                SELECT id, common_name_en, scientific_name, kingdom_group, is_extinct
                FROM taxa WHERE parent_id = ? AND id != ? ORDER BY common_name_en
                """,
                (row["parent_id"], taxon_id),
            ).fetchall()
            dossier["siblings"] = [dict(s) for s in siblings]
        else:
            dossier["siblings"] = []

        parsed_ancestors = _parse_lineage_steps(dossier.get("lineage_path"), row["kingdom_group"])
        if parsed_ancestors:
            dossier["ancestors"] = parsed_ancestors
        else:
            ancestors = []
            seen = {taxon_id}
            curr_parent = row["parent_id"]
            cur_kingdom = row["kingdom_group"]
            while curr_parent is not None and curr_parent not in seen:
                seen.add(curr_parent)
                p_row = conn.execute(
                    "SELECT id, parent_id, common_name_en, scientific_name, kingdom_group, is_extinct FROM taxa WHERE id = ?",
                    (curr_parent,),
                ).fetchone()
                if not p_row:
                    break
                if cur_kingdom and p_row["kingdom_group"] and p_row["kingdom_group"] != cur_kingdom and p_row["kingdom_group"] not in ("Unclassified", "Cellular Life"):
                    break
                ancestors.append(dict(p_row))
                curr_parent = p_row["parent_id"]
            ancestors.reverse()
            dossier["ancestors"] = ancestors

        return dossier


def compare_taxa(taxon_ids: list[int], db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    if not taxon_ids:
        return []
    placeholders = ",".join("?" for _ in taxon_ids)
    with get_connection(db_path=db_path, attach_backbone=False, attach_traits=False) as conn:
        rows = conn.execute(f"SELECT * FROM taxa WHERE id IN ({placeholders})", taxon_ids).fetchall()
    by_id = {r["id"]: _row_to_taxon(r) for r in rows}
    return [by_id[i] for i in taxon_ids if i in by_id]
