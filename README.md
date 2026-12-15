# devin-media-mcp

Local MCP server and Devin Marketplace plugin for inspecting local audio and video files in multimodal Devin CLI sessions (addresses [CognitionAI/devin-cli#90](https://github.com/CognitionAI/devin-cli/issues/90)).

`devin-cli`'s built-in `read` tool rejects `.mp4`/`.wav` files as non-UTF-8 and `devin acp` advertises `audio: false`. `devin-media-mcp` bridges that gap today using `ffmpeg`/`ffprobe` and native MCP `image` content blocks.

## Tools

- `inspect_media(path)` — returns `ffprobe` metadata (duration, format, video resolution/fps, audio channels/sample rate).
- `extract_keyframes(path, max_frames=6, max_width=1024)` — samples JPEG keyframes from `.mp4`/`.webm`/`.mov`/`.mkv` and returns them as MCP `image` blocks.
- `extract_audio_summary(path, output_wav=None)` — extracts 16kHz mono WAV, detects silence/speech segments, and optionally runs `DEVIN_MEDIA_TRANSCRIBE_CMD` (e.g. `whisper {wav}`).

## Install

Requires `ffmpeg` and `ffprobe` on `PATH` and Python 3.10+ (zero third-party Python dependencies).

```bash
pip install -e .
```

## Use as a Devin plugin

This repository includes `.devin-plugin/plugin.json` and can be installed directly as a local/GitHub Devin plugin or wrapped in `CognitionAI/devin-marketplace` via `requiredPlugins` pinned to a commit SHA.

## Documentation

- [Wiki](https://github.com/sumoward/devin-media-mcp/wiki) — project notes and AI lessons learned. In-repo seed pages are under [`wiki/`](wiki/Home.md) until published to the GitHub wiki.
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)
- Licence: MIT — see [`LICENSE`](LICENSE).
