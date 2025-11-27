import argparse
import json
import os
import subprocess
import sys
import concurrent.futures
import re
import time
from pathlib import Path
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn, TimeRemainingColumn, FileSizeColumn, TotalFileSizeColumn

console = Console()


def load_config():
    config_path = Path(__file__).parent / 'config.json'
    defaults = {
        "video_extensions": ['.mp4', '.mkv', '.avi', '.ts', '.mov', '.flv', '.wmv', '.m4v'],
        "quality_presets": {
            'balanced': {'preset': 'p4', 'cq': '28'},
            'high': {'preset': 'p7', 'cq': '20'},
            'fast': {'preset': 'p2', 'cq': '30'}
        },
        "default_directory": '/mnt/d/Test/JAV/Sorted',
        "default_workers": 3,
        "max_processed_files": 0,
        "min_file_size_mb": 0
    }
    
    if config_path.exists():
        try:
            with open(config_path, 'r') as f:
                config = json.load(f)
                # Merge with defaults to ensure all keys exist
                for key, value in defaults.items():
                    if key not in config:
                        config[key] = value
                return config
        except Exception as e:
            console.print(f"[yellow]Warning: Could not load config.json ({e}). Using defaults.[/yellow]")
            return defaults
    else:
        return defaults

CONFIG = load_config()
VIDEO_EXTENSIONS = set(CONFIG['video_extensions'])
QUALITY_PRESETS = CONFIG['quality_presets']
HISTORY_FILE = Path(__file__).parent / 'history.json'

def load_history():
    if HISTORY_FILE.exists():
        try:
            with open(HISTORY_FILE, 'r') as f:
                data = json.load(f)
                # Migrate old format (dict) to new format (list)
                if isinstance(data, dict):
                    return list(data.keys())
                return data
        except Exception:
            return []
    return []

def save_history(history):
    try:
        with open(HISTORY_FILE, 'w') as f:
            json.dump(history, f, indent=2)
    except Exception as e:
        console.print(f"[yellow]Warning: Could not save history ({e})[/yellow]")

def format_size(size_bytes):
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size_bytes < 1024.0:
            return f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.2f} PB"

def get_video_files(directory):
    return [
        p for p in Path(directory).rglob('*')
        if p.suffix.lower() in VIDEO_EXTENSIONS and p.is_file()
    ]

def get_duration(file_path):
    """Get the duration of a video file in seconds using ffprobe."""
    cmd = [
        'ffprobe',
        '-v', 'error',
        '-show_entries', 'format=duration',
        '-of', 'default=noprint_wrappers=1:nokey=1',
        str(file_path)
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return float(result.stdout.strip())
    except (subprocess.CalledProcessError, ValueError):
        return None

def compress_video(input_path, output_path, quality_settings, progress, dry_run=False):
    # FFmpeg command for NVENC HEVC compression
    # -c:v hevc_nvenc: Use NVIDIA HEVC encoder
    # -c:a copy: Copy audio stream without re-encoding
    cmd = [
        'ffmpeg',
        '-y', # Overwrite output file
        '-hide_banner',
        '-loglevel', 'error',
        '-stats', # Enable progress stats
        '-hwaccel', 'cuda',
        '-i', str(input_path),
        '-c:v', 'hevc_nvenc',
        '-preset', quality_settings['preset'],
        '-cq', quality_settings['cq'],
        '-c:a', 'copy',
        str(output_path)
    ]

    if dry_run:
        console.print(f"[yellow]Dry run:[/yellow] {' '.join(cmd)}")
        return True

    # Create output directory only when actually compressing (not during dry-run)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    task_id = progress.add_task(f"[cyan]Compressing {input_path.name}...", total=100, start=False)
    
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
            encoding='utf-8'
        )

        # Regex to extract time from ffmpeg output
        # time=00:00:00.00
        time_pattern = re.compile(r'time=(\d{2}):(\d{2}):(\d{2}\.\d{2})')

        while True:
            # Read stderr line by line (ffmpeg writes stats to stderr)
            # We read char by char to handle \r updates from ffmpeg
            output = process.stderr.read(1024)
            if output == '' and process.poll() is not None:
                break
            
            if output:
                # Find the last occurrence of time=...
                matches = time_pattern.findall(output)
                if matches and duration:
                    last_match = matches[-1]
                    hours, minutes, seconds = map(float, last_match)
                    current_time = hours * 3600 + minutes * 60 + seconds
                    progress.update(task_id, completed=current_time)

        if process.returncode != 0:
             # Read any remaining stderr
            stderr_output = process.stderr.read()
            raise subprocess.CalledProcessError(process.returncode, cmd, stderr=stderr_output)

        progress.update(task_id, visible=False)
        return True
    except subprocess.CalledProcessError as e:
        progress.update(task_id, visible=False)
        console.print(f"[red]Error compressing {input_path.name}:[/red] {e.stderr if e.stderr else 'Unknown error'}")
        # Clean up empty output directory if created
        _cleanup_empty_parent_dirs(output_path)
        return False
    except Exception as e:
        progress.update(task_id, visible=False)
        console.print(f"[red]Error processing {input_path.name}:[/red] {str(e)}")
        # Clean up empty output directory if created
        _cleanup_empty_parent_dirs(output_path)
        return False


