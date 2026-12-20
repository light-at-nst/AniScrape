from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from aniscrape.core.anikage import is_anikage_url, resolve_anikage_media
from aniscrape.sites.nineanime import is_9anime_url, resolve_9anime_media

from .common import (
    _cleanup_partial_files,
    _create_temp_download_dir,
    _find_downloaded_media_file,
    _move_outputs_to_destination,
    _mux_subtitles_into_media,
    _remove_dir_tree,
    download_subtitle_files,
    is_hianime_url,
)
from .hianime import resolve_hianime_media


def _select_direct_quality_url(
    quality_urls: dict[str, str],
    quality: str | None,
    verbose: bool,
) -> str:
    available = sorted(quality_urls, key=lambda item: int(item))
    if not available:
        raise RuntimeError("No direct quality URLs are available.")

    if quality is None:
        selected_quality = available[-1]
        if verbose:
            print(f"[verbose] No quality flag provided; using direct {selected_quality}p.")
        return quality_urls[selected_quality]

    if quality == "__prompt__":
        print("Available qualities:", ", ".join(f"{item}p" for item in available))
        if not sys.stdin.isatty():
            raise RuntimeError("Interactive quality selection requires a TTY. Use --quality <value>.")
        try:
            selected = input("Choose quality: ").strip().lower().removesuffix("p")
        except EOFError as exc:
            raise RuntimeError("No interactive input available. Use --quality <value>.") from exc
        if selected not in quality_urls:
            raise RuntimeError(f"Quality '{selected}' is unavailable. Available: {', '.join(available)}.")
        return quality_urls[selected]

    match = re.search(r"(\d{3,4})", quality)
    if match:
        wanted = match.group(1)
        if wanted in quality_urls:
            if verbose:
                print(f"[verbose] Using direct {wanted}p URL.")
            return quality_urls[wanted]
        raise RuntimeError(f"Requested quality {wanted}p not found. Available: {', '.join(f'{item}p' for item in available)}.")

    return quality_urls[available[-1]]


def _resolve_output_directories(split_subs: str | None) -> tuple[Path, Path]:
    base_dir = Path.cwd().resolve()
    video_dir = base_dir
    subtitle_dir = base_dir

    if split_subs is None:
        return video_dir, subtitle_dir

    spec = split_subs.strip()
    if not spec or spec == "__default__":
        return video_dir, subtitle_dir

    if "|" in spec:
        download_part, subtitle_part = spec.split("|", 1)
        download_part = download_part.strip()
        subtitle_part = subtitle_part.strip()
        if not download_part or not subtitle_part:
            raise RuntimeError("--splitsubs expects '<downloads>|<subtitles>' when using '|'.")
        video_dir = base_dir / download_part
        subtitle_dir = base_dir / subtitle_part
    else:
        subtitle_dir = base_dir / spec

    return video_dir, subtitle_dir


def _run_download_process(
    cmd: list[str],
    verbose: bool,
    target_dir: Path,
    filename_stem: str | None,
    temp_dir: Path,
) -> int:
    process = subprocess.Popen(cmd)
    if not sys.stdin.isatty():
        return process.wait()

    if os.name == "nt":
        import msvcrt

        quit_notice_printed = False
        while process.poll() is None:
            if msvcrt.kbhit():
                key = msvcrt.getwch()
                if key in {"q", "Q"}:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    return 130
                if key in {"x", "X"}:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    removed = _cleanup_partial_files(target_dir, filename_stem)
                    _remove_dir_tree(temp_dir)
                    if verbose:
                        print(f"[verbose] Cleanup removed {removed} partial file(s) and temp directory.")
                    return 131
            elif verbose and not quit_notice_printed:
                print("[verbose] Press q to stop; press x to stop and delete fragment files.")
                quit_notice_printed = True
            time.sleep(0.05)
        return process.returncode or 0

    return process.wait()


