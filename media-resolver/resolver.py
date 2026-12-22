from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SILHOUETTES_DIR = ROOT / "data" / "silhouettes"
CACHE_FILE = ROOT / "data" / "media_cache.json"
USER_AGENT = "LifeDex/0.3 (offline-first encyclopedia; local dev)"


@dataclass
class MediaItem:
    scientific_name: str
    source: str
    image_url: str
    thumb_url: str
    source_page: str | None = None
    attribution: str = "Unrecorded"
    is_fallback_svg: bool = False


class MediaResolver:
    def __init__(self, ttl_seconds: int = 86400, timeout_sec: float = 3.5) -> None:
        self.ttl_seconds = ttl_seconds
        self.timeout_sec = timeout_sec
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._active_sci: str = ""
        self._pool = ThreadPoolExecutor(max_workers=6)
        self._load_disk_cache()

    def _load_disk_cache(self) -> None:
        if not CACHE_FILE.exists():
            return
        try:
            raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            now = time.time()
            for k, entry in (raw or {}).items():
                exp = float(entry.get("exp", 0))
                payload = entry.get("payload")
                if exp > now and isinstance(payload, dict):
                    remaining = exp - now
                    self._cache[k] = (time.monotonic() + remaining, payload)
        except Exception:
            pass

    def _save_disk_cache(self) -> None:
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            now_mono = time.monotonic()
            now_wall = time.time()
            out: dict[str, Any] = {}
            for k, (exp_mono, payload) in self._cache.items():
                if exp_mono > now_mono:
                    out[k] = {"exp": now_wall + (exp_mono - now_mono), "payload": payload}
            CACHE_FILE.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def set_priority_taxon(self, scientific_name: str) -> None:
        with self._lock:
            self._active_sci = (scientific_name or "").strip().lower()

    def clear_cache(self) -> int:
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
        if CACHE_FILE.exists():
            try:
                CACHE_FILE.unlink()
            except Exception:
                pass
        return count

    def cache_stats(self) -> dict[str, int]:
        now = time.monotonic()
        with self._lock:
            active = sum(1 for exp, _ in self._cache.values() if exp > now)
        return {"entries": active, "max_ttl_seconds": self.ttl_seconds}

    def google_images_url(self, scientific_name: str, common_name: str = "") -> str:
        query = f"{common_name} {scientific_name}".strip() if common_name else scientific_name
        return "https://www.google.com/search?" + urllib.parse.urlencode({"tbm": "isch", "q": query})

    def _get_json(self, url: str) -> dict[str, Any] | None:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
            return None

    def _wikimedia_gallery(self, sci: str, limit: int = 7) -> list[MediaItem]:
        params = urllib.parse.urlencode({
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": f"{sci} filetype:bitmap",
            "gsrlimit": str(limit),
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": "480",
        })
        data = self._get_json(f"https://commons.wikimedia.org/w/api.php?{params}")
        out: list[MediaItem] = []
        for page in (data or {}).get("query", {}).get("pages", []):
            info = ((page.get("imageinfo") or [None])[0]) or {}
            thumb = info.get("thumburl") or info.get("url")
            if not thumb:
                continue
            meta = info.get("extmetadata") or {}
            artist = ((meta.get("Artist") or {}).get("value") or "Unknown").replace("<", "").replace(">", "")[:60]
            lic = (meta.get("LicenseShortName") or {}).get("value") or "Commons"
            out.append(MediaItem(
                scientific_name=sci,
                source="wikimedia",
                image_url=info.get("url") or thumb,
                thumb_url=thumb,
                source_page=info.get("descriptionurl"),
                attribution=f"{artist} ({lic}) · Wikimedia",
            ))
        return out

    def _gbif_gallery(self, sci: str, limit: int = 5) -> list[MediaItem]:
        match = self._get_json(
            "https://api.gbif.org/v1/species/match?"
            + urllib.parse.urlencode({"name": sci, "strict": "false"})
        )
        key = (match or {}).get("usageKey")
        if not key:
            return []
        occ = self._get_json(
            "https://api.gbif.org/v1/occurrence/search?"
            + urllib.parse.urlencode({"taxonKey": key, "mediaType": "StillImage", "limit": str(limit * 2)})
        )
        out: list[MediaItem] = []
        for rec in (occ or {}).get("results") or []:
            for m in rec.get("media") or []:
                url = m.get("identifier")
                if url and m.get("type") in (None, "StillImage"):
                    out.append(MediaItem(
                        scientific_name=sci,
                        source="gbif",
                        image_url=url,
                        thumb_url=url,
                        source_page=f"https://www.gbif.org/occurrence/{rec.get('key', '')}",
                        attribution=f"{m.get('creator') or 'GBIF'} · GBIF",
                    ))
                    if len(out) >= limit:
                        return out
        return out

    def _openverse_gallery(self, sci: str, limit: int = 4) -> list[MediaItem]:
        data = self._get_json(
            "https://api.openverse.org/v1/images/?"
            + urllib.parse.urlencode({"q": sci, "page_size": str(limit)})
        )
        out: list[MediaItem] = []
        for item in (data or {}).get("results") or []:
            thumb = item.get("thumbnail") or item.get("url")
            if not thumb:
                continue
            out.append(MediaItem(
                scientific_name=sci,
                source="openverse",
                image_url=item.get("url") or thumb,
                thumb_url=thumb,
                source_page=item.get("foreign_landing_url"),
                attribution=f"{item.get('creator') or 'Openverse'} · Openverse",
            ))
        return out

    def resolve_gallery(
        self,
        scientific_name: str,
        common_name: str = "",
        kingdom_group: str = "",
        limit: int = 9,
        offline_only: bool = False,
        force_refresh: bool = False,
        priority: bool = True,
    ) -> dict[str, Any]:
        target_count = max(6, min(9, limit))
        sci_norm = scientific_name.strip().lower()
        if priority:
            self.set_priority_taxon(sci_norm)

        cache_key = f"gal|{sci_norm}|{target_count}"
        now = time.monotonic()

        if not force_refresh:
            with self._lock:
                cached_entry = self._cache.get(cache_key)
            if cached_entry and cached_entry[0] > now:
                copy_p = dict(cached_entry[1])
                copy_p["cached"] = True
                return copy_p

        buckets: dict[str, list[MediaItem]] = {"wikimedia": [], "gbif": [], "openverse": []}
        if not offline_only:
            is_active = (self._active_sci == sci_norm)
            timeout = 4.0 if is_active else 2.2
            futures = {
                self._pool.submit(self._wikimedia_gallery, scientific_name, 7): "wikimedia",
                self._pool.submit(self._gbif_gallery, scientific_name, 5): "gbif",
                self._pool.submit(self._openverse_gallery, scientific_name, 4): "openverse",
            }
            try:
                for fut in as_completed(futures, timeout=timeout):
                    src = futures[fut]
                    try:
                        buckets[src] = fut.result() or []
                    except Exception:
                        buckets[src] = []
            except Exception:
                pass

        items: list[MediaItem] = []
        seen_urls: set[str] = set()

        def add_items(rows: list[MediaItem]) -> None:
            for r in rows:
                if r.thumb_url not in seen_urls and len(items) < target_count:
                    seen_urls.add(r.thumb_url)
                    items.append(r)

        add_items(buckets["wikimedia"])
        add_items(buckets["gbif"])
        add_items(buckets["openverse"])

        fallback_url = "/data/silhouettes/default.svg"
        while len(items) < 6:
            items.append(MediaItem(
                scientific_name=scientific_name,
                source="silhouette",
                image_url=fallback_url,
                thumb_url=fallback_url,
                attribution="Local fallback silhouette",
                is_fallback_svg=True,
            ))

        payload = {
            "scientific_name": scientific_name,
            "google_images_url": self.google_images_url(scientific_name, common_name),
            "count": len(items),
            "cached": False,
            "items": [asdict(i) for i in items],
        }
        with self._lock:
            self._cache[cache_key] = (now + self.ttl_seconds, payload)
        self._save_disk_cache()
        return payload

    def resolve(
        self,
        scientific_name: str,
        kingdom_group: str = "",
        offline_only: bool = False,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        gal = self.resolve_gallery(
            scientific_name=scientific_name,
            kingdom_group=kingdom_group,
            limit=6,
            offline_only=offline_only,
            force_refresh=force_refresh,
            priority=True,
        )
        first = gal["items"][0]
        return {
            "scientific_name": scientific_name,
            "source": first["source"],
            "image_url": first["image_url"],
            "thumb_url": first["thumb_url"],
            "source_page": first["source_page"],
            "attribution": first["attribution"],
            "is_fallback_svg": first["is_fallback_svg"],
            "cached": gal["cached"],
        }
