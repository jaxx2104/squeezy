# Squeezy

A simple and efficient video compression tool using FFmpeg and NVENC.

## Features

- **NVENC Support**: Utilizes NVIDIA GPU for fast hardware-accelerated compression
- **Parallel Processing**: Compress multiple videos simultaneously
- **Granular Progress**: Displays detailed progress bars for each file
- **Smart Defaults**: Optimized for good quality/size balance
- **History Tracking**: Skips already processed files
- **Safety**: Does not overwrite original files

## Usage

```bash
python -m squeezy [directory] [options]
```

### Options

| Option | Description |
|--------|-------------|
| `--output, -o` | Output directory (default: `compressed/` inside source) |
| `--quality` | Compression quality: `balanced`, `high`, `fast` (default: `balanced`) |
| `--workers` | Number of parallel workers (default: 3) |
| `--limit` | Maximum number of files to process |
| `--min-size` | Minimum file size in MB to process |
| `--dry-run` | Show commands without executing |

### Examples

```bash
# Compress all videos in a directory
python -m squeezy /path/to/videos

# High quality compression with custom output
python -m squeezy /path/to/videos -o /path/to/output --quality high

# Process only files larger than 100MB
python -m squeezy /path/to/videos --min-size 100

# Dry run to preview commands
python -m squeezy /path/to/videos --dry-run
```

## Configuration

Copy `config.example.json` to `config.json` to customize defaults:

```json
{
  "default_directory": "/path/to/videos",
  "default_workers": 3,
  "video_extensions": [".mp4", ".mkv", ".avi", ".ts", ".mov"],
  "quality_presets": {
    "balanced": {"preset": "p4", "cq": "28"},
    "high": {"preset": "p7", "cq": "20"},
    "fast": {"preset": "p2", "cq": "30"}
  }
}
```

## Requirements

- Python 3.10+
- FFmpeg with NVENC support
- NVIDIA GPU with CUDA
