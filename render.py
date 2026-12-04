import asyncio
import base64
import os
import random
import re
import subprocess
import requests
import edge_tts

ROW = os.environ["ROW_ID"]
CAT = os.environ["CATEGORY"]
TITLE = os.environ.get("TITLE", "")
TEXT = base64.b64decode(os.environ["TTS_TEXT_B64"]).decode("utf-8")
KEY = os.environ.get("PIXABAY_API_KEY", "")

VOICE = "hi-IN-MadhurNeural"

CATEGORY_QUERY = {
    "AI & Technology": "technology artificial intelligence",
    "Money & Business": "finance business",
    "History & Mystery": "ancient history ruins",
    "Interesting Facts": "nature science",
    "Motivation": "success inspiration",
    "Science & Space": "space science galaxy",
}

os.makedirs("out", exist_ok=True)


def run(cmd):
    subprocess.check_call(cmd)


def timestamp(seconds):
    ms = int(seconds * 1000)
    h = ms // 3600000
    m = (ms % 3600000) // 60000
    s = (ms % 60000) // 1000
    ms = ms % 1000
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def make_fallback_srt(text, duration):
    words = text.split()

    if not words:
        return ""

    chunks = [
        " ".join(words[i:i + 6])
        for i in range(0, len(words), 6)
    ]

    total_chars = sum(len(c) for c in chunks)
    current = 0
    output = []

    for i, chunk in enumerate(chunks):
        start = duration * current / total_chars
        current += len(chunk)
        end = duration * current / total_chars

        if i == len(chunks) - 1:
            end = duration

        output.append(
            f"{i+1}\n"
            f"{timestamp(start)} --> {timestamp(end)}\n"
            f"{chunk}\n"
        )

    return "\n".join(output)


async def create_voice():
    sub = edge_tts.SubMaker()

    communicate = edge_tts.Communicate(
        TEXT,
        VOICE,
        rate="+0%",
        pitch="+0Hz",
        volume="+0%"
    )

    with open("out/voice.mp3", "wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])

            elif chunk["type"] == "WordBoundary":
                sub.feed(chunk)

    try:
        return sub.get_srt()
    except Exception:
        return ""


srt = asyncio.run(create_voice())

duration = float(
    subprocess.check_output([
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1",
        "out/voice.mp3"
    ])
)

if not srt.strip():
    print("Using fallback subtitles")
    srt = make_fallback_srt(TEXT, duration)

with open("out/subs.srt", "w", encoding="utf-8") as f:
    f.write(srt)


# Pixabay topic-based search

def get_search_query():
    title_words = re.sub(
        r"[^a-zA-Z0-9 ]",
        " ",
        TITLE
    ).strip()

    if title_words:
        return " ".join(title_words.split()[:6])

    return CATEGORY_QUERY.get(CAT, "cinematic background")


def search_pixabay(query):
    if not KEY:
        return []

    try:
        response = requests.get(
            "https://pixabay.com/api/videos/",
            params={
                "key": KEY,
                "q": query,
                "per_page": 20,
                "safesearch": "true"
            },
            timeout=30
        )

        response.raise_for_status()
        return response.json().get("hits", [])

    except Exception as e:
        print("Pixabay search failed:", e)
        return []


hits = search_pixabay(get_search_query())

if not hits:
    fallback_query = CATEGORY_QUERY.get(CAT, "cinematic background")
    hits = search_pixabay(fallback_query)

random.shuffle(hits)


# Download and process clips

clips = []
total_duration = 0

for hit in hits:
    videos = hit.get("videos", {})

    video = (
        videos.get("medium")
        or videos.get("small")
        or videos.get("large")
    )

    if not video or not video.get("url"):
        continue

    try:
        index = len(clips)

        raw = f"out/raw{index}.mp4"
        processed = f"out/clip{index}.mp4"

        response = requests.get(
            video["url"],
            timeout=120
        )

        response.raise_for_status()

        with open(raw, "wb") as f:
            f.write(response.content)

        clip_duration = min(
            float(hit.get("duration", 6)),
            6
        )

        run([
            "ffmpeg", "-y",
            "-i", raw,
            "-vf",
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,fps=30",
            "-an",
            "-t", str(clip_duration),
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            processed
        ])

        clips.append(processed)
        total_duration += clip_duration

        if total_duration >= duration + 2:
            break

    except Exception as e:
        print("Clip processing failed:", e)


# Join video clips

if clips:
    with open("out/list.txt", "w") as f:
        for clip in clips:
            f.write(f"file '{os.path.abspath(clip)}'\n")

    run([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", "out/list.txt",
        "-t", str(duration),
        "-an",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-pix_fmt", "yuv420p",
        "out/bg.mp4"
    ])

else:
    print("No stock clips found. Using animated background.")

    run([
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i",
        f"color=c=0x182848:s=1080x1920:r=30:d={duration}",
        "-vf", "hue=h=t*0.4",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "out/bg.mp4"
    ])


# Subtitle styling

style = (
    "FontName=Noto Sans,"
    "FontSize=18,"
    "Bold=1,"
    "PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,"
    "BorderStyle=1,"
    "Outline=3,"
    "Shadow=1,"
    "Alignment=2,"
    "MarginV=300"
)

subtitle_filter = (
    f"subtitles=out/subs.srt:force_style='{style}'"
)


# Optional background music

music = (
    [
        f"music/{m}"
        for m in os.listdir("music")
        if m.lower().endswith((".mp3", ".wav"))
    ]
    if os.path.isdir("music")
    else []
)


# Final rendering

cmd = [
    "ffmpeg", "-y",
    "-i", "out/bg.mp4",
    "-i", "out/voice.mp3"
]

if music:
    selected_music = random.choice(music)

    cmd += [
        "-stream_loop", "-1",
        "-i", selected_music,
        "-filter_complex",
        f"[0:v]{subtitle_filter}[v];"
        "[2:a]volume=0.10[m];"
        "[1:a][m]amix=inputs=2:duration=first[a]",
        "-map", "[v]",
        "-map", "[a]"
    ]

else:
    cmd += [
        "-vf", subtitle_filter,
        "-map", "0:v",
        "-map", "1:a"
    ]

cmd += [
    "-t", str(duration),
    "-c:v", "libx264",
    "-preset", "medium",
    "-pix_fmt", "yuv420p",
    "-c:a", "aac",
    "-b:a", "192k",
    "-movflags", "+faststart",
    "out/short.mp4"
]

run(cmd)

print("Video rendering completed successfully!")