def _select_quality_format(
    ytdlp_bin: str,
    download_url: str,
    extra_headers: dict[str, str],
    quality: str | None,
    explicit_format: str | None,
    verbose: bool,
) -> str:
    def _normalize_format_choice(format_id: str, listing_line: str) -> str:
        if "video only" in listing_line.lower():
            return f"{format_id}+bestaudio/best"
        return format_id

    if explicit_format:
        if verbose:
            print(f"[verbose] Using explicit format selector: {explicit_format}")
        return explicit_format
    if quality is None:
        if verbose:
            print("[verbose] No quality flag provided; defaulting to best quality.")
        return "bestvideo+bestaudio/best"

    list_cmd = [ytdlp_bin, "-F"]
    for key, value in extra_headers.items():
        list_cmd.extend(["--add-headers", f"{key}:{value}"])
    list_cmd.append(download_url)

    completed = subprocess.run(list_cmd, check=False, text=True, capture_output=True)
    if completed.returncode != 0:
        raise RuntimeError("Failed to list available qualities.")

    format_listing = completed.stdout.strip()
    if not format_listing and verbose:
        print("No format list output received from yt-dlp.")

    if quality and quality != "__prompt__":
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
        raise RuntimeError("Interactive quality selection requires a TTY. Use --format.")

    try:
        selected = input("Select format code from the list above: ").strip()
    except EOFError as exc:
        raise RuntimeError("No interactive input available. Use --quality <value> or --format.") from exc
    if not selected:
        raise RuntimeError("No format selected.")
    return selected


