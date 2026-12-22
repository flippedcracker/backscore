"""BackScore: browse a video library and stream only the audio."""

import asyncio
import json
import os
import re
import threading
import time
import hashlib
import logging
import xml.etree.ElementTree as ET
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from PIL import Image, ImageOps

from . import profiles
from .intros import IntroFinder
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

MEDIA_DIR = Path(os.environ.get("MEDIA_DIR", "/media")).resolve()
TV_DIR = Path(os.environ.get("TV_DIR", "/tv")).resolve()
TV_PREFIX = "@tv/"  # paths into the TV library start with this; movie paths have no prefix
APP_NAME = os.environ.get("APP_NAME", "BackScore")
BITRATE = os.environ.get("AUDIO_BITRATE", "192k")
VIDEO_EXTS = {
    ".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".ts", ".m2ts",
    ".webm", ".mpg", ".mpeg", ".flv", ".vob", ".ogm",
}
STATIC = Path(__file__).parent / "static"

@asynccontextmanager
async def lifespan(_app):
    startup()
    yield


app = FastAPI(title="BackScore", lifespan=lifespan)


def safe_path(rel_path: str) -> Path:
    """Resolve a library path ('Action/x.mkv' or '@tv/shows/...') and refuse anything outside it."""
    if rel_path.startswith(TV_PREFIX) or rel_path == TV_PREFIX.rstrip("/"):
        root, sub = TV_DIR, rel_path[len(TV_PREFIX):]
    else:
        root, sub = MEDIA_DIR, rel_path
    p = (root / sub.lstrip("/")).resolve()
    if p != root and root not in p.parents:
        raise HTTPException(400, "Path outside media library")
    if not p.exists():
        raise HTTPException(404, "Not found")
    return p


def rel(p: Path) -> str:
    if p == TV_DIR or TV_DIR in p.parents:
        return TV_PREFIX + p.relative_to(TV_DIR).as_posix()
    return p.relative_to(MEDIA_DIR).as_posix()


