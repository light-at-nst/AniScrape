from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from aniscrape.sites.anikage import is_anikage_url, resolve_anikage_media
from aniscrape.sites.hianime import is_hianime_url, resolve_hianime_media
from aniscrape.sites.nineanime import is_9anime_url, resolve_9anime_media
from aniscrape.core.downloader import (
    ResolvedMedia,
    download_subtitle_files,
)


def _build_http_header_fields(headers: dict[str, str]) -> str:
    # mpv expects a comma-separated header list. Header values that themselves
    # contain commas, such as Accept-Language, get split into invalid headers.
    allowed_keys = ("User-Agent", "Referer", "Origin")
    safe_pairs = []
    for key in allowed_keys:
        value = headers.get(key)
        if value:
            safe_pairs.append(f"{key}: {value}")
    return ",".join(safe_pairs)


def _select_quality_format(
    ytdlp_bin: str,
    stream_url: str,
    extra_headers: dict[str, str],
    quality: str | None,
    verbose: bool,
) -> str:
    def _normalize_format_choice(format_id: str, listing_line: str) -> str:
        if "video only" in listing_line.lower():
            return f"{format_id}+bestaudio/best"
        return format_id

    if quality is None:
        if verbose:
            print("[verbose] No quality flag provided; defaulting to best quality.")
        return "bestvideo+bestaudio/best"

    list_cmd = [ytdlp_bin, "-F"]
    for key, value in extra_headers.items():
        list_cmd.extend(["--add-headers", f"{key}:{value}"])
    list_cmd.append(stream_url)
    completed = subprocess.run(list_cmd, check=False, text=True, capture_output=True)
    if completed.returncode != 0:
        raise RuntimeError("Failed to list available stream qualities.")

    format_listing = completed.stdout.strip()
    if not format_listing and verbose:
        print("No format list output received from yt-dlp.")

    if quality != "__prompt__":
        match = re.search(r"(\d{3,4})", quality)
        if match:
            wanted = match.group(1)
            candidates: list[str] = []
            for line in format_listing.splitlines():
                stripped = line.strip()
                if not stripped or stripped.lower().startswith("id "):
                    continue
                parts = stripped.split()
                if not parts:
                    continue
                format_id = parts[0]
                if re.search(rf"(^|[^0-9]){wanted}p([^0-9]|$)", line) or re.search(
                    rf"x{wanted}([^0-9]|$)", line
                ):
                    candidates.append(_normalize_format_choice(format_id, line))
            if candidates:
                if verbose:
                    print(f"[verbose] Matched requested quality {wanted}p to format {candidates[0]}.")
                return candidates[0]
            print(f"Requested quality {wanted}p not found. Choose from available formats.")

    if format_listing:
        print(format_listing)
    else:
        print("No format list output received from yt-dlp.")

    if not sys.stdin.isatty():
        raise RuntimeError("Interactive quality selection requires a TTY.")

    try:
        selected = input("Select format code from the list above: ").strip()
    except EOFError as exc:
        raise RuntimeError("No interactive input available for quality selection.") from exc
    if not selected:
        raise RuntimeError("No format selected.")
    return selected


def _resolve_stream_url_for_format(
    ytdlp_bin: str,
    stream_url: str,
    extra_headers: dict[str, str],
    format_selector: str,
) -> list[str]:
    cmd = [ytdlp_bin, "-f", format_selector, "-g"]
    for key, value in extra_headers.items():
        cmd.extend(["--add-headers", f"{key}:{value}"])
    cmd.append(stream_url)
    completed = subprocess.run(cmd, check=False, text=True, capture_output=True)
    if completed.returncode != 0:
        raise RuntimeError("Failed to resolve stream URL for selected quality.")

    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError("No stream URL returned for selected quality.")
    return lines


def _estimate_duration_seconds(
    ytdlp_bin: str,
    stream_url: str,
    extra_headers: dict[str, str],
    verbose: bool,
) -> float | None:
    cmd = [ytdlp_bin, "--skip-download", "--print", "%(duration)s"]
    for key, value in extra_headers.items():
        cmd.extend(["--add-headers", f"{key}:{value}"])
    cmd.append(stream_url)
    completed = subprocess.run(cmd, check=False, text=True, capture_output=True)
    if completed.returncode != 0:
        if verbose:
            print("[verbose] Duration probe failed; using fallback cache rule.")
        return None
    output = completed.stdout.strip()
    try:
        value = float(output)
        return value if value > 0 else None
    except ValueError:
        return None


def _resolve_cache_seconds(
    max_cache: str | None,
    duration_seconds: float | None,
) -> float | None:
    if max_cache is None:
        if duration_seconds is None:
            return 150.0
        return min(duration_seconds * 0.08, 150.0)

    normalized = max_cache.strip().lower()
    if normalized == "indef":
        return None

    match_percent = re.fullmatch(r"(\d+)(%|p)", normalized)
    if match_percent:
        if duration_seconds is None:
            raise RuntimeError("Cannot use percentage cache limit without stream duration info.")
        pct = int(match_percent.group(1))
        return max(0.0, duration_seconds * (pct / 100.0))

    match_seconds = re.fullmatch(r"(\d+)(s)?", normalized)
    if match_seconds:
        return float(int(match_seconds.group(1)))

    raise RuntimeError("Invalid --max value. Use `<seconds>`, `<seconds>s`, `<percent>%`, or `indef`.")


