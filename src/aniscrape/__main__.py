from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
import threading

from aniscrape.core.downloader import download_with_ytdlp
from aniscrape.core.streamer import stream_with_mpv
from aniscrape.models import AnimeResult
from aniscrape.sites.anikage import expand_anikage_episode_range, is_anikage_url
from aniscrape.sites.hianime import expand_hianime_episode_range, resolve_hianime_next_episode_estimate
from aniscrape.sites.nineanime import expand_9anime_episode_range, is_9anime_url
from aniscrape.sites.registry import available_source_names, resolve_sources

SUBCOMMANDS = {"search", "download", "stream", "next", "d", "D", "s", "S", "n"}

BASE_HELP_COMMON_FLAGS = """Common Flags:
  -e, --episode      Pick episode number (download, stream)
  -q, --quality      Quality prompt or target quality (download, stream)
  --dub              Use dub audio only (download, stream)
  --sub              Include/load English subtitles (download, stream)
  --nosub            Disable subtitle handling (download, stream)
  --subonly          Download only subtitle files (download)
  --splitsubs        Download subtitles separately, optionally into subfolders (download)
  --host             Pick host server when the site offers multiple hosts (download, stream)
  --max              Stream cache cap: seconds, percent, or `indef` (stream)
  -v, --verbose      Show more runtime details (download, stream)

Use `aniscrape <command> -h` for command-specific help.
"""

BASE_HELP_COMMON_FLAGS_VERBOSE = """Common Flags (Detailed):
  -e, --episode
    Selects episode number from the series URL playlist. Useful for both download and stream.
  -q, --quality
    `-q` opens format selection. `-q 720`/`-q 720p` tries auto-match, else prompts from listed formats.
  --dub
    Enforces dub-only selection. If dub is missing for the episode, it fails with a clear message.
  --sub
    Enables English subtitle handling. For download this muxes by default; for stream this loads subtitles in mpv.
  --nosub
    Disables subtitle handling for the current command.
  --subonly
    Downloads only English `.vtt` files and skips media download.
  --splitsubs
    Downloads video and subtitles separately. `--splitsubs` alone keeps both in the current folder.
    `--splitsubs subs` puts subtitles in `./subs`. `--splitsubs vids|subs` puts video in `./vids`
    and subtitles in `./subs`.
  --host
    Selects the host server when the target site exposes multiple providers. Example: --host kami.
  --max
    Stream cache cap. Examples: `--max 120`, `--max 8%`, `--max indef`.
  -v, --verbose
    Prints internal decisions and extra runtime context.

Use `aniscrape <command> -h` for full command-specific flags/options.
"""


