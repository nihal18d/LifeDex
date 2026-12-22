import hashlib
import importlib.util
import json
import mimetypes
import sys
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from graph.queries import (  # noqa: E402
    compare_taxa,
    get_backbone_taxon,
    get_database_overview,
    get_taxon_dossier,
    list_backbone_facets,
    search_backbone,
    search_taxa,
)


def _load_module(module_name: str, file_path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module {module_name} from {file_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_media_mod = _load_module("lifedex_media_resolver", ROOT / "media-resolver" / "resolver.py")
_names_mod = _load_module("lifedex_names_resolver", ROOT / "names-resolver" / "resolver.py")
_gbif_mod = _load_module("lifedex_gbif_importer", ROOT / "importer" / "import_gbif.py")

media_resolver = _media_mod.MediaResolver()
names_resolver = _names_mod.NamesResolver()

UI_DIR = ROOT / "ui"
SILHOUETTES_DIR = ROOT / "data" / "silhouettes"
PROXY_CACHE_DIR = ROOT / "data" / "img_proxy_cache"
ENRICH_CACHE_DIR = ROOT / "data" / "enrich_cache"

IUCN_QIDS = {
    "Q211005": "LC",
    "Q719675": "NT",
    "Q278113": "VU",
    "Q11394": "EN",
    "Q219127": "CR",
    "Q237350": "EW",
    "Q237350": "EX",
}


def _safe_write(handler: BaseHTTPRequestHandler, raw: bytes) -> None:
    try:
        handler.wfile.write(raw)
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        return


def _json_response(handler: BaseHTTPRequestHandler, payload: object, status: int = 200) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        return
    _safe_write(handler, raw)


def _file_response(handler: BaseHTTPRequestHandler, path: Path, cache_max_age: int = 0) -> None:
    resolved = path.resolve()
    if not resolved.exists() or not resolved.is_file():
        _json_response(handler, {"error": "Not found"}, status=404)
        return
    ctype, _ = mimetypes.guess_type(str(resolved))
    if resolved.suffix == ".svg":
        ctype = "image/svg+xml"
    elif resolved.suffix == ".html":
        ctype = "text/html"
    raw = resolved.read_bytes()
    header_ctype = (
        f"{ctype}; charset=utf-8"
        if ctype and (ctype.startswith("text/") or ctype == "application/javascript")
        else (ctype or "application/octet-stream")
    )
    try:
        handler.send_response(200)
        handler.send_header("Content-Type", header_ctype)
        handler.send_header("Content-Length", str(len(raw)))
        if cache_max_age > 0:
            handler.send_header("Cache-Control", f"public, max-age={cache_max_age}")
        else:
            handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        return
    _safe_write(handler, raw)


def _fetch_json(url: str, timeout: float = 5.0) -> dict[str, Any] | None:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "LifeDex/0.5 (offline-first encyclopedia; local enricher)",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read(1_000_000).decode("utf-8", errors="replace"))
    except Exception:
        return None


def _enrich_taxon(sci: str, offline: bool = False) -> dict[str, Any]:
    key = hashlib.sha256(sci.strip().lower().encode("utf-8")).hexdigest()
    cache_file = ENRICH_CACHE_DIR / f"{key}.json"
    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            cached["cached"] = True
            return cached
        except Exception:
            pass

    if offline:
        return {"scientific_name": sci, "cached": False, "offline": True}

    out: dict[str, Any] = {
        "scientific_name": sci,
        "common_name_en": None,
        "summary": None,
        "description": None,
        "conservation_status": None,
        "wikipedia_url": None,
        "source": "wikipedia+wikidata",
        "cached": False,
    }

    slug = urllib.parse.quote(sci.strip().replace(" ", "_"))
    wiki = _fetch_json(f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}")
    if isinstance(wiki, dict) and wiki.get("type") != "disambiguation":
        extract = (wiki.get("extract") or "").strip()
        if extract:
            out["summary"] = extract
        desc = (wiki.get("description") or "").strip()
        if desc:
            out["description"] = desc
        title = (wiki.get("title") or "").strip()
        if title and title.lower() != sci.strip().lower():
            out["common_name_en"] = title
        desktop = ((wiki.get("content_urls") or {}).get("desktop") or {}).get("page")
        if desktop:
            out["wikipedia_url"] = desktop

    q_sci = urllib.parse.quote(sci.strip())
    wd = _fetch_json(
        f"https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q_sci}&language=en&type=item&limit=1&format=json"
    )
    hits = (wd or {}).get("search") or []
    if hits:
        qid = hits[0].get("id")
        if qid:
            ent = _fetch_json(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json")
            entity = ((ent or {}).get("entities") or {}).get(qid) or {}
            labels = entity.get("labels") or {}
            if not out["common_name_en"] and (labels.get("en") or {}).get("value"):
                out["common_name_en"] = labels["en"]["value"]
            claims = entity.get("claims") or {}
            for claim in claims.get("P141") or []:
                mainsnak = claim.get("mainsnak") or {}
                datavalue = (mainsnak.get("datavalue") or {}).get("value") or {}
                status_qid = datavalue.get("id")
                if status_qid in IUCN_QIDS:
                    out["conservation_status"] = IUCN_QIDS[status_qid]
                    break

    ENRICH_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def _proxy_image(handler: BaseHTTPRequestHandler, raw_url: str) -> None:
    parsed_img = urllib.parse.urlparse(raw_url)
    if parsed_img.scheme not in ("http", "https") or not parsed_img.netloc:
        _file_response(handler, SILHOUETTES_DIR / "default.svg", cache_max_age=86400)
        return

    digest = hashlib.sha256(raw_url.encode("utf-8")).hexdigest()
    bin_path = PROXY_CACHE_DIR / f"{digest}.bin"
    ctype_path = PROXY_CACHE_DIR / f"{digest}.ctype"

    if not bin_path.exists():
        req = urllib.request.Request(
            raw_url,
            headers={
                "User-Agent": "LifeDex/0.5 (offline-first encyclopedia; local proxy)",
                "Accept": "image/*,*/*;q=0.8",
                "Referer": f"{parsed_img.scheme}://{parsed_img.netloc}/",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                data = resp.read(8_000_000)
                if not ctype.startswith("image/") or len(data) < 64:
                    _file_response(handler, SILHOUETTES_DIR / "default.svg", cache_max_age=3600)
                    return
                PROXY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                bin_path.write_bytes(data)
                ctype_path.write_text(ctype, encoding="utf-8")
        except Exception:
            _file_response(handler, SILHOUETTES_DIR / "default.svg", cache_max_age=3600)
            return

    ctype = ctype_path.read_text(encoding="utf-8").strip() if ctype_path.exists() else "image/jpeg"
    raw_bytes = bin_path.read_bytes()
    try:
        handler.send_response(200)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Length", str(len(raw_bytes)))
        handler.send_header("Cache-Control", "public, max-age=86400")
        handler.end_headers()
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        return
    _safe_write(handler, raw_bytes)


class LifeDexHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            _file_response(self, UI_DIR / "index.html")
            return

        if path.startswith("/data/silhouettes/"):
            safe_name = Path(path).name
            candidate = SILHOUETTES_DIR / safe_name
            if candidate.parent.resolve() != SILHOUETTES_DIR.resolve():
                _json_response(self, {"error": "Forbidden"}, status=403)
                return
            _file_response(self, candidate, cache_max_age=86400)
            return

        if path == "/api/media/proxy":
            raw_url = (qs.get("url") or [""])[0]
            _proxy_image(self, raw_url)
            return

        if path == "/api/enrich":
            sci = (qs.get("sci") or [""])[0]
            offline = (qs.get("offline") or ["0"])[0] == "1"
            if not sci:
                _json_response(self, {"error": "Missing sci"}, status=400)
                return
            _json_response(self, _enrich_taxon(sci, offline=offline))
            return

        if path == "/api/overview":
            _json_response(self, get_database_overview())
            return

        if path == "/api/backbone/facets":
            _json_response(self, list_backbone_facets())
            return

        if path == "/api/taxa":
            q = (qs.get("q") or [""])[0]
            kingdom = (qs.get("kingdom") or [""])[0] or None
            sort_by = (qs.get("sort") or ["name"])[0]
            include_extinct = (qs.get("extinct") or ["1"])[0] != "0"
            try:
                limit = int((qs.get("limit") or ["5000"])[0] or "5000")
            except ValueError:
                limit = 5000
            try:
                offset = int((qs.get("offset") or ["0"])[0] or "0")
            except ValueError:
                offset = 0
            items = search_taxa(
                query=q,
                kingdom_group=kingdom,
                include_extinct=include_extinct,
                sort_by=sort_by,
                limit=limit,
                offset=offset,
            )
            overview = get_database_overview()
            _json_response(
                self,
                {
                    "items": items,
                    "kingdoms": [k["kingdom_group"] for k in overview["kingdom_counts"]],
                    "overview": overview,
                    "total_taxa": overview["total_taxa"],
                    "total_edges": overview["total_edges"],
                },
            )
            return

        if path == "/api/backbone/taxa":
            q = (qs.get("q") or [""])[0]
            kingdom = (qs.get("kingdom") or [""])[0] or None
            rank = (qs.get("rank") or [""])[0] or None
            status = (qs.get("status") or [""])[0] or None
            auth = (qs.get("auth") or [""])[0]
            lineage = (qs.get("lineage") or [""])[0]
            has_interactions = (qs.get("has_interactions") or ["0"])[0] == "1"
            sort_by = (qs.get("sort") or ["name"])[0]
            include_extinct = (qs.get("extinct") or ["1"])[0] != "0"
            try:
                limit = int((qs.get("limit") or ["100"])[0] or "100")
            except ValueError:
                limit = 100
            try:
                offset = int((qs.get("offset") or ["0"])[0] or "0")
            except ValueError:
                offset = 0
            payload = search_backbone(
                query=q,
                kingdom=kingdom,
                rank=rank,
                status=status,
                authorship_q=auth,
                lineage_q=lineage,
                has_interactions=has_interactions,
                include_extinct=include_extinct,
                sort_by=sort_by,
                limit=limit,
                offset=offset,
            )
            _json_response(self, payload)
            return

        if path.startswith("/api/backbone/taxon/"):
            col_id = urllib.parse.unquote(path.split("/api/backbone/taxon/", 1)[-1]).strip()
            if not col_id:
                _json_response(self, {"error": "Invalid backbone taxon id"}, status=400)
                return
            dossier = get_backbone_taxon(col_id)
            if not dossier:
                _json_response(self, {"error": "Backbone taxon not found"}, status=404)
                return
            media_resolver.set_priority_taxon(dossier["scientific_name"])
            _json_response(self, dossier)
            return

        if path.startswith("/api/taxon/"):
            raw_id = path.rsplit("/", 1)[-1]
            if not raw_id.isdigit():
                _json_response(self, {"error": "Invalid taxon id"}, status=400)
                return
            dossier = get_taxon_dossier(int(raw_id))
            if not dossier:
                _json_response(self, {"error": "Taxon not found"}, status=404)
                return
            media_resolver.set_priority_taxon(dossier["scientific_name"])
            _json_response(self, dossier)
            return

        if path == "/api/compare":
            raw_ids = (qs.get("ids") or [""])[0]
            ids = [int(part.strip()) for part in raw_ids.split(",") if part.strip().isdigit()]
            _json_response(self, {"items": compare_taxa(ids[:4])})
            return

        if path == "/api/media/gallery":
            sci = (qs.get("sci") or [""])[0]
            en = (qs.get("en") or [sci])[0]
            kingdom = (qs.get("kingdom") or [""])[0]
            offline = (qs.get("offline") or ["0"])[0] == "1"
            refresh = (qs.get("refresh") or ["0"])[0] == "1"
            try:
                limit = max(6, min(9, int((qs.get("limit") or ["9"])[0] or "9")))
            except ValueError:
                limit = 9
            if not sci:
                _json_response(self, {"error": "Missing sci"}, status=400)
                return
            payload = media_resolver.resolve_gallery(
                scientific_name=sci,
                common_name=en,
                kingdom_group=kingdom,
                limit=limit,
                offline_only=offline,
                force_refresh=refresh,
                priority=True,
            )
            for it in payload.get("items") or []:
                if it.get("is_fallback_svg"):
                    it["proxy_url"] = it.get("thumb_url") or "/data/silhouettes/default.svg"
                else:
                    src_url = it.get("thumb_url") or it.get("image_url") or ""
                    it["proxy_url"] = "/api/media/proxy?" + urllib.parse.urlencode({"url": src_url})
            _json_response(self, payload)
            return

        if path == "/api/names":
            sci = (qs.get("sci") or [""])[0]
            en = (qs.get("en") or [sci])[0]
            offline = (qs.get("offline") or ["0"])[0] == "1"
            refresh = (qs.get("refresh") or ["0"])[0] == "1"
            include_all = (qs.get("all") or ["1"])[0] != "0"
            langs_raw = (qs.get("langs") or [""])[0]
            langs = [x.strip() for x in langs_raw.split(",") if x.strip()] or None
            if not sci:
                _json_response(self, {"error": "Missing sci"}, status=400)
                return
            _json_response(
                self,
                names_resolver.resolve(
                    scientific_name=sci,
                    fallback_en=en,
                    languages=langs,
                    offline_only=offline,
                    force_refresh=refresh,
                    include_all=include_all,
                ),
            )
            return

        if path == "/api/cache":
            proxy_files = 0
            proxy_bytes = 0
            if PROXY_CACHE_DIR.exists():
                for p in PROXY_CACHE_DIR.glob("*.bin"):
                    proxy_files += 1
                    proxy_bytes += p.stat().st_size
            _json_response(
                self,
                {
                    "media": media_resolver.cache_stats(),
                    "names": names_resolver.cache_stats(),
                    "proxy": {"files": proxy_files, "kb": round(proxy_bytes / 1024, 1)},
                },
            )
            return

        _json_response(self, {"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        length_header = self.headers.get("Content-Length", "0")
        length = int(length_header) if length_header.isdigit() else 0
        body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            data = json.loads(body) if body.strip() else {}
        except json.JSONDecodeError:
            data = {}

        if parsed.path == "/api/cache/clear":
            cleared_media = media_resolver.clear_cache()
            cleared_names = names_resolver.clear_cache()
            cleared_proxy = 0
            if PROXY_CACHE_DIR.exists():
                for p in PROXY_CACHE_DIR.iterdir():
                    try:
                        if p.suffix == ".bin":
                            cleared_proxy += 1
                        p.unlink()
                    except Exception:
                        pass
            for d in (ENRICH_CACHE_DIR,):
                if d.exists():
                    for p in d.iterdir():
                        try:
                            p.unlink()
                        except Exception:
                            pass
            _json_response(
                self,
                {"cleared": {"media": cleared_media, "names": cleared_names, "proxy": cleared_proxy}},
            )
            return

        if parsed.path == "/api/names/pin":
            langs = data.get("languages") or []
            pinned = names_resolver.set_pinned_languages([str(x) for x in langs])
            _json_response(self, {"pinned_languages": pinned})
            return

        if parsed.path == "/api/import/gbif":
            query = str(data.get("query") or "Mammalia").strip()
            try:
                limit = max(1, min(200, int(data.get("limit") or 100)))
            except (TypeError, ValueError):
                limit = 100
            imported = _gbif_mod.import_gbif_species(query=query, limit=limit)
            _json_response(self, {"imported": imported, "query": query})
            return

        _json_response(self, {"error": "Not found"}, status=404)


def main() -> None:
    host = "127.0.0.1"
    port = 8765
    server = ThreadingHTTPServer((host, port), LifeDexHandler)
    print(f"LifeDex running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
