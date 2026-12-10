"""Đổi video webm của từng clip e2e thành ``SNN-<slug>.mp4`` và trích khung hình để xem kiểm.

Chạy trong CI sau ``evaluation.e2e.clips`` (cần ffmpeg/ffprobe trên runner):

    python -m evaluation.e2e.encode_clips --run-dir artifacts/clips/run-1 --out-dir artifacts/clips/run-1/clips

Clip có nhiều đoạn (S10) được ghép theo thứ tự tên file. Clip có ``timeline.json`` (S12) được cắt theo mốc tốc độ:
đoạn chờ phát nhanh ``xK`` bằng ``setpts``, thêm một dải chữ dưới khung hình ghi tốc độ của đoạn (``Tốc độ thật (x1)``
hoặc ``TUA NHANH xK: ...``) và nhãn brief stub. Ghi ``clips.json``: tên file, thời lượng, số đoạn, số khung trích,
kết quả bất biến lấy từ ``run.json``.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
BAR = 48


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


def font_file() -> Optional[str]:
    for candidate in FONTS:
        if Path(candidate).is_file():
            return candidate
    try:
        found = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans:bold"], capture_output=True, text=True,
                               check=True).stdout.strip()
        return found or None
    except (OSError, subprocess.CalledProcessError):
        return None


def encode_timeline(part: Path, timeline: Dict[str, Any], target: Path, work: Path) -> Dict[str, Any]:
    """Cắt video theo mốc tốc độ, phát nhanh đoạn chờ, ghi tốc độ và nhãn lên dải chữ dưới khung hình."""
    work.mkdir(parents=True, exist_ok=True)
    marks = timeline["marks"]
    segments = []
    for i, mark in enumerate(marks):
        end = marks[i + 1]["t"] if i + 1 < len(marks) else None
        if end is not None and end - mark["t"] < 0.05:
            continue
        segments.append((float(mark["t"]), None if end is None else float(end), int(mark["speed"]), mark.get("label", "")))
    font = font_file()
    badge = work / "badge.txt"
    badge.write_text(timeline.get("badge", ""), encoding="utf-8")
    chains = []
    for i, (start, end, speed, label) in enumerate(segments):
        trim = f"trim=start={start:.3f}" + ("" if end is None else f":end={end:.3f}")
        chain = f"[0:v]{trim},setpts=(PTS-STARTPTS)/{speed},fps=25,pad=iw:ih+{BAR}:0:0:color=0x0f172a"
        if font:
            text = work / f"speed-{i:03d}.txt"
            text.write_text(f"TUA NHANH x{speed}: {label}" if speed > 1 else "Tốc độ thật (x1)", encoding="utf-8")
            color = "0xd97706" if speed > 1 else "0x334155"
            common = f"fontfile={font}:expansion=none:fontcolor=white:fontsize=22:box=1:boxborderw=8:y=h-{BAR - 10}"
            chain += (f",drawtext={common}:textfile={badge.as_posix()}:boxcolor=0x1e3a8a:x=14"
                      f",drawtext={common}:textfile={text.as_posix()}:boxcolor={color}:x=w-tw-14")
        chains.append(chain + f"[s{i}]")
    chains.append("".join(f"[s{i}]" for i in range(len(segments))) + f"concat=n={len(segments)}:v=1:a=0[v]")
    script = work / "filter.txt"
    script.write_text(";\n".join(chains), encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(part), "-filter_complex_script", str(script),
                    "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", "-an", str(target)], check=True)
    real = sum(((e if e is not None else start) - start) for start, e, _, _ in segments)
    return {"segments": len(segments), "font": bool(font),
            "speeds": sorted({sp for _, _, sp, _ in segments}),
            "fast_segments": [{"from_s": round(a, 1), "to_s": None if b is None else round(b, 1), "speed": sp, "label": lb}
                              for a, b, sp, lb in segments if sp > 1],
            "source_seconds_before_last_mark": round(real, 1)}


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
            timeline = args.run_dir / sc["id"] / "timeline.json"
            if timeline.is_file() and len(parts) == 1:
                entry["timeline"] = encode_timeline(parts[0], json.loads(timeline.read_text(encoding="utf-8")), target,
                                                    args.out_dir / f"_timeline-{sc['id']}")
            else:
                encode(parts, target)
            entry.update(file=name, duration_s=duration_s(target),
                         frames=frames(target, args.out_dir / "frames", args.frame_every))
        index.append(entry)
        print(json.dumps(entry, ensure_ascii=False))
    (args.out_dir / "clips.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