def is_video(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in VIDEO_EXTS


@app.get("/api/browse")
def browse(path: str = ""):
    d = safe_path(path)
    if not d.is_dir():
        raise HTTPException(400, "Not a folder")
    folders, files = [], []
    for entry in sorted(d.iterdir(), key=lambda e: e.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            folders.append({"name": entry.name, "path": rel(entry)})
        elif is_video(entry):
            files.append({"name": entry.name, "path": rel(entry)})
    return {"path": rel(d) if d != MEDIA_DIR else "", "folders": folders, "files": files}


EXTRA_DIRS = {
    "extras", "featurettes", "behind the scenes", "deleted scenes", "interviews",
    "scenes", "shorts", "trailers", "sample", "samples", "other",
}
EXTRA_SUFFIXES = ("-sample", ".sample", "-trailer", "-featurette", "-deleted", "-behindthescenes")
CACHE_DIR = Path(os.environ.get("CACHE_DIR", "/cache"))
RESCAN_HOURS = float(os.environ.get("LIBRARY_RESCAN_HOURS", "0") or 0)
INDEX_FILE = CACHE_DIR / "library.json"
IMAGE_CACHE = CACHE_DIR / "images"
# Widths of the resized copies the page asks for: grid poster, overlay poster, backdrop.
IMAGE_WIDTHS = {"s": 300, "m": 600, "l": 1280}

# The library index. Kept in memory, saved to INDEX_FILE, rebuilt only by a scan.
state = {"items": [], "shows": [], "scanned_at": 0.0, "scanning": False}
tv_episodes: dict = {}  # show path -> [episode dicts], in play order
episode_show: dict = {} # episode path -> show path
thumbs: dict = {}       # episode path -> thumbnail image Path
posters: dict = {}    # movie path -> poster image Path
backdrops: dict = {}  # movie path -> fanart/backdrop image Path
nfo_files: dict = {}  # movie path -> .nfo metadata file (Kodi/Radarr/Jellyfin style)
logos: dict = {}      # movie or show path -> clear logo (title art, usually a transparent PNG)
_scan_lock = threading.Lock()


IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def is_image(p: Path) -> bool:
    """True if the file really holds a JPEG, PNG, WebP or GIF. Libraries collect empty
    files, files full of zeros and text saved under image names; those are skipped
    so the next candidate (or no image) is used instead."""
    try:
        with open(p, "rb") as f:
            head = f.read(12)
    except OSError:
        return False
    return (head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n"
            or (head[:4] == b"RIFF" and head[8:12] == b"WEBP") or head[:4] == b"GIF8")


def real_images(folder: Path, names) -> dict:
    """lowercase filename -> filename, for the files in names that are real images."""
    return {n.lower(): n for n in names if n.lower().endswith(IMAGE_EXTS) and is_image(folder / n)}
GENERIC_POSTERS = ("poster", "folder", "cover", "movie", "default")
# Artwork that is not a poster: never picked by the "only image here" fallback.
NOT_POSTER = ("fanart", "backdrop", "background", "banner", "clearart", "clearlogo",
              "logo", "landscape", "thumb", "disc", "discart", "keyart-wide")


def find_poster(movie: Path, images: dict, movies_in_dir: int):
    """Find a movie's poster among the images in its folder.

    images maps lowercase filename -> real filename. Movie-specific names are
    tried first; folder-wide names only when the folder holds just this movie.
    """
    def pick(stem):
        for ext in IMAGE_EXTS:
            if (stem + ext).lower() in images:
                return movie.parent / images[(stem + ext).lower()]
        return None

    for stem in (f"{movie.stem}-poster", f"{movie.stem}.poster", movie.stem, f"{movie.stem}-cover"):
        if hit := pick(stem):
            return hit
    if movies_in_dir != 1:
        return None
    folder = movie.parent.name
    for stem in (*GENERIC_POSTERS, folder, f"{folder}-poster"):
        if hit := pick(stem):
            return hit
    named = sorted(n for n in images if "poster" in n or "cover" in n)
    if named:
        return movie.parent / images[named[0]]
    others = [n for n in images if not any(w in Path(n).stem for w in NOT_POSTER)]
    if len(others) == 1:
        return movie.parent / images[others[0]]
    return None


def find_backdrop(movie: Path, images: dict, movies_in_dir: int):
    stems = [f"{movie.stem}-fanart", f"{movie.stem}-backdrop", f"{movie.stem}-background"]
    if movies_in_dir == 1:
        stems += ["fanart", "backdrop", "background", "fanart1", "backdrop1"]
    for stem in stems:
        for ext in IMAGE_EXTS:
            if (stem + ext).lower() in images:
                return movie.parent / images[(stem + ext).lower()]
    return None


def find_logo(movie: Path, images: dict, movies_in_dir: int):
    stems = [f"{movie.stem}-clearlogo", f"{movie.stem}-logo"]
    if movies_in_dir == 1:
        stems += ["clearlogo", "logo"]
    return pick_image(movie.parent, images, stems)


def find_nfo(movie: Path, names: dict, movies_in_dir: int):
    for n in (f"{movie.stem}.nfo".lower(), *(("movie.nfo",) if movies_in_dir == 1 else ())):
        if n in names:
            return movie.parent / names[n]
    return None


def scan_library():
    """Every movie file at any depth. Category = the top-level folder it sits under."""
    items, found_posters, found_nfos, found_backdrops, found_logos = [], {}, {}, {}, {}
    for root, dirs, names in os.walk(MEDIA_DIR):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x.lower() not in EXTRA_DIRS]
        movies = [Path(root) / n for n in names
                  if Path(n).suffix.lower() in VIDEO_EXTS
                  and not Path(n).stem.lower().endswith(EXTRA_SUFFIXES)]
        images = real_images(Path(root), names)
        nfos = {n.lower(): n for n in names if n.lower().endswith(".nfo")}
        for p in movies:
            parts = p.relative_to(MEDIA_DIR).parts
            poster = find_poster(p, images, len(movies))
            if poster:
                found_posters[rel(p)] = poster
            backdrop = find_backdrop(p, images, len(movies))
            if backdrop:
                found_backdrops[rel(p)] = backdrop
            nfo = find_nfo(p, nfos, len(movies))
            if nfo:
                found_nfos[rel(p)] = nfo
            logo = find_logo(p, images, len(movies))
            if logo:
                found_logos[rel(p)] = logo
            items.append({
                "name": p.name,
                "title": p.stem,
                "path": rel(p),
                "category": parts[0] if len(parts) > 1 else "",
                "poster": bool(poster),
                # For the "movies without posters" check: what images are there.
                **({} if poster else {"images": sorted(images.values())[:6]}),
            })
    items.sort(key=lambda i: i["title"].lower())
    return items, found_posters, found_nfos, found_backdrops, found_logos


log = logging.getLogger("uvicorn.error")

# ---------------------------------------------------------------- TV shows
EP_RE = re.compile(r"[Ss](\d{1,3})[ ._-]?[Ee](\d{1,4})|\b(\d{1,2})x(\d{2,3})\b")
SEASON_DIR_RE = re.compile(r"^(?:season|series|staffel|saison|s)[ ._-]*(\d{1,3})\b", re.I)
JUNK_RE = re.compile(r"\[[^\]]*\]|\{[^}]*\}|\b(?:\d{3,4}p|web-?dl|webrip|bluray|bdrip|hdtv|x26[45]|h\.?26[45]|hevc|"
                     r"aac\d?(?:\.\d)?|ac3|eac3|ddp?\d?(?:\.\d)?|dts|10bit|proper|repack|remux|amzn|nf|dsnp|hulu)\b.*$", re.I)


def season_of_dir(name: str):
    if name.lower() in ("specials", "special", "extras season", "season 0"):
        return 0
    m = SEASON_DIR_RE.match(name)
    return int(m.group(1)) if m else None


def episode_title(stem: str, match) -> str:
    """'Show - S01E02 - The Title [WEBDL-1080p]' -> 'The Title'."""
    rest = stem[match.end():] if match else stem
    rest = re.sub(r"^[Ee]\d{1,4}", "", rest)  # double episodes: S01E01E02
    rest = JUNK_RE.sub("", rest).strip(" .-_")
    return re.sub(r"[._]+", " ", rest).strip() if rest else ""


def pick_image(folder: Path, images: dict, stems) -> Path | None:
    for stem in stems:
        for ext in IMAGE_EXTS:
            if (stem + ext).lower() in images:
                return folder / images[(stem + ext).lower()]
    return None


def nfo_title(path: Path, root_tag: str):
    meta = read_nfo(path, root_tag)
    return meta.get("title"), meta.get("year")


def scan_tv():
    """TV_DIR/<category>/<show>/... -> shows, their episodes, and their artwork."""
    shows, episodes, ep_show = [], {}, {}
    found_posters, found_backdrops, found_thumbs, found_logos = {}, {}, {}, {}
    if not TV_DIR.is_dir():
        return shows, episodes, ep_show, found_posters, found_backdrops, found_thumbs, found_logos
    for cat in sorted(TV_DIR.iterdir(), key=lambda p: p.name.lower()):
        if not cat.is_dir() or cat.name.startswith("."):
            continue
        for show in sorted(cat.iterdir(), key=lambda p: p.name.lower()):
            if not show.is_dir() or show.name.startswith("."):
                continue
            show_key = rel(show)
            eps = []
            for root, dirs, names in os.walk(show):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in EXTRA_DIRS]
                here = Path(root)
                images = real_images(Path(root), names)
                lower = {n.lower(): n for n in names}
                dir_season = season_of_dir(here.name) if here != show else None
                if dir_season is not None:  # poster inside the season folder
                    img = pick_image(here, images, ("poster", "folder", "cover", "season"))
                    if img:
                        found_posters.setdefault(f"{show_key}#s{dir_season}", img)
                for n in names:
                    p = here / n
                    if p.suffix.lower() not in VIDEO_EXTS or p.stem.lower().endswith(EXTRA_SUFFIXES):
                        continue
                    m = EP_RE.search(p.stem)
                    if m:
                        season = int(m.group(1) or m.group(3))
                        number = int(m.group(2) or m.group(4))
                    else:
                        season = dir_season if dir_season is not None else 1
                        lead = re.match(r"^\s*(?:e|ep|episode)?\s*(\d{1,3})\b", p.stem, re.I)
                        number = int(lead.group(1)) if lead else None
                    ep_key = rel(p)
                    thumb = pick_image(here, images, (f"{p.stem}-thumb", f"{p.stem}", f"{p.stem}-poster"))
                    if thumb:
                        found_thumbs[ep_key] = thumb
                    nfo = lower.get(f"{p.stem}.nfo".lower())
                    title = episode_title(p.stem, m) if m else episode_title(p.stem[lead.end():] if lead else p.stem, None)
                    eps.append({
                        "path": ep_key, "season": season, "episode": number,
                        "title": title, "nfo": str(here / nfo) if nfo else None,
                    })
                    ep_show[ep_key] = show_key
            if not eps:
                continue
            # Play order: seasons 1.., then specials; within a season by episode number, then name.
            eps.sort(key=lambda e: (e["season"] == 0, e["season"], e["episode"] is None, e["episode"] or 0, e["path"].lower()))
            episodes[show_key] = eps

            files = {n.lower(): n for n in os.listdir(show)}
            images = real_images(show, files.values())
            poster = pick_image(show, images, ("poster", "folder", "cover", "show", f"{show.name}"))
            if poster:
                found_posters[show_key] = poster
            backdrop = pick_image(show, images, ("fanart", "backdrop", "background", "landscape"))
            if backdrop:
                found_backdrops[show_key] = backdrop
            logo = pick_image(show, images, ("clearlogo", "logo"))
            if logo:
                found_logos[show_key] = logo
            for sn in {e["season"] for e in eps}:
                img = pick_image(show, images, (f"season{sn:02d}-poster", f"season{sn}-poster", f"season{sn:02d}",
                                                *(("season-specials-poster", "season00-poster") if sn == 0 else ())))
                if img:
                    found_posters[f"{show_key}#s{sn}"] = img

            title, year = (nfo_title(show / files["tvshow.nfo"], "tvshow") if "tvshow.nfo" in files else (None, None))
            folder_year = re.search(r"\((\d{4})\)\s*$", show.name)
            shows.append({
                "kind": "show",
                "path": show_key,
                "title": title or re.sub(r"\s*\(\d{4}\)\s*$", "", show.name),
                "year": year or (folder_year.group(1) if folder_year else None),
                "category": cat.name,
                "poster": art_version(poster) if poster else 0,
                "seasons": len({e["season"] for e in eps if e["season"] != 0}) or 1,
                "episodes": len(eps),
                "tvnfo": str(show / files["tvshow.nfo"]) if "tvshow.nfo" in files else None,
                # For the "shows without posters" check: what images are there.
                **({} if poster else {"images": sorted(images.values())[:6]}),
            })
    shows.sort(key=lambda x: re.sub(r"^(the|a|an)\s+", "", x["title"].lower()))
    return shows, episodes, ep_show, found_posters, found_backdrops, found_thumbs, found_logos



