# video-digest

A Claude Code skill: give it a video link (YouTube, Instagram, TikTok, X, Vimeo, Loom) or file and it
downloads the video, grabs still frames, transcribes the audio with Whisper, and builds a single
timeline (`digest.md`) so Claude can "watch" it. It can also turn what the video teaches into a new skill.

```
/video-digest https://www.instagram.com/reel/...  summarize this and pull out the prompt on screen
```

## Requirements

- `pip install -U yt-dlp faster-whisper`
- ffmpeg: `brew install ffmpeg` (mac) · `sudo apt-get install -y ffmpeg` (linux) · `winget install ffmpeg` (windows)

## Install (all projects)

**As a plugin** (works on your computer and in cloud sessions), inside Claude Code:

```
/plugin marketplace add christybohlen-realtor/video-digest
/plugin install video-digest@video-digest
```

**Or copy the skill** into your user skills folder:

```
git clone https://github.com/christybohlen-realtor/video-digest
cp -r video-digest/skills/video-digest ~/.claude/skills/
```

## Options

`--frames N` / `--every SECS` · `--model tiny|base|small|medium|large-v3` · `--lang en` ·
`--no-transcribe` · `--cookies-from-browser chrome` (Instagram/TikTok/private posts) · `--out DIR`
