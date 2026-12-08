# language: Python, file: make_video.py, target: Termux / GitHub Actions
import json, sys, asyncio, subprocess, tempfile, textwrap, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FONTS = [
    "/system/fonts/Roboto-Bold.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/system/fonts/NotoSans-Bold.ttf",
    "/system/fonts/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    str(Path.home() / "usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
]


def pick_font():
    for f in FONTS:
        if Path(f).exists():
            return f
    raise SystemExit("No usable TTF font found. Install a font or set FONT_FILE.")


def duration(path):
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", str(path)]
        )
        return float(out.strip())
    except Exception:
        return 60.0


async def _tts(text, out, voice):
    import edge_tts
    c = edge_tts.Communicate(text, voice)
    await c.save(str(out))


def tts(text, out, voice):
    asyncio.run(_tts(text, out, voice))


def build(script_json):
    data = json.loads(Path(script_json).read_text())
    tag = Path(script_json).stem
    (ROOT / "audio").mkdir(exist_ok=True)
    (ROOT / "video").mkdir(exist_ok=True)
    audio = ROOT / "audio" / f"{tag}.mp3"
    final = ROOT / "video" / f"{tag}.mp4"

    full_text = f"{data['hook']} {data['body']} {data['cta']}"
    voice = data.get("voice") or "en-US-AriaNeural"
    tts(full_text, audio, voice)

    font = pick_font()
    lines = textwrap.wrap(data.get("title", data.get("topic", "Shorts")), width=20)[:7]
    tmp = Path(tempfile.mkdtemp())
    filters = []
    y = 560
    for i, line in enumerate(lines):
        lf = tmp / f"l{i}.txt"
        lf.write_text(line, encoding="utf-8")
        filters.append(
            f"drawtext=fontfile='{font}':textfile='{lf}':fontcolor=white:fontsize=76:x=(w-text_w)/2:y={y}"
        )
        y += 104

    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "color=c=0x0A0A14:s=1080x1920:r=24",
        "-i", str(audio),
        "-vf", ",".join(filters) if filters else "null",
        "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p", "-preset", "veryfast",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", str(final),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    shutil.rmtree(tmp, ignore_errors=True)

    meta = {
        "video": str(final),
        "title": data.get("title", "Shorts")[:95],
        "desc": data.get("desc", ""),
        "tags": [data.get("niche", "shorts"), "shorts"],
        "niche": data.get("niche", ""),
    }
    meta_path = ROOT / "video" / f"{tag}.json"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(meta_path)


if __name__ == "__main__":
    build(sys.argv[1])