def art_version(p: Path) -> int:
    """Changes when the image file changes, so URLs can be cached forever."""
    try:
        return int(p.stat().st_mtime)
    except OSError:
        return 0


def save_index():
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = INDEX_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "scanned_at": state["scanned_at"],
            "items": state["items"],
            "shows": state["shows"],
            "tv_episodes": tv_episodes,
            "thumbs": {k: str(v) for k, v in thumbs.items()},
            "posters": {k: str(v) for k, v in posters.items()},
            "backdrops": {k: str(v) for k, v in backdrops.items()},
            "nfo_files": {k: str(v) for k, v in nfo_files.items()},
            "logos": {k: str(v) for k, v in logos.items()},
        }))
        tmp.replace(INDEX_FILE)
    except OSError as e:
        log.warning("Could not save library index to %s: %s", INDEX_FILE, e)


def load_index() -> bool:
    global posters, backdrops, nfo_files, tv_episodes, episode_show, thumbs, logos
    try:
        data = json.loads(INDEX_FILE.read_text())
    except (OSError, ValueError):
        return False
    state["items"], state["scanned_at"] = data["items"], data["scanned_at"]
    posters = {k: Path(v) for k, v in data.get("posters", {}).items()}
    backdrops = {k: Path(v) for k, v in data.get("backdrops", {}).items()}
    nfo_files = {k: Path(v) for k, v in data.get("nfo_files", {}).items()}
    state["shows"] = data.get("shows", [])
    tv_episodes = data.get("tv_episodes", {})
    episode_show = {e["path"]: sp for sp, eps in tv_episodes.items() for e in eps}
    thumbs = {k: Path(v) for k, v in data.get("thumbs", {}).items()}
    logos = {k: Path(v) for k, v in data.get("logos", {}).items()}
    return True


