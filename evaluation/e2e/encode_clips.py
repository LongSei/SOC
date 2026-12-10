"""Đổi video webm của từng clip e2e thành ``SNN-<slug>.mp4`` và trích khung hình để xem kiểm.

Chạy trong CI sau ``evaluation.e2e.clips`` (cần ffmpeg/ffprobe trên runner):

    python -m evaluation.e2e.encode_clips --run-dir artifacts/clips/run-1 --out-dir artifacts/clips/run-1/clips

Clip có nhiều đoạn (S10) được ghép theo thứ tự tên file. Ghi ``clips.json``: tên file, thời lượng,
số đoạn, số khung trích, kết quả bất biến lấy từ ``run.json``.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


def duration_s(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return round(float(out), 1)


def encode(parts: list, target: Path) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for part in parts:
        cmd += ["-i", str(part)]
    if len(parts) == 1:
        cmd += ["-map", "0:v"]
    else:
        streams = "".join(f"[{i}:v]" for i in range(len(parts)))
        cmd += ["-filter_complex", f"{streams}concat=n={len(parts)}:v=1:a=0[v]", "-map", "[v]"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-an", str(target)]
    subprocess.run(cmd, check=True)


def frames(video: Path, out_dir: Path, every_s: int) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf", f"fps=1/{every_s},scale=960:-2",
                    str(out_dir / f"{video.stem}-%03d.png")], check=True)
    return len(list(out_dir.glob(f"{video.stem}-*.png")))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--frame-every", type=int, default=6)
    args = parser.parse_args()
    run = json.loads((args.run_dir / "run.json").read_text(encoding="utf-8"))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    index = []
    for sc in run["scenarios"]:
        parts = sorted((args.run_dir / sc["id"]).glob("video-*.webm"))
        entry = {"id": sc["id"], "slug": sc.get("slug"), "title": sc["title"], "parts": len(parts),
                 "invariants_passed": sc["invariants_passed"], "invariants_total": sc["invariants_total"],
                 "error": sc["error"], "commit": run["commit"], "ci_run": run.get("ci_run")}
        if parts:
            name = f"S{int(sc['id'][1:]):02d}-{sc.get('slug')}.mp4"
            target = args.out_dir / name
            encode(parts, target)
            entry.update(file=name, duration_s=duration_s(target),
                         frames=frames(target, args.out_dir / "frames", args.frame_every))
        index.append(entry)
        print(json.dumps(entry, ensure_ascii=False))
    (args.out_dir / "clips.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
