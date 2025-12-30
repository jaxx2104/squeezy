import argparse
import concurrent.futures
import sys
from pathlib import Path

from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeRemainingColumn,
)

from .config import CONFIG, QUALITY_PRESETS
from .history import load_history, save_history
from .utils import console, format_size
from .video import compress_video, get_video_files


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description="Compress videos using NVENC")
    parser.add_argument(
        "directory",
        nargs="?",
        default=CONFIG["default_directory"],
        help=f"Directory to scan for videos (default: {CONFIG['default_directory']})",
    )
    parser.add_argument(
        "--output",
        "-o",
        help="Output directory (default: create 'compressed' folder inside source)",
    )
    parser.add_argument(
        "--quality",
        choices=["balanced", "high", "fast"],
        default="balanced",
        help="Compression quality (default: balanced)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=CONFIG["default_workers"],
        help=f"Number of parallel workers (default: {CONFIG['default_workers']})",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=CONFIG.get("max_processed_files", 0),
        help="Maximum number of files to process (0 for no limit)",
    )
    parser.add_argument(
        "--min-size",
        type=float,
        default=CONFIG.get("min_file_size_mb", 0),
        help="Minimum file size in MB to process (0 for no limit)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show commands without executing",
    )

    return parser.parse_args()


def filter_videos(
    videos: list[Path],
    history_set: set[str],
    args: argparse.Namespace,
    source_dir: Path,
) -> tuple[list[Path], int, int]:
    """Filter videos based on history, size, and output existence.

    Returns:
        Tuple of (videos_to_process, skipped_count, too_small_count)
    """
    videos_to_process = []
    skipped_count = 0
    too_small_count = 0
    min_size_bytes = args.min_size * 1024 * 1024

    output_base = Path(args.output) if args.output else source_dir / "compressed"

    for video in videos:
        video_path = str(video.resolve())

        # Check file size
        if min_size_bytes > 0 and video.stat().st_size < min_size_bytes:
            too_small_count += 1
            continue

        # Check if output exists
        relative_path = video.relative_to(source_dir)
        output_path = output_base / relative_path

        if output_path.exists():
            skipped_count += 1
            continue

        # Check if already processed (O(1) lookup with set)
        if video_path in history_set:
            skipped_count += 1
            continue

        videos_to_process.append(video)

        # Stop if limit reached
        if args.limit > 0 and len(videos_to_process) >= args.limit:
            break

    return videos_to_process, skipped_count, too_small_count


def run_compression(
    videos_to_process: list[Path],
    args: argparse.Namespace,
    source_dir: Path,
    output_base: Path,
) -> list[str]:
    """Run parallel video compression with progress display.

    Returns:
        List of newly processed video paths to add to history.
    """
    newly_processed: list[str] = []

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        overall_task = progress.add_task(
            "[cyan]Overall Progress", total=len(videos_to_process)
        )

        with concurrent.futures.ThreadPoolExecutor(
            max_workers=args.workers
        ) as executor:
            future_to_video = {}

            for video in videos_to_process:
                relative_path = video.relative_to(source_dir)
                output_path = output_base / relative_path

                future = executor.submit(
                    compress_video,
                    video,
                    output_path,
                    QUALITY_PRESETS[args.quality],
                    progress,
                    dry_run=args.dry_run,
                )
                future_to_video[future] = (video, output_path)

            for future in concurrent.futures.as_completed(future_to_video):
                video, output_path = future_to_video[future]
                try:
                    success = future.result()
                    if success and not args.dry_run:
                        original_size = video.stat().st_size
                        new_size = output_path.stat().st_size
                        savings = (original_size - new_size) / original_size * 100

                        console.print(
                            f"[green]Compressed {video.name}: "
                            f"{format_size(original_size)} -> {format_size(new_size)} "
                            f"({savings:.1f}% saved)[/green]"
                        )

                        newly_processed.append(str(video.resolve()))
                except Exception as e:
                    console.print(f"[red]Error processing {video.name}: {e}[/red]")

                progress.advance(overall_task)

    return newly_processed


def main() -> None:
    """Main entry point for the CLI."""
    args = parse_args()

    source_dir = Path(args.directory)
    if not source_dir.exists():
        console.print(f"[red]Error:[/red] Directory '{source_dir}' does not exist.")
        sys.exit(1)

    videos = sorted(get_video_files(source_dir))
    if not videos:
        console.print(f"[yellow]No video files found in {source_dir}[/yellow]")
        sys.exit(0)

    console.print(f"[green]Found {len(videos)} video files in {source_dir}[/green]")

    history = load_history()
    history_set = set(history)  # O(1) lookup for filtering
    videos_to_process, skipped_count, too_small_count = filter_videos(
        videos, history_set, args, source_dir
    )

    if too_small_count > 0:
        console.print(
            f"[yellow]Skipped {too_small_count} files "
            f"(below {args.min_size:.0f} MB minimum size)[/yellow]"
        )
    if skipped_count > 0:
        console.print(
            f"[yellow]Skipped {skipped_count} files "
            f"(already processed or output exists)[/yellow]"
        )

    if not videos_to_process:
        console.print(
            "[green]All files processed! (or limit reached with no new files)[/green]"
        )
        sys.exit(0)

    preset = QUALITY_PRESETS[args.quality]
    console.print(
        f"[cyan]Quality mode: {args.quality} "
        f"(preset: {preset['preset']}, cq: {preset['cq']})[/cyan]"
    )
    console.print(f"[cyan]Processing {len(videos_to_process)} files...[/cyan]")

    output_base = Path(args.output) if args.output else source_dir / "compressed"

    if not args.dry_run:
        output_base.mkdir(parents=True, exist_ok=True)

    newly_processed = run_compression(
        videos_to_process, args, source_dir, output_base
    )

    # Batch save history after all processing is complete
    if newly_processed:
        history.extend(newly_processed)
        save_history(history)
        console.print(
            f"[green]Saved {len(newly_processed)} entries to history[/green]"
        )


if __name__ == "__main__":
    main()