def run_scan():
    """Scan the library (one scan at a time), save the index, then pre-make small posters."""
    global posters, nfo_files, backdrops, tv_episodes, episode_show, thumbs, logos
    if not _scan_lock.acquire(blocking=False):
        return
    try:
        state["scanning"] = True
        started = time.time()
        items, found_posters, found_nfos, found_backdrops, found_logos = scan_library()
        for it in items:
            it["poster"] = art_version(found_posters[it["path"]]) if it["path"] in found_posters else 0
        shows, eps, ep_show, tv_posters, tv_backdrops, tv_thumbs, tv_logos = scan_tv()
        # Swap whole objects so requests during a rescan never see a half-built map.
        posters = {**found_posters, **tv_posters}
        backdrops = {**found_backdrops, **tv_backdrops}
        nfo_files, tv_episodes, episode_show, thumbs = found_nfos, eps, ep_show, tv_thumbs
        logos = {**found_logos, **tv_logos}
        state["items"], state["shows"], state["scanned_at"] = items, shows, time.time()
        save_index()
        log.info("Library scan: %d movies, %d shows, %d episodes in %.1fs",
                 len(items), len(shows), len(ep_show), time.time() - started)
    finally:
        state["scanning"] = False
        _scan_lock.release()
    for key, img in list(posters.items()):  # warm the grid-size cache in the background
        if "#s" in key:
            continue
        try:
            resized(img, "s")
        except Exception:
            pass


