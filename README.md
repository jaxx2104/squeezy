# Squeezy

A simple and efficient video compression tool using FFmpeg and NVENC.

## Features

- **NVENC Support**: Utilizes NVIDIA GPU for fast hardware-accelerated compression.
- **Granular Progress**: Displays detailed progress bars for each file.
- **Smart Defaults**: Optimized for good quality/size balance.
- **Safety**: Does not overwrite original files.

## Usage

```bash
python compressor.py [directory_or_file]
```

## Requirements

- Python 3.x
- FFmpeg with NVENC support
- NVIDIA GPU
