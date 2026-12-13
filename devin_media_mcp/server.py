from __future__ import annotations

import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "devin-media-mcp", "version": "0.1.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "inspect_media",
        "description": "Inspect a local audio or video file with ffprobe and return duration, streams, resolution, fps, and codecs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or relative path to the local media file."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "extract_keyframes",
        "description": "Extract sampled JPEG keyframes from a local video file (.mp4, .webm, .mov, .mkv) and return them as MCP image blocks so multimodal models can inspect recordings.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the local video file."},
                "max_frames": {"type": "integer", "minimum": 1, "maximum": 16, "default": 6},
                "max_width": {"type": "integer", "minimum": 160, "maximum": 1920, "default": 1024},
            },
            "required": ["path"],
        },
    },
    {
        "name": "extract_audio_summary",
        "description": "Extract a 16kHz mono WAV track from an audio/video file, detect speech/silence intervals, and optionally transcribe via DEVIN_MEDIA_TRANSCRIBE_CMD (e.g. whisper).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the local audio or video file."},
                "output_wav": {"type": "string", "description": "Optional path to save the extracted 16kHz mono WAV."},
            },
            "required": ["path"],
        },
    },
]


def _require_bin(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"Required binary '{name}' not found on PATH. Install ffmpeg.")
    return found


def _resolve_media(path_str: str) -> Path:
    p = Path(path_str).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Media file not found: {p}")
    return p


def inspect_media(path_str: str) -> dict[str, Any]:
    ffprobe = _require_bin("ffprobe")
    p = _resolve_media(path_str)
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)],
        capture_output=True,
        text=True,
        check=True,
    )
    raw = json.loads(proc.stdout)
    fmt = raw.get("format", {})
    streams = []
    for s in raw.get("streams", []):
        streams.append(
            {
                "index": s.get("index"),
                "codec_type": s.get("codec_type"),
                "codec_name": s.get("codec_name"),
                "width": s.get("width"),
                "height": s.get("height"),
                "r_frame_rate": s.get("r_frame_rate"),
                "sample_rate": s.get("sample_rate"),
                "channels": s.get("channels"),
            }
        )
    return {
        "path": str(p),
        "size_bytes": p.stat().st_size,
        "format_name": fmt.get("format_name"),
        "duration_sec": float(fmt["duration"]) if fmt.get("duration") else None,
        "bit_rate": int(fmt["bit_rate"]) if fmt.get("bit_rate") else None,
        "streams": streams,
    }


def extract_keyframes(path_str: str, max_frames: int = 6, max_width: int = 1024) -> list[dict[str, Any]]:
    ffmpeg = _require_bin("ffmpeg")
    meta = inspect_media(path_str)
    duration = meta.get("duration_sec") or 0.0
    max_frames = max(1, min(int(max_frames), 16))
    max_width = max(160, min(int(max_width), 1920))

    fps = max_frames / duration if duration > 0 else 1.0
    vf = f"fps={fps:.4f},scale='min({max_width},iw)':-2"

    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": json.dumps(
                {
                    "path": meta["path"],
                    "duration_sec": duration,
                    "requested_max_frames": max_frames,
                    "max_width": max_width,
                }
            ),
        }
    ]
    with tempfile.TemporaryDirectory(prefix="devin-media-frames-") as td:
        pattern = str(Path(td) / "frame_%03d.jpg")
        subprocess.run(
            [ffmpeg, "-v", "error", "-i", meta["path"], "-vf", vf, "-frames:v", str(max_frames), "-q:v", "4", pattern],
            capture_output=True,
            text=True,
            check=True,
        )
        frames = sorted(Path(td).glob("frame_*.jpg"))
        for idx, fp in enumerate(frames):
            b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
            ts = round((idx / max(1, len(frames))) * duration, 2) if duration else 0.0
            content.append({"type": "text", "text": f"Frame {idx + 1}/{len(frames)} (~{ts}s)"})
            content.append({"type": "image", "data": b64, "mimeType": "image/jpeg"})
    return content


def extract_audio_summary(path_str: str, output_wav: str | None = None) -> dict[str, Any]:
    ffmpeg = _require_bin("ffmpeg")
    meta = inspect_media(path_str)
    has_audio = any(s.get("codec_type") == "audio" for s in meta["streams"])
    if not has_audio:
        return {"path": meta["path"], "has_audio": False, "silences": [], "transcript": None}

    cleanup_dir = None
    if output_wav:
        wav_path = Path(output_wav).expanduser().resolve()
        wav_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        cleanup_dir = tempfile.TemporaryDirectory(prefix="devin-media-audio-")
        wav_path = Path(cleanup_dir.name) / "audio.wav"

    try:
        subprocess.run(
            [ffmpeg, "-v", "error", "-y", "-i", meta["path"], "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        sil = subprocess.run(
            [ffmpeg, "-i", str(wav_path), "-af", "silencedetect=noise=-35dB:d=0.5", "-f", "null", "-"],
            capture_output=True,
            text=True,
        )
        starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", sil.stderr)]
        ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", sil.stderr)]
        silences = [
            {"start_sec": s, "end_sec": ends[i] if i < len(ends) else meta.get("duration_sec")}
            for i, s in enumerate(starts)
        ]

        transcript = None
        cmd_tpl = os.environ.get("DEVIN_MEDIA_TRANSCRIBE_CMD")
        if cmd_tpl:
            cmd = [arg.replace("{wav}", str(wav_path)) for arg in shlex.split(cmd_tpl)]
            if "{wav}" not in cmd_tpl:
                cmd.append(str(wav_path))
            tr = subprocess.run(cmd, capture_output=True, text=True)
            if tr.returncode == 0:
                transcript = tr.stdout.strip()

        return {
            "path": meta["path"],
            "has_audio": True,
            "duration_sec": meta.get("duration_sec"),
            "wav_path": str(wav_path) if output_wav else None,
            "wav_bytes": wav_path.stat().st_size,
            "silences": silences,
            "transcript": transcript,
        }
    finally:
        if cleanup_dir is not None:
            cleanup_dir.cleanup()


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "inspect_media":
                data = inspect_media(args["path"])
                content = [{"type": "text", "text": json.dumps(data, indent=2)}]
            elif name == "extract_keyframes":
                content = extract_keyframes(
                    args["path"],
                    max_frames=args.get("max_frames", 6),
                    max_width=args.get("max_width", 1024),
                )
            elif name == "extract_audio_summary":
                data = extract_audio_summary(args["path"], output_wav=args.get("output_wav"))
                content = [{"type": "text", "text": json.dumps(data, indent=2)}]
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": content, "isError": False}}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True},
            }

    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        else:
            resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