def build_parser(*, detailed_base_help: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aniscrape",
        description="Search anime titles and stream or download from supported anime watch pages (9anime prioritized by default).",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog=(
            BASE_HELP_COMMON_FLAGS_VERBOSE
            if detailed_base_help
            else BASE_HELP_COMMON_FLAGS
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version="0.4.1-beta",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        dest="global_verbose",
        action="store_true",
        help="Show detailed help with -h, or detailed runtime info in commands.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    search_parser = subparsers.add_parser("search", help="Search anime titles")
    search_parser.add_argument("query", help="Search query, e.g. 'one piece'")
    search_parser.add_argument(
        "--source",
        default="9anime",
        help="Source name(s), comma-separated. Default: 9anime.",
    )
    search_parser.add_argument(
        "-l",
        "--limit",
        type=int,
        default=6,
        help="Maximum results to return in total (default: 6).",
    )
    search_parser.add_argument(
        "--list-sources",
        action="store_true",
        help="List configured sources and exit.",
    )
    search_parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as JSON.",
    )
    search_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show extra runtime details.",
    )

    download_parser = subparsers.add_parser(
        "download",
        aliases=["d", "D"],
        help="Download from a watch URL using yt-dlp",
        add_help=False,
    )
    download_parser.add_argument("url", nargs="?", help="Episode/watch URL to download")
    download_flags = download_parser.add_argument_group(
        "Flags",
        "Boolean toggles for download behavior. Use `-v` for detail. Press `q` to stop, `x` to stop+cleanup.",
    )
    download_flags.add_argument(
        "--dub",
        action="store_true",
        help="Use dub audio only.",
    )
    download_flags.add_argument(
        "--sub",
        action="store_true",
        default=True,
        help="Include English subtitles.",
    )
    download_flags.add_argument(
        "--nosub",
        action="store_true",
        help="Disable subtitle handling.",
    )
    download_flags.add_argument(
        "--subonly",
        action="store_true",
        help="Download only English subtitle files.",
    )
    download_flags.add_argument(
        "--splitsubs",
        dest="splitsubs",
        nargs="?",
        const="__default__",
        default=None,
        help="Keep subtitles separate. Optional: `subs` or `downloads|subs`.",
    )
    download_flags.add_argument(
        "--simulate",
        action="store_true",
        help="Resolve and test without writing media files.",
    )
    download_flags.add_argument(
        "-a",
        action="store_true",
        dest="alphabetical",
        help="Sort search results alphabetically before selecting.",
    )
    download_options = download_parser.add_argument_group("Options")
    download_options.add_argument(
        "-h",
        "--help",
        action="help",
        help="Show this help message and exit.",
    )
    download_options.add_argument(
        "-V",
        "--version",
        action="version",
        version="0.4.1-beta",
        help="Show version and exit.",
    )
    download_options.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed runtime info and decisions.",
    )
    download_options.add_argument(
        "-s",
        "-S",
        "--search",
        dest="search_query",
        default=None,
        help="Search query to pick a title before downloading.",
    )
    download_options.add_argument(
        "-n",
        "-N",
        "--nth",
        nargs="?",
        const=1,
        type=int,
        default=None,
        help="Choose n-th search result directly. `-n` alone defaults to 1.",
    )
    download_options.add_argument(
        "-l",
        "--limit",
        type=int,
        default=6,
        help="Search result limit for --search (default: 6).",
    )
    download_options.add_argument(
        "--format",
        dest="video_format",
        default=None,
        help="yt-dlp format selector, e.g. 'bestvideo+bestaudio/best'.",
    )
    download_options.add_argument(
        "-q",
        "--quality",
        nargs="?",
        const="__prompt__",
        default=None,
        help="Quality chooser. `-q` prompts, `-q 720`/`-q 720p` tries direct match then prompts if unavailable.",
    )
    download_options.add_argument(
        "-e",
        "--episode",
        nargs="?",
        const="__latest__",
        default=None,
        help="Episode number to download. `-e` with no value picks latest available episode.",
    )
    download_options.add_argument(
        "--host",
        dest="host",
        default=None,
        help="Host server to use when the target site exposes multiple providers.",
    )
    download_options.add_argument(
        "-r",
        "--range",
        dest="episode_range",
        default=None,
        help="Download an episode range in the form <start>-<end> or <start>-latest.",
    )
    next_parser = subparsers.add_parser(
        "next",
        aliases=["n"],
        help="Resolve the next episode release estimate for a HiAnime watch URL",
        add_help=False,
    )
    next_parser.add_argument("url", nargs="?", help="HiAnime watch URL to inspect")
    next_flags = next_parser.add_argument_group(
        "Flags",
        "Search and selection flags for resolving a HiAnime watch URL before checking the next episode estimate.",
    )
    next_flags.add_argument(
        "-a",
        action="store_true",
        dest="alphabetical",
        help="Sort search results alphabetically before selecting.",
    )
    next_options = next_parser.add_argument_group("Options")
    next_options.add_argument(
        "-h",
        "--help",
        action="help",
        help="Show this help message and exit.",
    )
    next_options.add_argument(
        "-V",
        "--version",
        action="version",
        version="0.4.1-beta",
        help="Show version and exit.",
    )
    next_options.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed runtime info and decisions.",
    )
    next_options.add_argument(
        "-s",
        "-S",
        "--search",
        dest="search_query",
        default=None,
        help="Search query to pick a title before resolving the next episode estimate.",
    )
    next_options.add_argument(
        "-n",
        "-N",
        "--nth",
        nargs="?",
        const=1,
        type=int,
        default=None,
        help="Choose n-th search result directly. `-n` alone defaults to 1.",
    )
    next_options.add_argument(
        "-l",
        "--limit",
        type=int,
        default=6,
        help="Search result limit for --search (default: 6).",
    )

    stream_parser = subparsers.add_parser(
        "stream",
        aliases=["s", "S"],
        help="Stream episode/watch URL with mpv",
        add_help=False,
    )
    stream_parser.add_argument("url", nargs="?", help="Episode/watch URL to stream")
    stream_flags = stream_parser.add_argument_group(
        "Flags",
        "Boolean toggles for streaming behavior. Use `-v` to print detailed runtime behavior.",
    )
    stream_flags.add_argument(
        "--dub",
        action="store_true",
        help="Use dub audio only.",
    )
    stream_flags.add_argument(
        "--sub",
        action="store_true",
        default=True,
        help="Load English subtitles during playback.",
    )
    stream_flags.add_argument(
        "--nosub",
        action="store_true",
        help="Disable subtitle loading.",
    )
    stream_flags.add_argument(
        "-a",
        action="store_true",
        dest="alphabetical",
        help="Sort search results alphabetically before selecting.",
    )
    stream_options = stream_parser.add_argument_group("Options")
    stream_options.add_argument(
        "-h",
        "--help",
        action="help",
        help="Show this help message and exit.",
    )
    stream_options.add_argument(
        "-V",
        "--version",
        action="version",
        version="0.4.1-beta",
        help="Show version and exit.",
    )
    stream_options.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed runtime info and decisions.",
    )
    stream_options.add_argument(
        "-e",
        "--episode",
        nargs="?",
        const="__latest__",
        default=None,
        help="Episode number to stream. `-e` with no value picks latest available episode.",
    )
    stream_options.add_argument(
        "-s",
        "-S",
        "--search",
        dest="search_query",
        default=None,
        help="Search query to pick a title before streaming.",
    )
    stream_options.add_argument(
        "-n",
        "-N",
        "--nth",
        nargs="?",
        const=1,
        type=int,
        default=None,
        help="Choose n-th search result directly. `-n` alone defaults to 1.",
    )
    stream_options.add_argument(
        "-l",
        "--limit",
        type=int,
        default=6,
        help="Search result limit for --search (default: 6).",
    )
    stream_options.add_argument(
        "-q",
        "--quality",
        nargs="?",
        const="__prompt__",
        default=None,
        help="Quality chooser. `-q` prompts, `-q 720`/`-q 720p` tries direct match then prompts if unavailable.",
    )
    stream_options.add_argument(
        "--host",
        dest="host",
        default=None,
        help="Host server to use when the target site exposes multiple providers.",
    )
    stream_options.add_argument(
        "--max",
        dest="max_cache",
        default=None,
        help="Cache cap: `<seconds>`, `<seconds>s`, `<percent>%%`/`<percent>p`, or `indef`. Default: min(8%%, 150s).",
    )
    return parser


