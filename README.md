# AniScrape

A Python CLI project for searching anime across multiple sources with explicit source selection.
`hianime` is prioritized by default when searching across all sources.
Default HiAnime mirror order starts with `hianime.sx`.

## Project Structure

```text
AniScrape/
├── pyproject.toml
├── README.md
└── src/
    └── aniscrape/
        ├── __init__.py
        └── __main__.py
```

## Requirements

- Python 3.10+
- mpv (for streaming)
- ffmpeg (for muxing subtitles in downloads)
- yt-dlp (for downloading)

## Quick Start

1. Search:

```bash
aniscrape search "Your Lie in April"
```

2. Download from a watch URL:

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31"
```

3. Stream with mpv:

```bash
aniscrape S "https://hianime.sx/watch/your-lie-in-april-31" -e 1
```

4. Search + stream in one command:

```bash
aniscrape s -s "The Silver Guardian" -N 1 -e 1 -q 720p
```

This runs a title search, picks result #1 directly, resolves episode 1, and streams at requested quality (or prompts if unavailable).

## Search + Stream/Download Combination

You can skip manual URL copy-paste by combining search with `d/D` and `s/S`.

- `-s`, `-S`, `--search`: search query input
- `-n`, `-N`, `--nth`: choose n-th search result (`-n` alone defaults to first result)
- `-a`: sort search results alphabetically before choosing
- `-l`, `--limit`: set search result count (default `6`)

Examples:

```bash
aniscrape d -s "The Silver Guardian" -n -e 1
aniscrape D -s "The Silver Guardian" -N 2 -e 3 --dub
aniscrape s -s "The Silver Guardian" -N 1 -e 1 -q 720p --max 10%
aniscrape S -s "The Silver Guardian" -n -e 1 --nosub
```

Subcommand aliases:
- `d` and `D` = `download`
- `s` and `S` = `stream`

## Source Selection

List available sources:

```bash
aniscrape search "naruto" --list-sources
```

Search only HiAnime:

```bash
aniscrape search "bleach" --source hianime
```

Search multiple selected sources:

```bash
aniscrape search "attack on titan" --source hianime,animepahe
```

Search all sources with HiAnime first (default behavior):

```bash
aniscrape search "vinland saga" --source all
```

## Downloading

After search, copy the watch URL and run:

```bash
aniscrape download "https://hianime.sx/watch/your-lie-in-april-31"
```

During download:
- press `q` to stop immediately
- press `x` to stop and remove partial fragment files (`.part`, `.ytdl`, `.tmp`)

You can pass either:
- series watch URL (`.../watch/<title>-<id>`) and it auto-picks episode 1
- episode URL (`.../watch/<title>-<id>?ep=<episode_id>`) for a specific episode

Default behavior (no quality flag) uses best quality:

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31"
```

Show quality list and choose manually:

```bash
aniscrape D "https://hianime.sx/watch/your-lie-in-april-31" -q
```

Request a target quality (falls back to prompt if not found):

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31" -q 720
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31" -q 1080p
```

Dry run (resolve stream only):

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31?ep=926" --simulate
```

English subtitle tracks are included by default in the output video file (muxed with metadata).
Disable subtitle download:

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31?ep=926" --nosub
```

Download video and subtitles separately with optional subfolders:

```bash
aniscrape d "https://9anime.org.lv/anime/can-a-boy-girl-friendship-survive/" -e 1 --splitsubs
aniscrape d "https://9anime.org.lv/anime/can-a-boy-girl-friendship-survive/" -e 1 --splitsubs subs
aniscrape d "https://9anime.org.lv/anime/can-a-boy-girl-friendship-survive/" -e 1 --splitsubs "episodes|subs"
```

Behavior:
- `--splitsubs` keeps video and subtitle files separate in the current folder.
- `--splitsubs subs` puts subtitle files in `./subs`.
- `--splitsubs "episodes|subs"` puts video files in `./episodes` and subtitle files in `./subs`.

Download only subtitle files (`.vtt`) and skip video:

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31?ep=926" --subonly
```

Download a specific episode number:

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31" -e 5
```

Download latest available episode (empty `-e`):

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31" -e
```

Download multiple episodes with a range:

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31" -r 1-12
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31" -r 13-latest
```

Download dub for a specific episode (fails if dub is unavailable):

```bash
aniscrape d "https://hianime.sx/watch/your-lie-in-april-31" -e 5 --dub
```

## Streaming (mpv)

Stream with English subtitles loaded automatically:

```bash
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" -e 5
```

If `-e/--episode` is omitted for a series URL, AniScrape shows available episodes and prompts you to choose. Use empty `-e` to pick latest.

Stream quality behavior matches download:
- no `-q`: best quality
- `-q`: show quality list and prompt
- `-q 720` / `-q 1080p`: try direct match, prompt if unavailable

```bash
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" -e 5 -q
aniscrape S "https://hianime.sx/watch/your-lie-in-april-31" -e 5 -q 720
```

`stream` accepts URL and flags in mixed order:

```bash
aniscrape S --dub -e 5 "https://hianime.sx/watch/your-lie-in-april-31" --nosub
```

Stream dub (fails if unavailable):

```bash
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" -e 5 --dub
```

Disable subtitles while streaming:

```bash
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" -e 5 --nosub
```

Control stream cache limit:

```bash
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" --max 120
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" --max 8%
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" --max 8p
aniscrape s "https://hianime.sx/watch/your-lie-in-april-31" --max indef
```

Default cache cap is `min(8%, 150s)`.

## Next Episode

Resolve the next episode release estimate from a HiAnime watch page:

```bash
aniscrape next "https://hianime.sx/watch/jack-of-all-trades-party-of-none-20333"
```

Example output:

```text
Estimated the next episode will come at 3/11/2026, 8:30:00 PM  (UTC+5:30)
```

Use search syntax and pick a result directly:

```bash
aniscrape n -s "Jack-of-All-Trades, Party of None" -n
```

If HiAnime does not expose a next-episode schedule counter for that title, AniScrape prints:

```text
Next episode release counter is unavailable.
```

## Anikage

Direct Anikage watch URLs are supported for download and stream.
Use `--host` when you want to force a specific server such as `kami`.

```bash
aniscrape d "https://anikage.cc/anime/watch/153554?ep=1&type=sub" --host kami
aniscrape s "https://anikage.cc/anime/watch/153554?ep=1&type=sub" --host pahe
```
