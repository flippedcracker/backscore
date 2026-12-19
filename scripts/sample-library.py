"""Make a small fake movie and TV library for local testing.

    python scripts/sample-library.py .dev

Creates <dir>/media (movies in category folders) and <dir>/tv (shows with
seasons), each with posters. The videos are short test patterns with a tone,
all hard links to one clip, so the whole thing takes a few MB.
"""
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MOVIES = {
    "movies": ["Harbor Lights (1998)", "The Long Field (2004)", "Paper Moons (2011)", "Northbound (2016)",
               "Quiet Engines (2020)", "A Year of Rain (1987)"],
    "movies-kids": ["The Brave Little Kettle (2001)", "Robots on Holiday (2014)"],
    "movies-horror": ["The Cellar Door (1979)"],
}
SHOWS = {
    "shows": {"Night Shift Diner": 2, "Backroads": 1},
    "shows-kids": {"Puzzle Pals": 2},
}
EPISODES_PER_SEASON = 4
CLIP_SECONDS = 180
COLORS = ["#3b6ea5", "#a5453b", "#3ba56b", "#8a3ba5", "#a5893b", "#3b9aa5", "#a53b7d", "#5a5a5a"]


def poster(path: Path, title: str, i: int):
    img = Image.new("RGB", (400, 600), COLORS[i % len(COLORS)])
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    words, lines, line = title.split(), [], ""
    for w in words:
        if len(line + " " + w) > 16:
            lines.append(line); line = w
        else:
            line = (line + " " + w).strip()
    lines.append(line)
    d.multiline_text((30, 380), "\n".join(lines), fill="white", font=font, spacing=8)
    img.save(path, quality=85)


def main(out: Path):
    media, tv = out / "media", out / "tv"
    if media.exists() or tv.exists():
        print(f"{out} already has a library; delete it to regenerate.")
        return
    out.mkdir(parents=True, exist_ok=True)
    clip = out / "clip.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=10:duration={CLIP_SECONDS}",
                    "-f", "lavfi", "-i", f"sine=frequency=330:duration={CLIP_SECONDS}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(clip)], check=True)
    i = 0
    for cat, titles in MOVIES.items():
        for t in titles:
            d = media / cat / t
            d.mkdir(parents=True)
            os.link(clip, d / f"{t}.mkv")
            poster(d / "poster.jpg", t, i); i += 1
    for cat, shows in SHOWS.items():
        for name, seasons in shows.items():
            show = tv / cat / name
            for s in range(1, seasons + 1):
                sd = show / f"Season {s:02d}"
                sd.mkdir(parents=True)
                for e in range(1, EPISODES_PER_SEASON + 1):
                    os.link(clip, sd / f"{name} - S{s:02d}E{e:02d} - Episode {e}.mkv")
            poster(show / "poster.jpg", name, i); i += 1
    print(f"Sample library in {out}: {sum(map(len, MOVIES.values()))} movies, "
          f"{sum(len(s) for s in SHOWS.values())} shows.")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else ".dev"))