def format_text_results(results: list[AnimeResult]) -> str:
    if not results:
        return "No results found."
    lines = []
    for idx, item in enumerate(results, start=1):
        lines.append(f"{idx}. [{item.source}] {item.title}")
        lines.append(f"   {item.url}")
    return "\n".join(lines)


def _is_url(value: str | None) -> bool:
    if not value:
        return False
    lowered = value.strip().lower()
    return lowered.startswith("http://") or lowered.startswith("https://")

def _run_with_search_spinner(label: str, action):
    if not sys.stdout.isatty():
        return action()

    done = threading.Event()
    box: dict[str, object] = {}

    def worker() -> None:
        try:
            box["value"] = action()
        except Exception as exc:
            box["error"] = exc
        finally:
            done.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    frames = [".", "..", "..."]
    idx = 0
    while not done.wait(0.35):
        print(f"\r{label}{frames[idx % len(frames)]}   ", end="", flush=True)
        idx += 1

    print(f"\r{' ' * (len(label) + 6)}\r", end="", flush=True)
    thread.join()

    error = box.get("error")
    if error is not None:
        raise error
    return box.get("value")

def _resolve_target_url(
    *,
    url_arg: str | None,
    search_query: str | None,
    limit: int,
    nth: int | None,
    alphabetical: bool,
    verbose: bool,
) -> str:
    query = search_query
    if not query and url_arg and not _is_url(url_arg):
        query = url_arg

    if not query:
        if not url_arg:
            raise RuntimeError("Provide a URL or use --search <query>.")
        return url_arg

    provider = resolve_sources("9anime")[0]
    results = _run_with_search_spinner("Searching", lambda: provider.search(query, limit=max(1, limit)))
    if alphabetical:
        results = sorted(results, key=lambda item: item.title.lower())

    if not results:
        raise RuntimeError(f"No search results found for '{query}'.")

    if nth is not None:
        if nth < 1 or nth > len(results):
            raise RuntimeError(f"-n out of range. Choose 1 to {len(results)}.")
        selected = results[nth - 1]
        if verbose:
            print(f"[verbose] Selected result #{nth}: {selected.title}")
        return selected.url

    print("Search results:")
    print(format_text_results(results))
    if not sys.stdin.isatty():
        raise RuntimeError("Interactive selection requires a TTY. Use -n to choose directly.")
    try:
        picked = input("Pick result number: ").strip()
    except EOFError as exc:
        raise RuntimeError("No interactive input available. Use -n to choose directly.") from exc
    if not picked.isdigit():
        raise RuntimeError("Invalid selection. Enter a numeric result index.")
    selected_index = int(picked)
    if selected_index < 1 or selected_index > len(results):
        raise RuntimeError(f"Selection out of range. Choose 1 to {len(results)}.")
    selected = results[selected_index - 1]
    if verbose:
        print(f"[verbose] Selected result #{selected_index}: {selected.title}")
    return selected.url