def download_with_ytdlp(
    url: str,
    video_format: str | None = None,
    quality: str | None = None,
    with_subtitles: bool = True,
    sub_only: bool = False,
    dub: bool = False,
    episode_number: str | None = None,
    host: str | None = None,
    simulate: bool = False,
    verbose: bool = False,
    split_subs: str | None = None,
) -> int:
    ytdlp_bin = shutil.which("yt-dlp")
    if ytdlp_bin is None:
        raise RuntimeError(
            "yt-dlp was not found in PATH.\n"
            "Install with Scoop:\n"
            "  scoop install yt-dlp\n"
            "Or install Python extras for this project:\n"
            "  python -m pip install \".[py-yt-dlp]\""
        )

    video_destination_dir, subtitle_destination_dir = _resolve_output_directories(split_subs)
    video_destination_dir.mkdir(parents=True, exist_ok=True)
    if split_subs is not None:
        subtitle_destination_dir.mkdir(parents=True, exist_ok=True)

    temp_base_dir = video_destination_dir
    temp_dir = _create_temp_download_dir(temp_base_dir)
    target_dir = temp_dir

    try:
        output_template = str(target_dir / "%(title)s [%(id)s].%(ext)s")
        cmd = [ytdlp_bin]
        download_url = url
        extra_headers: dict[str, str] = {}
        forced_filename_stem: str | None = None
        english_subtitles: list[tuple[str, str]] = []
        subtitle_headers: dict[str, str] | None = None
        resolved_quality_urls: dict[str, str] | None = None

        if is_hianime_url(url):
            resolved = resolve_hianime_media(
                watch_url=url,
                preferred_audio="dub" if dub else "sub",
                requested_episode_number=episode_number,
            )
            download_url = resolved.stream_url
            extra_headers = resolved.stream_headers
            forced_filename_stem = resolved.filename_stem
            english_subtitles = resolved.subtitles
            subtitle_headers = resolved.stream_headers
            if verbose:
                episode_label = str(resolved.episode_number) if resolved.episode_number is not None else "unknown"
                print(
                    f"[verbose] Resolved HiAnime media: audio={resolved.audio_type}, "
                    f"episode={episode_label}, subtitles={len(english_subtitles)}"
                )
        elif is_9anime_url(url):
            resolved = resolve_9anime_media(
                watch_url=url,
                preferred_audio="dub" if dub else "sub",
                requested_episode_number=episode_number,
                requested_host=host,
            )
            download_url = resolved.stream_url
            extra_headers = resolved.stream_headers
            forced_filename_stem = resolved.filename_stem
            english_subtitles = resolved.subtitles
            subtitle_headers = resolved.stream_headers
            resolved_quality_urls = resolved.quality_urls
            if verbose:
                episode_label = str(resolved.episode_number) if resolved.episode_number is not None else "unknown"
                print(
                    f"[verbose] Resolved 9anime media: audio={resolved.audio_type}, "
                    f"episode={episode_label}, host={host or 'auto'}, subtitles={len(english_subtitles)}"
                )
        elif is_anikage_url(url):
            resolved = resolve_anikage_media(
                watch_url=url,
                preferred_audio="dub" if dub else "sub",
                requested_episode_number=episode_number,
                requested_host=host,
            )
            download_url = resolved.stream_url
            extra_headers = resolved.stream_headers
            forced_filename_stem = resolved.filename_stem
            english_subtitles = resolved.subtitles
            subtitle_headers = resolved.stream_headers
            if verbose:
                episode_label = str(resolved.episode_number) if resolved.episode_number is not None else "unknown"
                print(
                    f"[verbose] Resolved Anikage media: audio={resolved.audio_type}, "
                    f"episode={episode_label}, subtitles={len(english_subtitles)}"
                )

        if sub_only:
            if not forced_filename_stem:
                raise RuntimeError("--subonly is currently supported for resolved HiAnime or Anikage URLs only.")
            if not english_subtitles:
                raise RuntimeError("No English subtitles found for this episode.")
            download_subtitle_files(
                subtitles=english_subtitles,
                target_dir=target_dir,
                filename_stem=forced_filename_stem,
                simulate=simulate,
                request_headers=subtitle_headers,
            )
            generated = [path for path in target_dir.iterdir() if path.is_file()]
            _move_outputs_to_destination(generated, subtitle_destination_dir)
            for path in generated:
                print(f"Downloaded episode: {path.name}")
            _remove_dir_tree(temp_dir)
            return 0

        if forced_filename_stem:
            output_template = str(target_dir / f"{forced_filename_stem}.%(ext)s")

        cmd.extend(["--output", output_template])
        if verbose:
            cmd.extend(["--newline"])
        else:
            cmd.extend(["--quiet", "--progress", "--no-warnings"])

        if resolved_quality_urls and video_format is None:
            download_url = _select_direct_quality_url(
                quality_urls=resolved_quality_urls,
                quality=quality,
                verbose=verbose,
            )
        else:
            selected_format = _select_quality_format(
                ytdlp_bin=ytdlp_bin,
                download_url=download_url,
                extra_headers=extra_headers,
                quality=quality,
                explicit_format=video_format,
                verbose=verbose,
            )
            if verbose:
                print(f"[verbose] Using yt-dlp format: {selected_format}")
            cmd.extend(["--format", selected_format])
        if simulate:
            cmd.append("--simulate")

        for key, value in extra_headers.items():
            cmd.extend(["--add-headers", f"{key}:{value}"])

        cmd.append(download_url)
        completed_code = _run_download_process(
            cmd,
            verbose=verbose,
            target_dir=target_dir,
            filename_stem=forced_filename_stem,
            temp_dir=temp_dir,
        )
        if verbose:
            print(f"[verbose] yt-dlp exit code: {completed_code}")

        split_subtitle_paths: list[Path] = []
        if completed_code == 0 and with_subtitles and forced_filename_stem:
            if split_subs is not None:
                split_subtitle_paths = download_subtitle_files(
                    subtitles=english_subtitles,
                    target_dir=target_dir,
                    filename_stem=forced_filename_stem,
                    simulate=simulate,
                    request_headers=subtitle_headers,
                )
            else:
                if not simulate and english_subtitles:
                    media_path = _find_downloaded_media_file(target_dir, forced_filename_stem)
                    if media_path is None:
                        raise RuntimeError("Download finished but media file was not found for subtitle muxing.")
                    with tempfile.TemporaryDirectory(prefix="python_submux_") as tmpdir:
                        subtitle_paths = download_subtitle_files(
                            subtitles=english_subtitles,
                            target_dir=Path(tmpdir),
                            filename_stem=forced_filename_stem,
                            simulate=False,
                            request_headers=subtitle_headers,
                        )
                        if subtitle_paths:
                            if verbose:
                                print(f"[verbose] Muxing {len(subtitle_paths)} subtitle track(s) into {media_path.name}")
                            _mux_subtitles_into_media(
                                media_path=media_path,
                                subtitle_paths=subtitle_paths,
                                verbose=verbose,
                            )

        if completed_code == 0:
            media_outputs_to_move: list[Path] = []
            if forced_filename_stem:
                media_path = _find_downloaded_media_file(target_dir, forced_filename_stem)
                if media_path:
                    media_outputs_to_move.append(media_path)
            subtitle_outputs_to_move = split_subtitle_paths if split_subs is not None else []
            _move_outputs_to_destination(media_outputs_to_move, video_destination_dir)
            _move_outputs_to_destination(subtitle_outputs_to_move, subtitle_destination_dir)
            for path in [*media_outputs_to_move, *subtitle_outputs_to_move]:
                print(f"Downloaded episode: {path.name}")
            _remove_dir_tree(temp_dir)
        else:
            _remove_dir_tree(temp_dir)

        return completed_code
    except Exception:
        _remove_dir_tree(temp_dir)
        raise
