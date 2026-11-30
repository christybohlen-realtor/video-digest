#!/usr/bin/env python3
"""video_digest.py - download a video, grab frames, transcribe the audio.

Usage:
  video_digest.py <url-or-local-file> [--out DIR] [--frames N | --every SECS]
                  [--model tiny|base|small|medium|large-v3] [--lang en]
                  [--no-transcribe] [--cookies-from-browser chrome]

Output (in DIR, default ./video-digest/<slug>/):
  video.mp4         the downloaded video
  frames/*.jpg      stills named by timestamp (f_0001_00m05s.jpg)
  transcript.txt    timestamped transcript
  transcript.srt    subtitles
  digest.md         frames + transcript interleaved on one timeline (read this first)
  meta.json         title, uploader, duration, source url
"""
import argparse, json, os, re, shutil, subprocess, sys
from pathlib import Path


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw)


def check_deps(need_whisper):
    missing = []
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        missing.append("ffmpeg  (mac: brew install ffmpeg | linux: apt-get install ffmpeg | win: winget install ffmpeg)")
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        if not shutil.which("yt-dlp"):
            missing.append("yt-dlp  (pip install -U yt-dlp)")
    if need_whisper:
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            try:
                import whisper  # noqa: F401
            except ImportError:
                missing.append("faster-whisper  (pip install -U faster-whisper)")
    if missing:
        die("missing dependencies:\n  - " + "\n  - ".join(missing))


def slugify(s):
    s = re.sub(r"[^\w\s-]", "", s).strip().lower()
    return re.sub(r"[\s_-]+", "-", s)[:60] or "video"


def ts(sec, srt=False):
    sec = max(0.0, sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if srt:
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"
    return f"{int(h)}:{int(m):02d}:{int(s):02d}" if h else f"{int(m):02d}:{int(s):02d}"


def download(src, out, cookies_browser):
    """Return (video_path, meta dict)."""
    if Path(src).exists():
        dst = out / ("video" + Path(src).suffix)
        shutil.copy(src, dst)
        return dst, {"title": Path(src).stem, "source": str(Path(src).resolve())}
    opts = {
        "outtmpl": str(out / "video.%(ext)s"),
        "format": "bv*[height<=720]+ba/b[height<=720]/bv*+ba/b",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    if cookies_browser:
        opts["cookiesfrombrowser"] = (cookies_browser,)
    try:
        import yt_dlp
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(src, download=True)
    except ImportError:
        cmd = ["yt-dlp", "-q", "--no-playlist", "-f", opts["format"],
               "--merge-output-format", "mp4", "-o", opts["outtmpl"],
               "--print-json", src]
        if cookies_browser:
            cmd[1:1] = ["--cookies-from-browser", cookies_browser]
        info = json.loads(run(cmd).stdout.strip().splitlines()[-1])
    except Exception as e:  # yt_dlp.utils.DownloadError etc.
        die(f"download failed: {e}\nTip: Instagram/TikTok/private posts often need "
            "--cookies-from-browser chrome (or safari/firefox/edge).")
    vids = sorted(out.glob("video.*"), key=lambda p: p.stat().st_size, reverse=True)
    if not vids:
        die("download produced no file")
    meta = {k: info.get(k) for k in ("title", "uploader", "upload_date", "duration",
                                     "description", "webpage_url", "view_count", "like_count")}
    meta["source"] = src
    return vids[0], meta


def duration_of(video):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(video)]).stdout.strip()
    return float(out)


def grab_frames(video, out, dur, n=None, every=None, width=1024):
    fdir = out / "frames"
    fdir.mkdir(exist_ok=True)
    if every:
        times = [t for t in frange(min(every / 2, dur / 2), dur, every)]
    else:
        n = n or max(6, min(24, round(dur / 5)))   # ~1 frame per 5s, 6..24
        step = dur / n
        times = [step * (i + 0.5) for i in range(n)]
    frames = []
    for i, t in enumerate(times, 1):
        name = f"f_{i:04d}_{int(t // 60):02d}m{int(t % 60):02d}s.jpg"
        p = fdir / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video),
                        "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2",
                        "-q:v", "3", str(p)], check=False)
        if p.exists():
            frames.append((t, p))
    return frames


def frange(a, b, step):
    while a < b:
        yield a
        a += step