def handle_search(args: argparse.Namespace) -> int:
    if args.list_sources:
        print("Available sources:")
        for name in available_source_names():
            print(f"- {name}")
        return 0

    try:
        providers = resolve_sources(args.source)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    results: list[AnimeResult] = []
    for provider in providers:
        remaining = max(args.limit - len(results), 0)
        if remaining == 0:
            break
        try:
            provider_results = _run_with_search_spinner("Searching", lambda: provider.search(args.query, limit=remaining))
            results.extend(provider_results)
        except Exception as exc:  # pragma: no cover
            print(f"Warning: source '{provider.name}' failed: {exc}", file=sys.stderr)

    if args.json:
        print(json.dumps([asdict(result) for result in results], indent=2))
    else:
        print(format_text_results(results))
    return 0


def handle_download(args: argparse.Namespace) -> int:
    verbose = bool(getattr(args, "verbose", False) or getattr(args, "global_verbose", False))
    try:
        target_url = _resolve_target_url(
            url_arg=args.url,
            search_query=args.search_query,
            limit=args.limit,
            nth=args.nth,
            alphabetical=args.alphabetical,
            verbose=verbose,
        )

        if args.episode is not None and args.episode_range is not None:
            raise RuntimeError("Use either -e/--episode or -r/--range, not both.")

        if args.episode_range is not None:
            if not target_url or not target_url.startswith(("http://", "https://")):
                raise RuntimeError("Episode range download requires a valid URL target.")
            if is_9anime_url(target_url):
                episode_labels = expand_9anime_episode_range(target_url, args.episode_range)
            elif is_anikage_url(target_url):
                episode_labels = expand_anikage_episode_range(target_url, args.episode_range)
            else:
                episode_labels = expand_hianime_episode_range(target_url, args.episode_range)
            print(f"Episodes selected: {', '.join(episode_labels)}")
            for episode_label in episode_labels:
                print(f"Downloading episode {episode_label}...")
                rc = download_with_ytdlp(
                    url=target_url,
                    video_format=args.video_format,
                    quality=args.quality,
                    with_subtitles=(args.sub and not args.nosub),
                    sub_only=args.subonly,
                    split_subs=args.splitsubs,
                    dub=args.dub,
                    episode_number=episode_label,
                    host=args.host,
                    simulate=args.simulate,
                    verbose=verbose,
                )
                if rc == 130:
                    print("Download stopped by user (q).", file=sys.stderr)
                    return rc
                if rc == 131:
                    print("Download stopped by user (x). Partial fragments were cleaned.", file=sys.stderr)
                    return rc
                if rc != 0:
                    print(f"Episode {episode_label} failed.", file=sys.stderr)
                    return rc
            return 0

        rc = download_with_ytdlp(
            url=target_url,
            video_format=args.video_format,
            quality=args.quality,
            with_subtitles=(args.sub and not args.nosub),
            sub_only=args.subonly,
            split_subs=args.splitsubs,
            dub=args.dub,
            episode_number=args.episode,
            host=args.host,
            simulate=args.simulate,
            verbose=verbose,
        )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if rc == 130:
        print("Download stopped by user (q).", file=sys.stderr)
        return rc
    if rc == 131:
        print("Download stopped by user (x). Partial fragments were cleaned.", file=sys.stderr)
        return rc
    if rc != 0:
        print("yt-dlp reported a failure.", file=sys.stderr)
        return rc
    return 0

