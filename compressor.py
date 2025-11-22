import argparse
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

VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.avi', '.ts', '.mov', '.flv', '.wmv', '.m4v'}

QUALITY_PRESETS = {
    'balanced': {'preset': 'p4', 'cq': '28'},
    'high': {'preset': 'p7', 'cq': '20'},
    'fast': {'preset': 'p2', 'cq': '30'}
}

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
        return False
    except Exception as e:
        progress.update(task_id, visible=False)
        console.print(f"[red]Error processing {input_path.name}:[/red] {str(e)}")
        return False

def main():
    parser = argparse.ArgumentParser(description="Compress videos using NVENC")
    parser.add_argument('directory', nargs='?', default='/mnt/d/Test/JAV/Sorted', help="Directory to scan for videos")
    parser.add_argument('--output', '-o', help="Output directory (default: create 'compressed' folder inside source)")
    parser.add_argument('--quality', choices=['balanced', 'high', 'fast'], default='balanced', help="Compression quality (default: balanced)")
    parser.add_argument('--workers', type=int, default=3, help="Number of parallel workers (default: 3)")
    parser.add_argument('--dry-run', action='store_true', help="Show commands without executing")
    
    args = parser.parse_args()
    
    source_dir = Path(args.directory)
    if not source_dir.exists():
        console.print(f"[red]Error:[/red] Directory '{source_dir}' does not exist.")
        sys.exit(1)

    videos = get_video_files(source_dir)
    if not videos:
        console.print(f"[yellow]No video files found in {source_dir}[/yellow]")
        sys.exit(0)

    console.print(f"[green]Found {len(videos)} video files in {source_dir}[/green]")
    console.print(f"[cyan]Quality mode: {args.quality} (preset: {QUALITY_PRESETS[args.quality]['preset']}, cq: {QUALITY_PRESETS[args.quality]['cq']})[/cyan]")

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
        overall_task = progress.add_task("[cyan]Overall Progress", total=len(videos))
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            future_to_video = {}
            
            for video in videos:
                # Calculate relative path to maintain structure
                relative_path = video.relative_to(source_dir)
                output_path = output_base / relative_path
                
                # Ensure output directory exists
                output_path.parent.mkdir(parents=True, exist_ok=True)
                
                if output_path.exists() and not args.dry_run:
                        console.print(f"[yellow]Skipping {video.name} (Output exists)[/yellow]")
                        progress.advance(overall_task)
                        continue

                # Submit task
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
                except Exception as e:
                    console.print(f"[red]Error processing {video.name}: {e}[/red]")
                
                progress.advance(overall_task)

if __name__ == "__main__":
    main()