def start_scan():
    threading.Thread(target=run_scan, daemon=True, name="library-scan").start()


def _rescan_timer():
    while True:
        time.sleep(RESCAN_HOURS * 3600)
        run_scan()


intro_finder = None


def startup():
    global intro_finder
    profiles.init()
    intro_finder = IntroFinder(CACHE_DIR / "intros.json", safe_path)
    _load_colors()
    # Serve the saved index straight away; refresh it once in the background.
    load_index()
    start_scan()
    if RESCAN_HOURS > 0:
        threading.Thread(target=_rescan_timer, daemon=True, name="rescan-timer").start()


@app.get("/api/library")
def library():
    # Read poster versions now, not from the last scan, so a replaced poster
    # shows up in the grid as soon as the page reloads the library.
    def live_poster(entry):
        img = posters.get(entry["path"])
        return art_version(img) if img else 0
    items = [{**it, "poster": live_poster(it)} for it in state["items"]]
    shows = [{**{k: v for k, v in sh.items() if k != "tvnfo"}, "poster": live_poster(sh)}
             for sh in state["shows"]]
    return {"items": items, "shows": shows, "tv_enabled": TV_DIR.is_dir(),
            "scanned_at": state["scanned_at"], "scanning": state["scanning"]}


def _season_of(path: str):
    show_key = episode_show.get(path)
    if not show_key:
        return None
    eps = tv_episodes.get(show_key, [])
    e = next((x for x in eps if x["path"] == path), None)
    return [x["path"] for x in eps if e and x["season"] == e["season"]] or None


# "off": never fingerprint audio here; only use intro markers stored in the episode .nfo files.
INTRO_DETECTION = os.environ.get("INTRO_DETECTION", "on").strip().lower() != "off"
NFO_MARKERS_RE = re.compile(r"<curator>(.*?)</curator>", re.S)


def nfo_markers(path: str) -> dict:
    """The markers Curator stored in an episode's .nfo, e.g. {"intro": {...}, "credits": {...}}:
        <curator><intro start="0.0" end="31.3" source="detected"/>
                 <credits start="2712.1" end="2731.2" source="detected"/></curator>"""
    show_key = episode_show.get(path)
    e = next((x for x in tv_episodes.get(show_key, []) if x["path"] == path), None) if show_key else None
    if not e or not e.get("nfo"):
        return {}
    try:
        m = NFO_MARKERS_RE.search(Path(e["nfo"]).read_text(errors="replace"))
        block = ET.fromstring(f"<curator>{m.group(1)}</curator>") if m else None
    except (OSError, ET.ParseError):
        return {}
    out = {}
    for kind in ("intro", "credits"):
        el = block.find(kind) if block is not None else None
        try:
            start, end = float(el.get("start")), float(el.get("end"))
        except (AttributeError, TypeError, ValueError):
            continue
        if end > start:
            out[kind] = {"start": start, "end": end, "source": "nfo:" + (el.get("source") or "")}
    return out


def nfo_intro(path: str):
    return nfo_markers(path).get("intro")


@app.get("/api/intro")
def intro(path: str):
    """Where the intro of a TV episode is. 'pending' while its season is being analysed.
    A marker in the episode's .nfo (written by Curator) comes first; BackScore's own
    detection is the fallback. "credits" is the end-credits marker from the .nfo, or null
    (BackScore doesn't detect credits itself)."""
    marks = nfo_markers(path)
    credits = marks.get("credits")
    hit = marks.get("intro")
    if hit:
        return {"status": "ok", **hit, "credits": credits}
    if not INTRO_DETECTION:
        return {"status": "none", "credits": credits}
    season = _season_of(path)
    if not season or intro_finder is None:
        return {"status": "none", "credits": credits}
    hit = intro_finder.get(path, season)
    if hit is None:
        return {"status": "pending", "credits": credits}
    if hit.get("start") is None:
        return {"status": "none", "credits": credits}
    return {"status": "ok", "start": hit["start"], "end": hit["end"], "source": hit["source"], "credits": credits}


@app.post("/api/intro/prepare")
def intro_prepare(path: str):
    """Start analysing an episode's season ahead of time (when its show is opened)."""
    season = _season_of(path)
    if season and intro_finder is not None and INTRO_DETECTION:
        intro_finder.queue_season(season)
    return {"ok": True}


@app.get("/api/config")
def config():
    return {"name": APP_NAME}


