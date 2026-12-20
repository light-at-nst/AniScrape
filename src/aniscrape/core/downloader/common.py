from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

_PLAYLIST_ID_PATTERN = re.compile(r"-(?P<playlist_id>\d+)$")
_NON_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


@dataclass(slots=True)
class ResolvedMedia:
    stream_url: str
    stream_headers: dict[str, str]
    filename_stem: str
    subtitles: list[tuple[str, str]]
    episode_number: str | None
    audio_type: str


def is_hianime_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return "hianime." in host or "hianimez." in host


def _http_get_text(url: str, headers: dict[str, str]) -> str:
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            req = Request(url, headers=headers)
            with urlopen(req, timeout=20) as response:
                return response.read().decode("utf-8", errors="ignore")
        except (TimeoutError, socket.timeout, URLError, HTTPError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(0.35)
    raise RuntimeError(f"Request failed for {url}: {last_error}")


def _episode_numeric_value(label: str) -> float | None:
    try:
        return float(label.strip())
    except ValueError:
        return None


def _episode_sort_key(label: str) -> tuple[int, float, str]:
    numeric = _episode_numeric_value(label)
    if numeric is not None:
        return (0, numeric, label)
    return (1, float("inf"), label.lower())


def _format_available_episode_summary(ep_items: list[tuple[str, str]]) -> str:
    labels = [label for _, label in ep_items]
    if not labels:
        return "none"

    integer_values = sorted({int(label) for label in labels if label.isdigit()})
    extras = sorted([label for label in labels if not label.isdigit()], key=_episode_sort_key)

    if not integer_values:
        return ", ".join(sorted(labels, key=_episode_sort_key))

    start = integer_values[0]
    end = integer_values[-1]
    base = str(start) if start == end else f"{start}-{end}"
    integer_set = set(integer_values)
    missing = [str(value) for value in range(start, end + 1) if value not in integer_set]

    suffix_parts: list[str] = []
    if extras:
        suffix_parts.append("with " + ", ".join(extras))
    if missing:
        suffix_parts.append("except " + ", ".join(missing))
    if suffix_parts:
        return base + " " + " ".join(suffix_parts)
    return base


def _resolve_latest_episode_label(ep_items: list[tuple[str, str]]) -> str:
    if not ep_items:
        raise RuntimeError("No episodes found for this title.")
    labels = [label for _, label in ep_items]
    return max(labels, key=_episode_sort_key)


def _choose_episode_interactively(ep_items: list[tuple[str, str]]) -> str:
    if not ep_items:
        raise RuntimeError("No episodes found for this title.")
    if not sys.stdin.isatty():
        raise RuntimeError(
            "Episode selection requires a TTY. Use -e <episode> or -e for latest episode."
        )

    summary = _format_available_episode_summary(ep_items)
    print(f"Available episodes : {summary}")
    try:
        selected = input("Choose episode number (blank = latest): ").strip()
    except EOFError as exc:
        raise RuntimeError("No interactive input available. Use -e <episode> or -e.") from exc

    if not selected:
        return _resolve_latest_episode_label(ep_items)
    return selected


def _resolve_episode_id_from_selector(
    ep_items: list[tuple[str, str]],
    selector: str | None,
    *,
    fallback_episode_id: str | None,
) -> tuple[str | None, str | None]:
    if not ep_items:
        return fallback_episode_id, None

    selected_label: str | None = None
    if selector == "__latest__":
        selected_label = _resolve_latest_episode_label(ep_items)
    elif selector is None:
        if fallback_episode_id is not None:
            mapped = next((num for ep_id, num in ep_items if ep_id == fallback_episode_id), None)
            return fallback_episode_id, mapped
        selected_label = _choose_episode_interactively(ep_items)
    else:
        selected_label = selector.strip()

    if selected_label is None:
        return fallback_episode_id, None

    selected_id = next(
        (episode_id for episode_id, number in ep_items if number.strip() == selected_label),
        None,
    )
    if selected_id is None:
        raise RuntimeError(f"Episode {selected_label} was not found for this anime.")
    return selected_id, selected_label


def _is_english_subtitle(label: str) -> bool:
    normalized = label.strip().lower()
    return "english" in normalized or normalized.startswith("en") or normalized == "eng"


def download_subtitle_files(
    subtitles: list[tuple[str, str]],
    target_dir: Path,
    filename_stem: str,
    simulate: bool,
    request_headers: dict[str, str] | None = None,
) -> list[Path]:
    if simulate or not subtitles:
        return []

    written_paths: list[Path] = []
    seen: set[str] = set()
    count = 0
    for label, subtitle_url in subtitles:
        if subtitle_url in seen:
            continue
        seen.add(subtitle_url)
        count += 1

        ext = Path(urlparse(subtitle_url).path).suffix or ".vtt"
        if count == 1:
            output_path = target_dir / f"{filename_stem}{ext}"
        else:
            output_path = target_dir / f"{filename_stem}.{count}{ext}"

        req = Request(
            subtitle_url,
            headers=request_headers
            or {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Referer": "https://megacloud.blog/",
            },
        )
        with urlopen(req, timeout=20) as response:
            output_path.write_bytes(response.read())
        written_paths.append(output_path)

    return written_paths


def _find_downloaded_media_file(target_dir: Path, filename_stem: str) -> Path | None:
    candidates = []
    prefix = f"{filename_stem}."
    for path in target_dir.iterdir():
        if not path.is_file():
            continue
        if not path.name.startswith(prefix):
            continue
        if path.suffix.lower() in {".vtt", ".srt", ".ass", ".ytdl", ".part", ".tmp"}:
            continue
        candidates.append(path)
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _mux_subtitles_into_media(
    media_path: Path,
    subtitle_paths: list[Path],
    *,
    verbose: bool = False,
) -> None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        raise RuntimeError("ffmpeg was not found in PATH. Install ffmpeg or use --splitsubs.")

    temp_output = media_path.with_name(f"{media_path.stem}.muxing{media_path.suffix}")
    cmd: list[str] = [ffmpeg_bin, "-y"]
    if verbose:
        cmd.extend(["-loglevel", "warning"])
    else:
        cmd.extend(["-hide_banner", "-loglevel", "error", "-nostats"])
    cmd.extend(["-i", str(media_path)])
    for subtitle_path in subtitle_paths:
        cmd.extend(["-i", str(subtitle_path)])

    cmd.extend(["-map", "0:v", "-map", "0:a?", "-map_metadata", "0"])
    for idx in range(len(subtitle_paths)):
        cmd.extend(["-map", f"{idx + 1}:0"])

    cmd.extend(["-c:v", "copy", "-c:a", "copy"])
    if media_path.suffix.lower() == ".mp4":
        cmd.extend(["-c:s", "mov_text"])
    else:
        cmd.extend(["-c:s", "copy"])

    for idx, subtitle_path in enumerate(subtitle_paths):
        label = subtitle_path.stem.split(".")[-1].replace("_", " ").strip() or "English"
        cmd.extend(["-metadata:s:s:" + str(idx), "language=eng"])
        cmd.extend(["-metadata:s:s:" + str(idx), f"title={label.title()}"])
        if idx == 0:
            cmd.extend(["-disposition:s:0", "default"])

    cmd.append(str(temp_output))
    completed = subprocess.run(cmd, check=False)
    if completed.returncode != 0:
        raise RuntimeError("ffmpeg failed while muxing subtitles into the media file.")

    temp_output.replace(media_path)


def _cleanup_partial_files(target_dir: Path, filename_stem: str | None) -> int:
    removed = 0
    if not filename_stem:
        return removed
    needle = filename_stem.lower()
    for path in target_dir.iterdir():
        if not path.is_file():
            continue
        lowered = path.name.lower()
        if needle not in lowered:
            continue
        is_partial = lowered.endswith(".ytdl") or lowered.endswith(".tmp") or ".part" in lowered
        if not is_partial:
            continue
        deleted = False
        for _ in range(25):
            try:
                path.unlink()
                removed += 1
                deleted = True
                break
            except OSError:
                time.sleep(0.08)
        if not deleted:
            continue
    return removed


def _create_temp_download_dir(base_dir: Path) -> Path:
    for idx in range(0, 10_000):
        name = ".tempdl" if idx == 0 else f".tempdl-{idx}"
        candidate = base_dir / name
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise RuntimeError("Failed to allocate a temporary download directory.")


def _remove_dir_tree(path: Path) -> None:
    if not path.exists():
        return
    for _ in range(25):
        try:
            shutil.rmtree(path)
            return
        except OSError:
            time.sleep(0.08)


def _move_outputs_to_destination(paths: list[Path], destination_dir: Path) -> None:
    for src in paths:
        if not src.exists() or not src.is_file():
            continue
        dst = destination_dir / src.name
        if dst.exists():
            dst.unlink()
        shutil.move(str(src), str(dst))
