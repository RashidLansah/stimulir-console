#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import time


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stimulir local desktop transcription runner")
    parser.add_argument("--audio-path", required=True, help="Path to captured audio input")
    parser.add_argument("--cache-root", required=True, help="Model cache directory")
    parser.add_argument("--model", default="tiny.en", help="Whisper model size")
    parser.add_argument("--language", default="en", help="Expected spoken language")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    started_at = time.time()

    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # pragma: no cover
        print(
            json.dumps(
                {
                    "success": False,
                    "error": f"Unable to import faster-whisper: {exc}",
                }
            )
        )
        return 1

    if not os.path.exists(args.audio_path):
        print(json.dumps({"success": False, "error": "Audio path does not exist"}))
        return 1

    try:
        model = WhisperModel(
            args.model,
            device="cpu",
            compute_type="int8",
            download_root=args.cache_root,
        )
        segments, info = model.transcribe(
            args.audio_path,
            language=args.language or None,
            vad_filter=True,
            beam_size=1,
            best_of=1,
            condition_on_previous_text=False,
            temperature=0.0,
        )
        transcript = " ".join((segment.text or "").strip() for segment in segments).strip()
        print(
            json.dumps(
                {
                    "success": True,
                    "text": transcript,
                    "language": getattr(info, "language", None),
                    "elapsedSeconds": round(time.time() - started_at, 3),
                }
            )
        )
        return 0
    except Exception as exc:
        print(
            json.dumps(
                {
                    "success": False,
                    "error": str(exc),
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
