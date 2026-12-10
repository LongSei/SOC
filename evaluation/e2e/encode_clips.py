"""Đổi video webm của từng clip e2e thành ``SNN-<slug>.mp4`` và trích khung hình để xem kiểm.

Chạy trong CI sau ``evaluation.e2e.clips`` (cần ffmpeg/ffprobe trên runner):

    python -m evaluation.e2e.encode_clips --run-dir artifacts/clips/run-1 --out-dir artifacts/clips/run-1/clips

Clip có nhiều đoạn (S10) được ghép theo thứ tự tên file. Clip có ``timeline.json`` (S12) được cắt theo mốc tốc độ:
đoạn chờ phát nhanh ``xK`` bằng ``setpts``, thêm một dải chữ dưới khung hình ghi tốc độ của đoạn (``Tốc độ thật (x1)``
hoặc ``TUA NHANH xK: ...``) và nhãn brief stub. Ghi ``clips.json``: tên file, thời lượng, số đoạn, số khung trích,
kết quả bất biến lấy từ ``run.json``.

``--max-mb N``: clip lớn hơn N MB (10^6 byte) được mã hóa lại hai lượt với bitrate tính từ thời lượng để vừa N MB
(chừa 4%). Nếu bitrate thấp hơn ``MIN_KBPS_FULL`` thì thu về rộng 1280 px để chữ trên UI vẫn đọc được.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

MIN_KBPS_FULL = 150   # dưới mức này thì thu về 1280 px (khung gốc 1440 px + dải chữ)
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
    # Video gốc dài (hàng chục phút): không dùng một filtergraph trim nhiều nhánh (ffmpeg giữ khung hình của
    # mọi nhánh trong RAM). Đổi một lần sang mp4 nhiều keyframe, rồi mã hóa từng đoạn và ghép bằng concat demuxer.
    base = work / "base.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(part), "-vf", "fps=25", "-c:v", "libx264",
                    "-preset", "ultrafast", "-crf", "18", "-g", "25", "-pix_fmt", "yuv420p", "-an", str(base)], check=True)
    pieces = []
    for i, (start, end, speed, label) in enumerate(segments):
        if end is not None and (end - start) / speed < 0.08:
            continue
        vf = f"setpts=(PTS-STARTPTS)/{speed},fps=25,pad=iw:ih+{BAR}:0:0:color=0x0f172a"
        if font:
            text = work / f"speed-{i:03d}.txt"
            text.write_text(f"TUA NHANH x{speed}: {label}" if speed > 1 else "Tốc độ thật (x1)", encoding="utf-8")
            color = "0xd97706" if speed > 1 else "0x334155"
            common = f"fontfile={font}:expansion=none:fontcolor=white:fontsize=22:box=1:boxborderw=8:y=h-{BAR - 10}"
            vf += (f",drawtext={common}:textfile={badge.as_posix()}:boxcolor=0x1e3a8a:x=14"
                   f",drawtext={common}:textfile={text.as_posix()}:boxcolor={color}:x=w-tw-14")
        piece = work / f"seg-{i:03d}.mp4"
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.3f}"]
        if end is not None:
            cmd += ["-t", f"{end - start:.3f}"]
        cmd += ["-i", str(base), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                "-pix_fmt", "yuv420p", "-r", "25", "-an", str(piece)]
        subprocess.run(cmd, check=True)
        if piece.is_file() and piece.stat().st_size > 0:
            pieces.append(piece)
    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{x.resolve().as_posix()}'\n" for x in pieces), encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
                    "-movflags", "+faststart", str(target)], check=True)
    for x in [base, *pieces]:
        x.unlink(missing_ok=True)
    real = sum(((e if e is not None else start) - start) for start, e, _, _ in segments)
    return {"segments": len(segments), "pieces": len(pieces), "font": bool(font),
            "speeds": sorted({sp for _, _, sp, _ in segments}),
            "fast_segments": [{"from_s": round(a, 1), "to_s": None if b is None else round(b, 1), "speed": sp, "label": lb}
                              for a, b, sp, lb in segments if sp > 1],
            "source_seconds_before_last_mark": round(real, 1)}


def fit_size(target: Path, max_bytes: int, work: Path) -> Optional[Dict[str, Any]]:
    """Mã hóa lại hai lượt nếu ``target`` lớn hơn ``max_bytes``; trả thông số đã dùng (None nếu không cần)."""
    before = target.stat().st_size
    if before <= max_bytes:
        return None
    work.mkdir(parents=True, exist_ok=True)
    src = work / f"{target.stem}-src.mp4"
    target.replace(src)
    dur = max(1.0, duration_s(src))
    kbps = int(max_bytes * 8 * 0.96 / dur / 1000)
    info: Dict[str, Any] = {"bytes_before": before, "duration_s": dur, "attempts": []}
    for _ in range(3):
        scale = kbps < MIN_KBPS_FULL
        vf = ["-vf", "scale=1280:-2:flags=lanczos"] if scale else []
        log = (work / "pass").as_posix()
        common = ["-c:v", "libx264", "-preset", "slow", "-b:v", f"{kbps}k", "-pix_fmt", "yuv420p", "-r", "25",
                  "-passlogfile", log, "-an"]
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), *vf, *common, "-pass", "1", "-f", "mp4",
                        os.devnull], check=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), *vf, *common, "-pass", "2",
                        "-movflags", "+faststart", str(target)], check=True)
        size = target.stat().st_size
        info["attempts"].append({"kbps": kbps, "scaled_1280": scale, "bytes": size})
        if size <= max_bytes:
            break
        kbps = int(kbps * max_bytes / size * 0.95)
    for x in work.glob("pass*"):
        x.unlink(missing_ok=True)
    src.unlink(missing_ok=True)
    info["bytes_after"] = target.stat().st_size
    return info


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
    parser.add_argument("--max-mb", type=float, default=0.0, help="giới hạn kích thước mỗi mp4 (MB); 0 = không giới hạn")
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
            if args.max_mb > 0:
                fitted = fit_size(target, int(args.max_mb * 1_000_000), args.out_dir / f"_fit-{sc['id']}")
                if fitted:
                    entry["size_fit"] = fitted
            entry.update(bytes=target.stat().st_size, file=name, duration_s=duration_s(target),
                         frames=frames(target, args.out_dir / "frames", args.frame_every))
        index.append(entry)
        print(json.dumps(entry, ensure_ascii=False))
    (args.out_dir / "clips.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
