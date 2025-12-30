import re
import subprocess
from pathlib import Path

from rich.progress import Progress

from .config import VIDEO_EXTENSIONS
from .utils import console


def get_video_files(directory: Path) -> list[Path]:
    """Recursively find all video files in directory."""
    return [
        p
        for p in directory.rglob("*")
        if p.suffix.lower() in VIDEO_EXTENSIONS and p.is_file()
    ]


def get_duration(file_path: Path) -> float | None:
    """Get the duration of a video file in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(file_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return float(result.stdout.strip())
    except (subprocess.CalledProcessError, ValueError):
        return None


def compress_video(
    input_path: Path,
    output_path: Path,
    quality_settings: dict,
    progress: Progress,
    dry_run: bool = False,
) -> bool:
    """Compress a video using NVENC HEVC encoder."""
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-stats",
        "-hwaccel",
        "cuda",
        "-i",
        str(input_path),
        "-c:v",
        "hevc_nvenc",
        "-preset",
        quality_settings["preset"],
        "-cq",
        quality_settings["cq"],
        "-c:a",
        "copy",
        str(output_path),
    ]

    if dry_run:
        console.print(f"[yellow]Dry run:[/yellow] {' '.join(cmd)}")
        return True

    # Create output directory only when actually compressing
    output_path.parent.mkdir(parents=True, exist_ok=True)

    task_id = progress.add_task(
        f"[cyan]Compressing {input_path.name}...", total=100, start=False
    )

    # Get duration for progress calculation
    duration = get_duration(input_path)
    if duration:
        progress.update(task_id, total=duration)
        progress.start_task(task_id)

    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            encoding="utf-8",
        )

        time_pattern = re.compile(r"time=(\d{2}):(\d{2}):(\d{2}\.\d{2})")

        while True:
            output = process.stderr.read(1024)
            if output == "" and process.poll() is not None:
                break

            if output:
                matches = time_pattern.findall(output)
                if matches and duration:
                    last_match = matches[-1]
                    hours, minutes, seconds = map(float, last_match)
                    current_time = hours * 3600 + minutes * 60 + seconds
                    progress.update(task_id, completed=current_time)

        if process.returncode != 0:
            stderr_output = process.stderr.read()
            raise subprocess.CalledProcessError(
                process.returncode, cmd, stderr=stderr_output
            )

        progress.update(task_id, visible=False)
        return True

    except subprocess.CalledProcessError as e:
        progress.update(task_id, visible=False)
        console.print(
            f"[red]Error compressing {input_path.name}:[/red] "
            f"{e.stderr if e.stderr else 'Unknown error'}"
        )
        _cleanup_empty_parent_dirs(output_path)
        return False

    except Exception as e:
        progress.update(task_id, visible=False)
        console.print(f"[red]Error processing {input_path.name}:[/red] {str(e)}")
        _cleanup_empty_parent_dirs(output_path)
        return False


def _cleanup_empty_parent_dirs(output_path: Path) -> None:
    """Remove empty parent directories up to the compressed folder."""
    try:
        parent = output_path.parent
        while parent.exists() and parent.name != "compressed":
            if not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent
            else:
                break
    except Exception:
        pass
