# Dead Reckoning — podcast RSS feed

Automated podcast RSS feed for **Dead Reckoning**, Tim Smith's research briefings.

- Site: https://terminatortim5.github.io/dead-reckoning-podcast/
- RSS feed: https://terminatortim5.github.io/dead-reckoning-podcast/feed.xml
- Cover art: `cover.jpg` (1500×1500 RGB JPEG)
- Episodes: `episodes/*.mp3`

## Adding an episode

```bash
python3 add_episode.py path/to/episode.mp3 "Episode title" "Episode description"
git add -A && git commit -m "Add episode" && git push
```

The script copies the MP3 into `episodes/`, adds a new `<item>` at the top of `feed.xml` with the exact byte length and duration, and updates `lastBuildDate`. GitHub Pages redeploys automatically; Spotify and Apple Podcasts pick up the new episode on their next feed refresh.

Served with GitHub Pages from the `main` branch, root folder.
