from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestDevinMediaMcp(unittest.TestCase):
    def test_stdio_mcp_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "sample.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=duration=2:size=320x240:rate=10",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=2",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(mp4),
                ],
                check=True,
            )

            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "inspect_media", "arguments": {"path": str(mp4)}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "extract_keyframes", "arguments": {"path": str(mp4), "max_frames": 3, "max_width": 320}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "extract_audio_summary", "arguments": {"path": str(mp4)}},
                },
            ]
            proc = subprocess.run(
                [sys.executable, "-m", "devin_media_mcp.server"],
                cwd=str(ROOT),
                input="\n".join(json.dumps(r) for r in requests) + "\n",
                capture_output=True,
                text=True,
                check=True,
            )
            responses = [json.loads(line) for line in proc.stdout.strip().splitlines()]
            by_id = {r["id"]: r for r in responses}

            self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "devin-media-mcp")
            self.assertEqual(len(by_id[2]["result"]["tools"]), 3)

            meta = json.loads(by_id[3]["result"]["content"][0]["text"])
            self.assertAlmostEqual(meta["duration_sec"], 2.0, delta=0.4)
            self.assertEqual(len(meta["streams"]), 2)

            frame_blocks = [b for b in by_id[4]["result"]["content"] if b["type"] == "image"]
            self.assertGreaterEqual(len(frame_blocks), 1)
            self.assertEqual(frame_blocks[0]["mimeType"], "image/jpeg")

            audio = json.loads(by_id[5]["result"]["content"][0]["text"])
            self.assertTrue(audio["has_audio"])
            self.assertGreater(audio["wav_bytes"], 1000)


if __name__ == "__main__":
    unittest.main()