def transcribe(video, out, model_name, lang):
    wav = out / "audio.wav"
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vn",
                        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], capture_output=True, text=True)
    if r.returncode != 0 or not wav.exists() or wav.stat().st_size < 1000:
        print("note: video has no audio track; skipping transcript", file=sys.stderr)
        return []
    segs = []
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel(model_name, device="auto", compute_type="int8")
        import wave, numpy as np  # feed raw samples: avoids PyAV version issues
        with wave.open(str(wav)) as w:
            audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
        it, info = model.transcribe(audio, language=lang, vad_filter=True)
        segs = [(s.start, s.end, s.text.strip()) for s in it]
        print(f"language: {info.language} ({info.language_probability:.0%})", file=sys.stderr)
    except ImportError:
        import whisper
        res = whisper.load_model(model_name).transcribe(str(wav), language=lang)
        segs = [(s["start"], s["end"], s["text"].strip()) for s in res["segments"]]
    wav.unlink(missing_ok=True)
    (out / "transcript.txt").write_text(
        "\n".join(f"[{ts(a)}] {t}" for a, _, t in segs) + "\n")
    (out / "transcript.srt").write_text("\n".join(
        f"{i}\n{ts(a, True)} --> {ts(b, True)}\n{t}\n" for i, (a, b, t) in enumerate(segs, 1)))
    return segs


def write_digest(out, meta, dur, frames, segs):
    events = [(t, 0, f"![frame @ {ts(t)}](frames/{p.name})  \n*frame @ {ts(t)}* — `{p}`")
              for t, p in frames]
    events += [(a, 1, f"**[{ts(a)}]** {t}") for a, _, t in segs]
    events.sort(key=lambda e: (e[0], e[1]))
    lines = [f"# {meta.get('title') or 'Video'}", ""]
    for k in ("uploader", "webpage_url", "upload_date"):
        if meta.get(k):
            lines.append(f"- **{k}:** {meta[k]}")
    lines += [f"- **duration:** {ts(dur)}", f"- **frames:** {len(frames)}",
              f"- **transcript segments:** {len(segs)}", ""]
    if meta.get("description"):
        lines += ["## Caption / description", "", meta["description"].strip(), ""]
    lines += ["## Timeline", ""] + [e[2] + "\n" for e in events]
    if segs:
        lines += ["## Full transcript", "", " ".join(t for _, _, t in segs), ""]
    (out / "digest.md").write_text("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", help="video URL (YouTube, Instagram, TikTok, X, Vimeo, ...) or local file")
    ap.add_argument("--out", help="output directory")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--frames", type=int, help="number of evenly spaced frames")
    g.add_argument("--every", type=float, help="grab a frame every N seconds")
    ap.add_argument("--model", default="base", help="whisper model (tiny/base/small/medium/large-v3)")
    ap.add_argument("--lang", default=None, help="force language code, e.g. en")
    ap.add_argument("--no-transcribe", action="store_true")
    ap.add_argument("--cookies-from-browser", dest="cookies", help="chrome/safari/firefox/edge")
    a = ap.parse_args()

    check_deps(not a.no_transcribe)
    tmp = Path(a.out) if a.out else Path.cwd() / "video-digest" / "_incoming"
    tmp.mkdir(parents=True, exist_ok=True)

    print("downloading...", file=sys.stderr)
    video, meta = download(a.src, tmp, a.cookies)
    out = tmp
    if not a.out:  # rename to a readable slug
        out = tmp.parent / slugify(meta.get("title") or "video")
        if out.exists():
            shutil.rmtree(out)
        tmp.rename(out)
        video = out / video.name

    dur = duration_of(video)
    meta["duration"] = meta.get("duration") or dur
    print(f"grabbing frames from {ts(dur)} of video...", file=sys.stderr)
    frames = grab_frames(video, out, dur, a.frames, a.every)
    segs = []
    if not a.no_transcribe:
        print(f"transcribing with whisper '{a.model}'...", file=sys.stderr)
        segs = transcribe(video, out, a.model, a.lang)
    (out / "meta.json").write_text(json.dumps(meta, indent=2, default=str))
    write_digest(out, meta, dur, frames, segs)

    print(json.dumps({"dir": str(out.resolve()), "digest": str((out / "digest.md").resolve()),
                      "video": str(video.resolve()), "frames": len(frames),
                      "transcript_segments": len(segs), "duration_sec": round(dur, 1),
                      "title": meta.get("title")}, indent=2))


if __name__ == "__main__":
    main()