def _cleanup_empty_parent_dirs(output_path):
    """Remove empty parent directories up to the compressed folder."""
    try:
        parent = output_path.parent
        while parent.exists() and parent.name != 'compressed':
            if not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent
            else:
                break
    except Exception:
        pass  # Ignore cleanup errors

def main():
    parser = argparse.ArgumentParser(description="Compress videos using NVENC")
    parser.add_argument('directory', nargs='?', default=CONFIG['default_directory'], help=f"Directory to scan for videos (default: {CONFIG['default_directory']})")
    parser.add_argument('--output', '-o', help="Output directory (default: create 'compressed' folder inside source)")
    parser.add_argument('--quality', choices=['balanced', 'high', 'fast'], default='balanced', help="Compression quality (default: balanced)")
    parser.add_argument('--workers', type=int, default=CONFIG['default_workers'], help=f"Number of parallel workers (default: {CONFIG['default_workers']})")
    parser.add_argument('--limit', type=int, default=CONFIG.get('max_processed_files', 0), help="Maximum number of files to process (0 for no limit)")
    parser.add_argument('--min-size', type=float, default=CONFIG.get('min_file_size_mb', 0), help="Minimum file size in MB to process (0 for no limit)")
    parser.add_argument('--dry-run', action='store_true', help="Show commands without executing")
    
    args = parser.parse_args()
    
    source_dir = Path(args.directory)
    if not source_dir.exists():
        console.print(f"[red]Error:[/red] Directory '{source_dir}' does not exist.")
        sys.exit(1)

    videos = sorted(get_video_files(source_dir))
    if not videos:
        console.print(f"[yellow]No video files found in {source_dir}[/yellow]")
        sys.exit(0)

    console.print(f"[green]Found {len(videos)} video files in {source_dir}[/green]")

    # Apply limit if set
    # Load history first to filter out already processed files
    history = load_history()
    
    videos_to_process = []
    skipped_count = 0
    too_small_count = 0
    min_size_bytes = args.min_size * 1024 * 1024  # Convert MB to bytes

    for video in videos:
        video_path = str(video.resolve())

        # Check file size (skip if below minimum)
        if min_size_bytes > 0 and video.stat().st_size < min_size_bytes:
            too_small_count += 1
            continue

        # Check if output exists (fast check)
        # Calculate relative path to maintain structure
        relative_path = video.relative_to(source_dir)
        if args.output:
            output_base_check = Path(args.output)
        else:
            output_base_check = source_dir / 'compressed'
        output_path_check = output_base_check / relative_path

        if output_path_check.exists():
             skipped_count += 1
             continue

        # Check if already processed
        if video_path in history:
            skipped_count += 1
            continue

        videos_to_process.append(video)
        
        # If we have enough files to process, stop collecting
        if args.limit > 0 and len(videos_to_process) >= args.limit:
            break
            
    if too_small_count > 0:
        console.print(f"[yellow]Skipped {too_small_count} files (below {args.min_size:.0f} MB minimum size)[/yellow]")
    if skipped_count > 0:
        console.print(f"[yellow]Skipped {skipped_count} files (already processed or output exists)[/yellow]")

    if not videos_to_process:
        console.print(f"[green]All files processed! (or limit reached with no new files)[/green]")
        sys.exit(0)

    console.print(f"[cyan]Quality mode: {args.quality} (preset: {QUALITY_PRESETS[args.quality]['preset']}, cq: {QUALITY_PRESETS[args.quality]['cq']})[/cyan]")
    console.print(f"[cyan]Processing {len(videos_to_process)} files...[/cyan]")

    # Determine output directory
    if args.output:
        output_base = Path(args.output)
    else:
        output_base = source_dir / 'compressed'
    
    if not args.dry_run:
        output_base.mkdir(parents=True, exist_ok=True)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeRemainingColumn(),
        console=console
    ) as progress:
        overall_task = progress.add_task("[cyan]Overall Progress", total=len(videos_to_process))
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            future_to_video = {}
            
            for video in videos_to_process:
                # Calculate relative path to maintain structure
                relative_path = video.relative_to(source_dir)
                output_path = output_base / relative_path

                # Submit task (directory creation is handled inside compress_video)
                future = executor.submit(compress_video, video, output_path, QUALITY_PRESETS[args.quality], progress, dry_run=args.dry_run)
                future_to_video[future] = (video, output_path)

            for future in concurrent.futures.as_completed(future_to_video):
                video, output_path = future_to_video[future]
                try:
                    success = future.result()
                    if success:
                        if not args.dry_run:
                            # Calculate savings
                            original_size = video.stat().st_size
                            new_size = output_path.stat().st_size
                            savings = (original_size - new_size) / original_size * 100
                            
                            original_str = format_size(original_size)
                            new_str = format_size(new_size)
                            
                            console.print(f"[green]Compressed {video.name}: {original_str} -> {new_str} ({savings:.1f}% saved)[/green]")

                            # Update history
                            history.append(str(video.resolve()))
                            save_history(history)
                except Exception as e:
                    console.print(f"[red]Error processing {video.name}: {e}[/red]")
                
                progress.advance(overall_task)

if __name__ == "__main__":
    main()
