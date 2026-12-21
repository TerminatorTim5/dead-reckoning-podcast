#!/usr/bin/env python3
"""Add a podcast episode to the Dead Reckoning RSS feed.

Usage:
  python3 add_episode.py EPISODE.mp3 "Title" "Description" [--pubdate "RFC 2822 date"]
                         [--slug custom-slug] [--dir /workspace/podcast/dead-reckoning]
                         [--episode-type full|bonus|trailer]

Copies the MP3 into <dir>/episodes/NNN-<slug>.mp3, inserts a new <item> at the top
of <dir>/feed.xml, and prints the files to commit and push. Existing items and
GUIDs are never changed.
"""
import argparse
import datetime as dt
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from email.utils import format_datetime
from pathlib import Path

BASE_URL = "https://terminatortim5.github.io/dead-reckoning-podcast/"
ITUNES = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ATOM = "http://www.w3.org/2005/Atom"
CONTENT = "http://purl.org/rss/1.0/modules/content/"
ET.register_namespace("itunes", ITUNES)
ET.register_namespace("atom", ATOM)
ET.register_namespace("content", CONTENT)


def serialize(rss: ET.Element) -> str:
    """Serialize and keep all three podcast namespaces declared on <rss>."""
    ET.indent(rss, space="  ")
    body = ET.tostring(rss, encoding="unicode")
    m = re.match(r"<rss([^>]*)>", body)
    attrs = m.group(1)
    for prefix, uri in (("itunes", ITUNES), ("atom", ATOM), ("content", CONTENT)):
        if f'xmlns:{prefix}=' not in attrs:
            attrs += f' xmlns:{prefix}="{uri}"'
    body = "<rss" + attrs + ">" + body[m.end():]
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body.rstrip() + "\n"


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "episode"


def probe_duration(path: Path) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True).stdout.strip()
        return float(out)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Could not read MP3 duration with ffprobe: {e}")


def fmt_duration(seconds: float) -> str:
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def next_number(episodes_dir: Path) -> int:
    nums = [int(m.group(1)) for p in episodes_dir.glob("*.mp3")
            if (m := re.match(r"(\d{3,})-", p.name))]
    return max(nums, default=0) + 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mp3")
    ap.add_argument("title")
    ap.add_argument("description")
    ap.add_argument("--pubdate", help="RFC 2822 pubDate (default: now, local time)")
    ap.add_argument("--slug")
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent))
    ap.add_argument("--episode-type", default="full", choices=["full", "bonus", "trailer"])
    ap.add_argument("--dry-run", action="store_true", help="Show what would change without writing")
    a = ap.parse_args()

    src = Path(a.mp3).expanduser().resolve()
    if not src.is_file():
        sys.exit(f"MP3 not found: {src}")
    root_dir = Path(a.dir).resolve()
    feed_path = root_dir / "feed.xml"
    episodes_dir = root_dir / "episodes"
    episodes_dir.mkdir(exist_ok=True)

    duration = probe_duration(src)
    size = src.stat().st_size
    num = next_number(episodes_dir)
    slug = slugify(a.slug or a.title)
    fname = f"{num:03d}-{slug}.mp3"
    dest = episodes_dir / fname
    guid = f"dead-reckoning-{num:03d}-{slug}"
    pub = a.pubdate or format_datetime(dt.datetime.now().astimezone())

    tree = ET.parse(feed_path)
    rss = tree.getroot()
    channel = rss.find("channel")
    if channel is None:
        sys.exit("feed.xml has no <channel>")
    existing = {g.text for g in channel.findall("item/guid")}
    if guid in existing:
        sys.exit(f"GUID already exists: {guid}")

    item = ET.Element("item")
    ET.SubElement(item, "title").text = a.title
    ET.SubElement(item, "description").text = a.description
    ET.SubElement(item, "enclosure", {
        "url": f"{BASE_URL}episodes/{fname}", "length": str(size), "type": "audio/mpeg"})
    g = ET.SubElement(item, "guid", {"isPermaLink": "false"})
    g.text = guid
    ET.SubElement(item, "pubDate").text = pub
    ET.SubElement(item, f"{{{ITUNES}}}duration").text = fmt_duration(duration)
    ET.SubElement(item, f"{{{ITUNES}}}episodeType").text = a.episode_type
    ET.SubElement(item, f"{{{ITUNES}}}explicit").text = "false"

    first_item = channel.find("item")
    if first_item is not None:
        channel.insert(list(channel).index(first_item), item)
    else:
        channel.append(item)
    lbd = channel.find("lastBuildDate")
    if lbd is None:
        lbd = ET.SubElement(channel, "lastBuildDate")
    lbd.text = format_datetime(dt.datetime.now().astimezone())

    xml = serialize(rss)

    if a.dry_run:
        print(xml)
        return
    shutil.copy2(src, dest)
    feed_path.write_text(xml, encoding="utf-8")
    ET.parse(feed_path)  # verify well-formed
    print(f"Added: {a.title}")
    print(f"  file:     episodes/{fname} ({size} bytes, {fmt_duration(duration)})")
    print(f"  guid:     {guid}")
    print(f"  url:      {BASE_URL}episodes/{fname}")
    print("Publish:")
    print(f"  cd {root_dir} && git add -A && git commit -m 'Add episode: {a.title}' && git push")


if __name__ == "__main__":
    main()
