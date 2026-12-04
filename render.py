import asyncio, base64, os, random, subprocess, requests, edge_tts

ROW = os.environ["ROW_ID"]
CAT = os.environ["CATEGORY"]
TEXT = base64.b64decode(os.environ["TTS_TEXT_B64"]).decode("utf-8")
KEY = os.environ.get("PIXABAY_API_KEY", "")
VOICE = "hi-IN-MadhurNeural"
QUERY = {
    "AI & Technology": "technology", "Money & Business": "business",
    "History & Mystery": "ancient", "Interesting Facts": "nature",
    "Motivation": "sunrise", "Science & Space": "galaxy",
}.get(CAT, "abstract")
os.makedirs("out", exist_ok=True)


async def tts():
    sub = edge_tts.SubMaker()
    c = edge_tts.Communicate(TEXT, VOICE)
    with open("out/voice.mp3", "wb") as f:
        async for ch in c.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                sub.feed(ch)
    return sub


sub = asyncio.run(tts())
try:
    srt = sub.get_srt()
except Exception:
    srt = ""
open("out/subs.srt", "w", encoding="utf-8").write(srt)

dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", "out/voice.mp3"]))

# Pixabay stock videos (free key). Falls back to an animated background.
urls, total = [], 0
if KEY:
    try:
        r = requests.get("https://pixabay.com/api/videos/", params={
            "key": KEY, "q": QUERY, "per_page": 20, "safesearch": "true"}, timeout=30).json()
        hits = r.get("hits", [])
        random.shuffle(hits)
        for h in hits:
            v = h.get("videos", {})
            pick = v.get("medium") or v.get("small") or v.get("large")
            if not pick or not pick.get("url"):
                continue
            urls.append(pick["url"])
            total += h.get("duration", 5)
            if total >= dur + 2:
                break
    except Exception as e:
        print("Pixabay failed:", e)

clips = []
for i, u in enumerate(urls):
    try:
        p = f"out/c{i}.mp4"
        open(p, "wb").write(requests.get(u, timeout=120).content)
        n = f"out/n{i}.mp4"
        subprocess.check_call(["ffmpeg", "-y", "-i", p, "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30", "-an", "-t", "6", n])
        clips.append(n)
    except Exception as e:
        print("clip failed:", e)

if clips:
    open("out/list.txt", "w").write("".join(f"file 'n{i}.mp4'\n" for i in range(len(clips))))
    subprocess.check_call(["ffmpeg", "-y", "-stream_loop", "-1", "-f", "concat", "-safe", "0", "-i", "out/list.txt", "-t", str(dur), "-c", "copy", "out/bg.mp4"])
else:
    print("No stock clips, using animated background")
    subprocess.check_call(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x2a3a8c:s=1080x1920:r=30:d={dur}", "-vf", "hue=h=t*0.4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "out/bg.mp4"])

# optional free music: put royalty-free tracks in ./music/*.mp3
music = [f"music/{m}" for m in os.listdir("music")] if os.path.isdir("music") else []
style = "FontName=Noto Sans Devanagari,FontSize=14,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Alignment=2,MarginV=300"
vf = f"subtitles=out/subs.srt:force_style='{style}'" if srt.strip() else "null"
cmd = ["ffmpeg", "-y", "-i", "out/bg.mp4", "-i", "out/voice.mp3"]
if music:
    cmd += ["-stream_loop", "-1", "-i", random.choice(music), "-filter_complex", f"[0:v]{vf}[v];[2:a]volume=0.12[m];[1:a][m]amix=inputs=2:duration=first[a]", "-map", "[v]", "-map", "[a]"]
else:
    cmd += ["-filter_complex", f"[0:v]{vf}[v]", "-map", "[v]", "-map", "1:a"]
cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "out/short.mp4"]
subprocess.check_call(cmd)

