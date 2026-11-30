"""
Trim and EBU R128 loudness-normalize all raw tracks from audio_raw/ into audio/<pool>/.
Edit tracks.json anytime to adjust start_sec / end_sec / target_lufs and re-run this script.
"""
from __future__ import annotations

import concurrent.futures
import glob
import json
import os
import subprocess
import sys

import imageio_ffmpeg


def process_one(item: dict, base_dir: str, ffmpeg: str, target_lufs: float) -> str:
    raw_dir = os.path.join(base_dir, "audio_raw")
    matches = glob.glob(os.path.join(raw_dir, item["id"] + ".*"))
    if not matches:
        return f"[MISSING] {item['id']}"

    src = matches[0]
    out_dir = os.path.join(base_dir, "audio", item["pool"])
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, item["out_name"])

    start_sec = float(item.get("start_sec", 0.0))
    end_sec = item.get("end_sec")
    dur = (float(end_sec) - start_sec) if end_sec is not None else None

    # Clean edge fades + single-pass dynamic EBU R128 loudness normalization
    af_parts = [f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11"]
    af_parts.append("afade=t=in:st=0:d=0.06")
    if dur and dur > 1.0:
        af_parts.append(f"afade=t=out:st={max(0.0, dur - 0.5):.2f}:d=0.5")

    cmd = [ffmpeg, "-y", "-v", "error", "-ss", f"{start_sec:.3f}", "-i", src]
    if dur and dur > 0:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += [
        "-af", ",".join(af_parts),
        "-ac", "2",
        "-ar", "44100",
        "-b:a", "192k",
        dst,
    ]
    subprocess.run(cmd, check=True)
    size_mb = os.path.getsize(dst) / (1024 * 1024)
    return f"[OK] {item['pool']}/{item['out_name']} ({size_mb:.1f} MB) | start={start_sec}s"


def main() -> int:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg_path = os.path.join(base_dir, "tracks.json")
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    target_lufs = float(cfg.get("target_lufs", -14.0))
    tracks = cfg["tracks"]

    # Remove old prototype demo wav if present
    old_demo = os.path.join(base_dir, "audio", "s_bp_demo.wav")
    if os.path.isfile(old_demo):
        os.remove(old_demo)

    print(f"Processing {len(tracks)} tracks -> EBU R128 target {target_lufs} LUFS...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(process_one, t, base_dir, ffmpeg, target_lufs) for t in tracks]
        for fut in concurrent.futures.as_completed(futs):
            print(fut.result())
    print("All audio tracks prepared.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