@app.get("/api/show")
def show_details(path: str):
    sh = next((x for x in state["shows"] if x["path"] == path), None)
    if sh is None:
        raise HTTPException(404, "Unknown show")
    meta = read_nfo(Path(sh["tvnfo"]), "tvshow") if sh.get("tvnfo") else {}
    seasons = {}
    for e in tv_episodes.get(path, []):
        em = read_nfo(Path(e["nfo"]), "episodedetails") if e.get("nfo") else {}
        seasons.setdefault(e["season"], []).append({
            "path": e["path"], "season": e["season"], "episode": e["episode"],
            "title": em.get("title") or e["title"],
            "plot": em.get("plot"), "aired": em.get("aired"), "runtime": em.get("runtime"),
            "thumb": art_version(thumbs[e["path"]]) if e["path"] in thumbs else 0,
        })
    order = sorted(seasons, key=lambda n: (n == 0, n))
    return {
        **{k: v for k, v in sh.items() if k != "tvnfo"},
        "season_count": sh["seasons"],
        "colors": accent_of(posters.get(path)),
        "backdrop": art_version(backdrops[path]) if path in backdrops else 0,
        "logo": art_version(logos[path]) if path in logos else 0,
        "meta": meta,
        "seasons": [{
            "season": n, "name": "Specials" if n == 0 else f"Season {n}",
            "poster": art_version(posters[f"{path}#s{n}"]) if f"{path}#s{n}" in posters else 0,
            "episodes": seasons[n],
        } for n in order],
    }


@app.post("/api/rescan")
def rescan():
    start_scan()
    return {"scanning": True}


def resized(src: Path, size: str, fmt: str = "webp") -> Path:
    """A small WebP (or JPEG) copy of an image, made once and kept in IMAGE_CACHE."""
    width = IMAGE_WIDTHS[size]
    st = src.stat()
    key = hashlib.sha1(f"{src}|{st.st_mtime_ns}|{st.st_size}|{width}".encode()).hexdigest()
    ext = fmt if fmt in ("jpg", "png") else "webp"
    out = IMAGE_CACHE / key[:2] / f"{key}.{ext}"
    if out.exists():
        return out
    with Image.open(src) as im:
        im.draft("RGB", (width, width * 2))  # lets big JPEGs decode at reduced size: much faster
        im = ImageOps.exif_transpose(im).convert("RGBA" if fmt == "png" else "RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + f".{threading.get_ident()}.tmp")
        if fmt == "jpg":
            im.save(tmp, "JPEG", quality=85, optimize=False)
        elif fmt == "png":  # clear logos: keep the transparency
            im.save(tmp, "PNG", optimize=False)
        else:
            im.save(tmp, "WEBP", quality=80, method=4)
        tmp.replace(out)
    return out


COLORS_FILE = CACHE_DIR / "colors.json"
_colors: dict = {}  # "image path|mtime" -> accent color


def _load_colors():
    global _colors
    try:
        _colors = json.loads(COLORS_FILE.read_text())
    except (OSError, ValueError):
        _colors = {}


def accent_of(img: Path | None):
    """The poster's most characterful color, made bright enough for a dark page.

    Returns {"accent": "#rrggbb", "on": "#111" or "#fff"} (text color for buttons in that color), or None.
    """
    if img is None:
        return None
    try:
        key = f"{img}|{img.stat().st_mtime_ns}"
    except OSError:
        return None
    if key in _colors:
        return _colors[key]
    import colorsys
    try:
        with Image.open(img) as im:
            im.draft("RGB", (160, 240))
            px = list(im.convert("RGB").resize((48, 72)).getdata())
    except Exception:
        return None
    bins = {}
    for r, g, b in px:
        h, sat, val = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if sat < 0.25 or val < 0.2:
            continue  # greys, blacks and near-whites say little about the poster
        w = sat * val
        k = int(h * 24) % 24
        acc = bins.setdefault(k, [0.0, 0.0, 0.0, 0.0])
        acc[0] += r * w; acc[1] += g * w; acc[2] += b * w; acc[3] += w
    if not bins:
        result = None
    else:
        r, g, b, w = max(bins.values(), key=lambda a: a[3])
        h, sat, val = colorsys.rgb_to_hsv(r / w / 255, g / w / 255, b / w / 255)
        # Keep the hue, but make it vivid and light enough to read on near-black.
        sat = min(max(sat, 0.45), 0.85)
        val = max(val, 0.85)
        rr, gg, bb = (round(c * 255) for c in colorsys.hsv_to_rgb(h, sat, val))
        lum = 0.2126 * rr + 0.7152 * gg + 0.0722 * bb
        result = {"accent": f"#{rr:02x}{gg:02x}{bb:02x}", "on": "#16181c" if lum > 140 else "#ffffff"}
    _colors[key] = result
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = COLORS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_colors))
        tmp.replace(COLORS_FILE)
    except OSError:
        pass
    return result


