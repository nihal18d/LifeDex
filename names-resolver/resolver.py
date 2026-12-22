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
CACHE_FILE = ROOT / "data" / "names_cache.json"
USER_AGENT = "LifeDex/0.3 (offline-first encyclopedia; local dev)"
DEFAULT_PINNED_LANGUAGES = ("en", "hi", "te", "es", "ja", "ar", "fr", "de")


@dataclass
class NameEntry:
    lang: str
    name: str
    source: str


class NamesResolver:
    def __init__(
        self,
        pinned_languages: tuple[str, ...] = DEFAULT_PINNED_LANGUAGES,
        ttl_seconds: int = 86400 * 7,
        timeout_sec: float = 5.0,
    ) -> None:
        self.pinned_languages = tuple(dict.fromkeys(lang.lower() for lang in pinned_languages))
        self.ttl_seconds = ttl_seconds
        self.timeout_sec = timeout_sec
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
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
                    self._cache[k] = (time.monotonic() + (exp - now), payload)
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

    def set_pinned_languages(self, languages: list[str]) -> list[str]:
        with self._lock:
            self.pinned_languages = tuple(
                dict.fromkeys(lang.strip().lower() for lang in languages if lang.strip())
            )
            return list(self.pinned_languages)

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

    def cache_stats(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            active = sum(1 for exp, _ in self._cache.values() if exp > now)
            pinned = list(self.pinned_languages)
        return {"entries": active, "pinned_languages": pinned, "max_ttl_seconds": self.ttl_seconds}

    def _http_get_json(self, url: str) -> dict[str, Any] | None:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
            return None

    def resolve(
        self,
        scientific_name: str,
        fallback_en: str,
        languages: list[str] | None = None,
        offline_only: bool = False,
        force_refresh: bool = False,
        include_all: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            pinned = list(self.pinned_languages)
        target_pinned = (
            list(dict.fromkeys(lang.strip().lower() for lang in languages if lang.strip()))
            if languages
            else pinned
        )
        key = scientific_name.strip().lower()
        now = time.monotonic()

        with self._lock:
            cached_entry = self._cache.get(key)
        cached_payload = cached_entry[1] if (cached_entry and cached_entry[0] > now and not force_refresh) else None

        names_map: dict[str, NameEntry] = {
            "en": NameEntry(lang="en", name=fallback_en, source="local"),
        }
        wikidata_id = cached_payload.get("wikidata_id") if cached_payload else None

        if cached_payload and isinstance(cached_payload.get("names"), dict):
            for lang, entry in cached_payload["names"].items():
                names_map[lang] = NameEntry(
                    lang=lang,
                    name=entry.get("name", fallback_en),
                    source=entry.get("source", "local"),
                )

        if not offline_only and cached_payload is None:
            search_url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode({
                "action": "wbsearchentities",
                "search": scientific_name,
                "language": "en",
                "format": "json",
                "limit": "1",
            })
            search_data = self._http_get_json(search_url)
            hits = (search_data or {}).get("search") or []
            if hits:
                entity_id = hits[0].get("id")
                if entity_id:
                    wikidata_id = entity_id
                    entity_url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode({
                        "action": "wbgetentities",
                        "ids": entity_id,
                        "props": "labels",
                        "format": "json",
                    })
                    entity_data = self._http_get_json(entity_url)
                    labels = (
                        ((entity_data or {}).get("entities") or {})
                        .get(entity_id, {})
                        .get("labels")
                        or {}
                    )
                    for lang, info in labels.items():
                        val = info.get("value")
                        if val:
                            names_map[lang.lower()] = NameEntry(lang=lang.lower(), name=val, source="wikidata")

            payload = {
                "scientific_name": scientific_name,
                "wikidata_id": wikidata_id,
                "names": {k: asdict(v) for k, v in names_map.items()},
            }
            with self._lock:
                self._cache[key] = (now + self.ttl_seconds, payload)
            self._save_disk_cache()
            cached_payload = payload

        all_names = (cached_payload or {}).get("names") or {"en": asdict(names_map["en"])}
        pinned_set = set(target_pinned)

        rows: list[dict[str, Any]] = []
        for lang in target_pinned:
            entry = all_names.get(lang)
            rows.append({
                "lang": lang,
                "name": entry["name"] if entry else "Unrecorded",
                "source": entry["source"] if entry else "none",
                "pinned": True,
            })

        if include_all:
            for lang in sorted(all_names.keys()):
                if lang in pinned_set:
                    continue
                entry = all_names[lang]
                rows.append({
                    "lang": lang,
                    "name": entry["name"],
                    "source": entry["source"],
                    "pinned": False,
                })

        return {
            "scientific_name": scientific_name,
            "wikidata_id": wikidata_id,
            "cached": cached_payload is not None and not force_refresh,
            "total_languages": len(all_names),
            "pinned_languages": target_pinned,
            "names": rows,
        }