def _select_direct_quality_url(
    quality_urls: dict[str, str],
    quality: str | None,
    verbose: bool,
) -> str:
    available = sorted(quality_urls, key=lambda item: int(item))
    if not available:
        raise RuntimeError("No direct quality URLs are available.")

    if quality is None:
        return quality_urls[available[-1]]

    if quality == "__prompt__":
        print("Available qualities:", ", ".join(f"{item}p" for item in available))
        if not sys.stdin.isatty():
            raise RuntimeError("Interactive quality selection requires a TTY.")
        try:
            selected = input("Choose quality: ").strip().lower().removesuffix("p")
        except EOFError as exc:
            raise RuntimeError("No interactive input available for quality selection.") from exc
        if selected not in quality_urls:
            raise RuntimeError(f"Quality '{selected}' is unavailable. Available: {', '.join(available)}.")
        return quality_urls[selected]

    match = re.search(r"(\d{3,4})", quality)
    if match and match.group(1) in quality_urls:
        if verbose:
            print(f"[verbose] Using direct {match.group(1)}p URL.")
        return quality_urls[match.group(1)]

    return quality_urls[available[-1]]


def stream_with_mpv(
    url: str,
    dub: bool = False,
    episode_number: str | None = None,
    host: str | None = None,
    with_subtitles: bool = True,
    quality: str | None = None,
    max_cache: str | None = None,
    verbose: bool = False,
) -> int:
    mpv_bin = shutil.which("mpv")
    if mpv_bin is None:
        raise RuntimeError("mpv was not found in PATH. Install mpv and try again.")
    ytdlp_bin = shutil.which("yt-dlp")
    if ytdlp_bin is None:
        raise RuntimeError(
            "yt-dlp was not found in PATH.\n"
            "Install with Scoop:\n"
            "  scoop install yt-dlp\n"
            "Or install Python extras for this project:\n"
            "  python -m pip install \".[py-yt-dlp]\""
        )

    resolved: ResolvedMedia | None = None
    stream_url = url
    extra_headers: dict[str, str] = {}
    header_fields = ""

    if is_hianime_url(url):
        resolved = resolve_hianime_media(
            watch_url=url,
            preferred_audio="dub" if dub else "sub",
            requested_episode_number=episode_number,
        )
    elif is_anikage_url(url):
        resolved = resolve_anikage_media(
            watch_url=url,
            preferred_audio="dub" if dub else "sub",
            requested_episode_number=episode_number,
            requested_host=host,
        )
    elif is_9anime_url(url):
        resolved = resolve_9anime_media(
            watch_url=url,
            preferred_audio="dub" if dub else "sub",
            requested_episode_number=episode_number,
            requested_host=host,
        )

    if resolved is not None:
        stream_url = resolved.stream_url
        extra_headers = resolved.stream_headers
        header_fields = _build_http_header_fields(extra_headers)
        if verbose:
            episode_label = str(resolved.episode_number) if resolved.episode_number is not None else "unknown"
            print(
                f"[verbose] Streaming resolved media: audio={resolved.audio_type}, "
                f"episode={episode_label}, subtitles={len(resolved.subtitles)}"
            )

    duration_seconds = _estimate_duration_seconds(
        ytdlp_bin=ytdlp_bin,
        stream_url=stream_url,
        extra_headers=extra_headers,
        verbose=verbose,
    )
    cache_seconds = _resolve_cache_seconds(max_cache=max_cache, duration_seconds=duration_seconds)
    if verbose:
        cache_desc = "indefinite" if cache_seconds is None else f"{int(cache_seconds)}s"
        print(f"[verbose] Cache target: {cache_desc}")

    resolved_quality_urls = getattr(resolved, "quality_urls", None) if resolved is not None else None
    if resolved_quality_urls:
        stream_urls = [_select_direct_quality_url(resolved_quality_urls, quality, verbose)]
    else:
        selected_format = _select_quality_format(
            ytdlp_bin=ytdlp_bin,
            stream_url=stream_url,
            extra_headers=extra_headers,
            quality=quality,
            verbose=verbose,
        )
        if verbose:
            print(f"[verbose] Using stream format: {selected_format}")
        stream_urls = _resolve_stream_url_for_format(
            ytdlp_bin=ytdlp_bin,
            stream_url=stream_url,
            extra_headers=extra_headers,
            format_selector=selected_format,
        )

    # yt-dlp resolves a final CDN URL for playback. Passing site-specific headers to
    # that final URL causes 400s on 9anime's HD-1 CDN, so mpv should play it plain.
    mpv_header_fields = ""

    with tempfile.TemporaryDirectory(prefix="python_stream_") as tmpdir:
        cmd = [mpv_bin, "--cache=yes"]
        if cache_seconds is not None:
            cmd.append(f"--cache-secs={int(cache_seconds)}")
        if mpv_header_fields:
            cmd.append(f"--http-header-fields={mpv_header_fields}")

        if resolved and with_subtitles and resolved.subtitles:
            subtitle_dir = Path(tmpdir)
            try:
                download_subtitle_files(
                    subtitles=resolved.subtitles,
                    target_dir=subtitle_dir,
                    filename_stem=resolved.filename_stem,
                    simulate=False,
                    request_headers=resolved.stream_headers,
                )
            except Exception as exc:
                print(
                    f"Warning: subtitle download failed; continuing without subtitles ({exc}).",
                    file=sys.stderr,
                )
            else:
                for path in sorted(subtitle_dir.glob("*")):
                    cmd.append(f"--sub-file={path}")
                if verbose:
                    print(f"[verbose] Loaded {len(list(subtitle_dir.glob('*')))} subtitle file(s) into mpv.")

        cmd.append(stream_urls[0])
        for extra_audio_url in stream_urls[1:]:
            cmd.append(f"--audio-file={extra_audio_url}")
        if verbose:
            print(f"[verbose] Launching mpv: {' '.join(cmd[:4])} ...")
        completed = subprocess.run(cmd, check=False)
        return completed.returncode