def _image(table: dict, path: str, size: str, versioned: bool, fmt: str = "webp"):
    img = table.get(path)
    if img is None or not img.is_file():
        raise HTTPException(404, "No image")
    if size in IMAGE_WIDTHS:
        try:
            img = resized(img, size, fmt)
        except Exception as e:  # unreadable image or cache not writable: send the original
            log.warning("Could not resize %s: %s", img, e)
    cache = "public, max-age=31536000, immutable" if versioned else "public, max-age=86400"
    return FileResponse(img, headers={"Cache-Control": cache})


@app.get("/api/poster")
def poster(path: str, size: str = "", v: str = "", fmt: str = "webp"):
    return _image(posters, path, size, bool(v), fmt)


@app.get("/api/thumb")
def thumb(path: str, size: str = "", v: str = ""):
    return _image(thumbs, path, size, bool(v))


@app.get("/api/logo")
def logo(path: str, size: str = "", v: str = ""):
    return _image(logos, path, size, bool(v), "png")


@app.get("/api/backdrop")
def backdrop(path: str, size: str = "", v: str = ""):
    return _image(backdrops, path, size, bool(v))


def read_nfo(path: Path, root_tag: str = "movie") -> dict:
    """Pull the useful fields out of a Kodi-style .nfo (movie, tvshow or episodedetails)."""
    import xml.etree.ElementTree as ET
    try:
        text = path.read_text(errors="ignore")
        end = text.find(f"</{root_tag}>")
        if end == -1:
            return {}
        start = text.find(f"<{root_tag}")
        xml = re.sub(r"&(?!#?\w+;)", "&amp;", text[start:end + len(f"</{root_tag}>")])  # stray '&'
        root = ET.fromstring(xml)
    except (OSError, ET.ParseError, ValueError):
        return {}

    def one(tag):
        v = root.findtext(tag)
        return v.strip() if v and v.strip() else None

    rating = one("rating") or root.findtext(".//ratings/rating/value")
    return {k: v for k, v in {
        "title": one("title"),
        "year": one("year") or (one("premiered") or "")[:4] or None,
        "plot": one("plot") or one("outline"),
        "tagline": one("tagline"),
        "mpaa": one("mpaa"),
        "rating": round(float(rating), 1) if rating and rating.replace(".", "", 1).isdigit() else None,
        "genres": [g.text.strip() for g in root.findall("genre") if g.text and g.text.strip()],
        "directors": [d.text.strip() for d in root.findall("director") if d.text and d.text.strip()],
        "cast": [a.findtext("name").strip() for a in root.findall("actor") if a.findtext("name")][:8],
        "studio": one("studio"),
        "aired": one("aired"),
        "runtime": int(one("runtime")) if (one("runtime") or "").isdigit() else None,
    }.items() if v}


@app.get("/api/info")
async def info(path: str):
    f = safe_path(path)
    if not is_video(f):
        raise HTTPException(400, "Not a video file")
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", "-show_chapters", "-select_streams", "a", str(f),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise HTTPException(500, f"ffprobe failed: {err.decode(errors='ignore')[:300]}")
    data = json.loads(out or b"{}")
    tracks = []
    for i, s in enumerate(data.get("streams", [])):
        tags = s.get("tags", {})
        tracks.append({
            "index": i,
            "codec": s.get("codec_name"),
            "channels": s.get("channels"),
            "language": tags.get("language"),
            "title": tags.get("title"),
            "default": bool(s.get("disposition", {}).get("default")),
        })
    duration = float(data.get("format", {}).get("duration") or 0)
    chapters = [{
        "start": round(float(c.get("start_time", 0)), 2),
        "end": round(float(c.get("end_time", 0)), 2),
        "title": (c.get("tags") or {}).get("title") or f"Chapter {i + 1}",
    } for i, c in enumerate(data.get("chapters", []))]
    if len(chapters) < 2:
        chapters = []
    key = rel(f)
    show_key = episode_show.get(key)
    if show_key:  # a TV episode: artwork comes from its show
        eps = tv_episodes.get(show_key, [])
        idx = next((i for i, e in enumerate(eps) if e["path"] == key), None)
        e = eps[idx] if idx is not None else {}
        sh = next((x for x in state["shows"] if x["path"] == show_key), {})
        meta = read_nfo(Path(e["nfo"]), "episodedetails") if e.get("nfo") else {}
        return {
            "name": f.name, "path": key, "duration": duration, "tracks": tracks,
            "art_path": show_key,
            "poster": art_version(posters[show_key]) if show_key in posters else 0,
            "backdrop": art_version(backdrops[show_key]) if show_key in backdrops else 0,
            "logo": art_version(logos[show_key]) if show_key in logos else 0,
            "meta": {**meta, "title": meta.get("title") or e.get("title")},
            "show": {"path": show_key, "title": sh.get("title")},
            "season": e.get("season"), "episode": e.get("episode"),
            "next": eps[idx + 1]["path"] if idx is not None and idx + 1 < len(eps) else None,
            "prev": eps[idx - 1]["path"] if idx else None,
            "colors": accent_of(posters.get(show_key)),
            "chapters": chapters,
        }
    nfo = nfo_files.get(key)
    return {
        "name": f.name, "path": key, "duration": duration, "tracks": tracks, "art_path": key,
        "poster": art_version(posters[key]) if key in posters else 0,
        "backdrop": art_version(backdrops[key]) if key in backdrops else 0, "meta": read_nfo(nfo) if nfo else {},
        "logo": art_version(logos[key]) if key in logos else 0,
        "colors": accent_of(posters.get(key)), "chapters": chapters,
    }