def handle_stream(args: argparse.Namespace) -> int:
    verbose = bool(getattr(args, "verbose", False) or getattr(args, "global_verbose", False))
    try:
        target_url = _resolve_target_url(
            url_arg=args.url,
            search_query=args.search_query,
            limit=args.limit,
            nth=args.nth,
            alphabetical=args.alphabetical,
            verbose=verbose,
        )
        rc = stream_with_mpv(
            url=target_url,
            dub=args.dub,
            episode_number=args.episode,
            host=args.host,
            with_subtitles=(args.sub and not args.nosub),
            quality=args.quality,
            max_cache=args.max_cache,
            verbose=verbose,
        )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if rc != 0:
        print("mpv reported a failure.", file=sys.stderr)
        return rc
    return 0


def handle_next(args: argparse.Namespace) -> int:
    verbose = bool(getattr(args, "verbose", False) or getattr(args, "global_verbose", False))
    try:
        target_url = _resolve_target_url(
            url_arg=args.url,
            search_query=args.search_query,
            limit=args.limit,
            nth=args.nth,
            alphabetical=args.alphabetical,
            verbose=verbose,
        )
        estimate = resolve_hianime_next_episode_estimate(target_url)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if verbose:
        print(f"[verbose] Resolved target URL: {target_url}")

    if estimate is None:
        print("Next episode release counter is unavailable.")
    else:
        print(f"Estimated the next episode will come at {estimate}")
    return 0


def main() -> int:
    argv = sys.argv[1:]
    has_subcommand = any(token in SUBCOMMANDS for token in argv)
    wants_help = ("-h" in argv) or ("--help" in argv)
    wants_verbose = ("-v" in argv) or ("--verbose" in argv)

    # Show root help explicitly when requested, including verbose variant.
    if (wants_help and not has_subcommand) or (wants_verbose and not has_subcommand):
        parser = build_parser(detailed_base_help=wants_verbose)
        parser.print_help()
        return 0

    parser = build_parser()
    args = parser.parse_args()
    if args.command == "search":
        return handle_search(args)
    if args.command in {"download", "d", "D"}:
        return handle_download(args)
    if args.command in {"stream", "s", "S"}:
        return handle_stream(args)
    if args.command in {"next", "n"}:
        return handle_next(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