def bitrate_bps(value: str) -> int:
    v = value.strip().lower()
    return int(float(v[:-1]) * 1000) if v.endswith("k") else int(v)


BYTES_PER_SEC = bitrate_bps(BITRATE) // 8
_durations: dict = {}  # path -> (mtime, seconds)


async def duration_of(f: Path) -> float:
    mtime = f.stat().st_mtime
    hit = _durations.get(f)
    if hit and hit[0] == mtime:
        return hit[1]
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", str(f),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await proc.communicate()
    try:
        d = float(out.strip())
    except ValueError:
        raise HTTPException(500, "Could not read the movie's length")
    _durations[f] = (mtime, d)
    return d


@app.get("/api/stream")
async def stream(request: Request, path: str, track: int = 0):
    """Audio as a constant-bitrate MP3 'file' that supports HTTP Range requests.

    Nothing is stored: the file's size is worked out from the movie's length,
    and a request for bytes N.. starts ffmpeg at N / bytes-per-second. That lets
    browsers seek natively and reconnect after a pause or a dropped connection
    (and lets iPhones play it at all), instead of failing mid-film.
    """
    f = safe_path(path)
    if not is_video(f):
        raise HTTPException(400, "Not a video file")
    total = int(await duration_of(f) * BYTES_PER_SEC)

    start, end, status = 0, total - 1, 200
    rng = request.headers.get("range", "")
    if rng.startswith("bytes="):
        first, _, last = rng[6:].split(",")[0].strip().partition("-")
        try:
            if first:
                start = int(first)
                end = min(int(last), total - 1) if last else total - 1
            elif last:  # suffix range: the final N bytes
                start = max(total - int(last), 0)
        except ValueError:
            raise HTTPException(416, "Bad range")
        if start >= total or start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
        status = 206
    length = end - start + 1

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-ss", f"{start / BYTES_PER_SEC:.3f}", "-i", str(f),
        "-map", f"0:a:{max(track, 0)}", "-vn", "-sn", "-dn",
        "-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", BITRATE,
        # No headers, so every byte offset lands in plain MP3 frames.
        "-id3v2_version", "0", "-write_xing", "0",
        "-f", "mp3", "pipe:1",
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )

    async def body():
        remaining = length
        try:
            while remaining > 0:
                chunk = await proc.stdout.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
            # The encoder can end a little short of the computed size: pad with
            # zero bytes (MP3 decoders skip them) so Content-Length stays true.
            while remaining > 0:
                n = min(64 * 1024, remaining)
                remaining -= n
                yield bytes(n)
        finally:
            # Done, or the client went away (seek, track change, closed tab): stop ffmpeg.
            if proc.returncode is None:
                proc.kill()
            await proc.wait()

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Cache-Control": "no-store",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{total}"
    return StreamingResponse(body(), status_code=status, media_type="audio/mpeg", headers=headers)


@app.get("/")
def index():
    # no-cache: the page is tiny, and installed copies should pick up updates straight away
    import html
    page = (STATIC / "index.html").read_text().replace("BackScore", html.escape(APP_NAME))
    return Response(page, media_type="text/html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
def manifest():
    """Lets phones install the app to the home screen, under APP_NAME."""
    return JSONResponse({
        "name": APP_NAME,
        "short_name": APP_NAME if len(APP_NAME) <= 14 else APP_NAME.split()[0],
        "description": "Listen to your movies and TV shows.",
        "id": "/",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#14161a",
        "theme_color": "#14161a",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/static/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    # Served from the root so it can control the whole app.
    return FileResponse(STATIC / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


app.include_router(profiles.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
