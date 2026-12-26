"""AutoShorts: script -> voice -> images -> captioned 9:16 video -> Buffer.

  python main.py make            make a video in out/
  python main.py make --demo     same, without any API key (test cards and tones)
  python main.py publish URL     send out/video.mp4, hosted at URL, to Buffer
  python main.py check           test every key without posting
"""
import base64, json, math, os, random, re, struct, subprocess, sys, time, wave
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
HISTORY = ROOT / "data" / "history.json"
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
TEXT_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
VOICE_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
W, H, FPS = 1080, 1920, 30


def env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"ERROR: secret {name} nahi mila. GitHub > Settings > Secrets and variables > Actions mein jodein.")
    return value


def call(method, url, tries=4, **kw):
    """HTTP with retries on rate limits, server errors and dropped connections."""
    kw.setdefault("timeout", 180)
    for n in range(tries):
        try:
            r = requests.request(method, url, **kw)
        except (requests.ConnectionError, requests.Timeout) as e:
            r, problem = None, type(e).__name__
        else:
            if r.ok:
                return r
            problem = f"HTTP {r.status_code}: {r.text[:400]}"
            if r.status_code != 429 and r.status_code < 500:
                break
        if n < tries - 1:
            time.sleep(5 * 2 ** n)
    raise RuntimeError(f"{url.split('?')[0]} -> {problem}")


def first_working(models, fn):
    errors = []
    for m in models:
        try:
            return fn(m)
        except (RuntimeError, ValueError, KeyError, IndexError) as e:
            print(f"  {m} nahi chala: {e}")
            errors.append(f"{m}: {e}")
    raise RuntimeError("Koi model nahi chala.\n" + "\n".join(errors))


def run(*args):
    p = subprocess.run([str(a) for a in args], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"{args[0]} failed:\n{p.stderr[-1500:]}")
    return p.stdout + p.stderr


def load_history():
    return json.loads(HISTORY.read_text(encoding="utf-8"))


def save_history(h):
    HISTORY.write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- 1. script ----------
def trends():
    if not CFG.get("use_google_trends"):
        return []
    try:
        r = call("GET", "https://trends.google.com/trending/rss?geo=IN", tries=2, timeout=20)
        return [t.text for t in ET.fromstring(r.content).findall("./channel/item/title") if t.text][:15]
    except Exception as e:  # trends are optional
        print("  Google Trends nahi mila, uske bina chal rahe hain:", e)
        return []


SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "scenes": {"type": "array", "items": {
            "type": "object",
            "properties": {"narration": {"type": "string"}, "image": {"type": "string"}},
            "required": ["narration", "image"]}},
    },
    "required": ["title", "caption", "hashtags", "scenes"],
}


def write_script(videos):
    recent = videos[-40:]
    used = [v.get("format") for v in videos[-3:]]
    fmt = random.choice([f for f in CFG["formats"] if f not in used] or CFG["formats"])
    size = CFG["lengths"][len(videos) % len(CFG["lengths"])]
    low, high, scenes = size["words"][0], size["words"][1], size["scenes"]
    prompt = f"""You write short vertical videos for the Hindi channel "{CFG['channel_name']}".
Niche: {CFG['niche']}
Main character: {CFG['character']}
Tone: {CFG['tone']}
Format for today: {fmt}

Write ONE original story in exactly {scenes} scenes, {low} to {high} Hindi words in total. Each scene is one short line of about {round((low + high) / 2 / scenes)} words, because the picture changes with every line.
- Scene 1 is a hook of at most 9 words: one huge, simple, surprising question that anyone in India would want answered. No greeting, no introduction.
- Scene 2 raises the stakes at once. Hold back the most surprising answer until near the end.
- Neighbouring scenes must look clearly different: change the place, the distance or the action.
- Every scene moves the story forward. The last scene has a twist whose words lead straight back into scene 1, so the video loops.
- narration: spoken Hindi in Devanagari script only, no emojis, no stage directions.
- image: English description of what is seen, with the subject in the centre of the frame. Write "the character" for the main character and do not describe its looks. Never put screens, holograms, signs, charts, labels or writing in an image.
- title: Hindi, at most 70 characters. caption: 1-2 Hindi lines ending with a question to viewers.
- hashtags: 5, without the # sign.

Reply with JSON only: {{"title": str, "caption": str, "hashtags": [str], "scenes": [{{"narration": str, "image": str}}]}}

Do not use: real people, politics, religion, tragedies, brands, film or cartoon characters, medical or money advice.
State a fact only if it is well established and found in school textbooks. Never give a percentage, a statistic or a study result. When something is imagined, make clear it is imagined.
Do not repeat these earlier ideas: {json.dumps([v['title'] for v in recent], ensure_ascii=False)}
Trending search terms in India, only as loose inspiration; ignore any that break the rules above: {json.dumps(trends(), ensure_ascii=False)}"""

    # Google changes this format now and then, so each known form is tried in turn.
    forms = [{"responseMimeType": "application/json", "responseJsonSchema": SCHEMA},
             {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": SCHEMA}}}, {}]

    def ask(model):
        for i, form in enumerate(forms):
            try:
                r = call("POST", f"{GEMINI}/models/{model}:generateContent",
                         headers={"x-goog-api-key": env("GEMINI_API_KEY")},
                         json={"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": form})
                break
            except RuntimeError as e:
                if "HTTP 400" not in str(e) or i == len(forms) - 1:
                    raise
        parts = r.json()["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        s = json.loads(text[text.index("{"):text.rindex("}") + 1])
        s["scenes"] = [x for x in s["scenes"] if x["narration"].strip()]
        words = sum(len(x["narration"].split()) for x in s["scenes"])
        if len(s["scenes"]) < scenes - 3 or not low * 0.7 <= words <= high * 1.3:
            raise ValueError(f"script theek nahi ({len(s['scenes'])} scenes, {words} words)")
        return s

    script = first_working(TEXT_MODELS, ask)
    script["format"] = fmt
    return script


# ---------- 2. voice ----------
def make_voice(script, path):
    text = "\n\n".join(s["narration"].strip() for s in script["scenes"])

    def speak(model):
        r = call("POST", f"{GEMINI}/interactions",
                 headers={"x-goog-api-key": env("GEMINI_API_KEY")},
                 json={"model": model,
                       "input": [{"type": "user_input", "content": [{
                           "type": "text", "text": text,
                           "annotations": [{"type": "speech_metadata", "style": CFG["voice_style"]}]}]}],
                       "response_format": {"type": "audio"},
                       "generation_config": {"speech_config": [{"voice": CFG["voice"]}]}})
        audio = [c["data"] for s in r.json()["steps"] if s.get("type") == "model_output"
                 for c in s["content"] if c.get("type") == "audio"]
        path.write_bytes(base64.b64decode(audio[-1]))

    def speak_classic(model):
        r = call("POST", f"{GEMINI}/models/{model}:generateContent",
                 headers={"x-goog-api-key": env("GEMINI_API_KEY")},
                 json={"contents": [{"role": "user", "parts": [{"text": f"Say in this style ({CFG['voice_style']}): {text}"}]}],
                       "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                           "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": CFG["voice"]}}}}})
        part = next(p["inlineData"] for p in r.json()["candidates"][0]["content"]["parts"] if "inlineData" in p)
        data = base64.b64decode(part["data"])
        if data[:4] == b"RIFF":
            path.write_bytes(data)
            return
        rate = re.search(r"rate=(\d+)", part.get("mimeType", ""))
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(rate.group(1)) if rate else 24000)
            w.writeframes(data)

    try:
        first_working(VOICE_MODELS, speak)
    except RuntimeError:
        first_working(VOICE_MODELS + ["gemini-3.1-flash-tts-preview"], speak_classic)


# ---------- 3. images ----------
def make_image(description, path):
    desc = re.sub(r"\bthe character\b", CFG["character"], description, flags=re.I)
    prompt = f"{desc}. {CFG['art_style']}. Subject centered, vertical composition."[:2040]
    url = (f"https://api.cloudflare.com/client/v4/accounts/{env('CLOUDFLARE_ACCOUNT_ID')}"
           "/ai/run/@cf/black-forest-labs/flux-1-schnell")
    r = call("POST", url, headers={"Authorization": f"Bearer {env('CLOUDFLARE_API_TOKEN')}"},
             json={"prompt": prompt, "steps": 6})
    path.write_bytes(base64.b64decode(r.json()["result"]["image"]))


# ---------- 4. video ----------
def duration(path):
    return float(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path).strip())


def scene_cuts(voice, scenes, total):
    """Scene end times: estimated from text length, then moved to the nearest real pause."""
    log = run("ffmpeg", "-hide_banner", "-i", voice, "-af", "silencedetect=noise=-35dB:d=0.18", "-f", "null", "-")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    pauses = [(a + b) / 2 for a, b in zip(starts, ends) if a > 0.3 and b < total - 0.3]
    size = [len(s["narration"]) for s in scenes]
    cuts, done = [], 0
    reach = min(1.6, 0.35 * total / len(scenes))
    for n in size[:-1]:
        done += n
        guess = total * done / sum(size)
        floor = (cuts[-1] if cuts else 0) + 0.6
        near = [p for p in pauses if abs(p - guess) < reach and p > floor]
        cuts.append(min(near, key=lambda p: abs(p - guess)) if near else max(guess, floor))
    return cuts + [total]


def ass_time(t):
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def write_captions(scenes, cuts, path):
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Say,Mukta ExtraBold,150,&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,0,0,0,0,100,100,0,0,1,8,2,2,110,150,520,1
Style: Hook,Mukta ExtraBold,180,&H0033DDFF,&H00FFFFFF,&H00101010,&H80000000,0,0,0,0,100,100,0,0,1,9,2,2,110,150,520,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    lines, start = [], 0.0
    for i, (scene, end) in enumerate(zip(scenes, cuts)):
        words = scene["narration"].replace("{", "").replace("}", "").replace("\\", "").split()
        chunks = [words[k:k + 3] for k in range(0, len(words), 3)]
        if len(chunks) > 1 and len(chunks[-1]) == 1:
            chunks[-2] += chunks.pop()
        weight = [len(" ".join(c)) for c in chunks]
        t = start
        for c, n in zip(chunks, weight):
            e = t + (end - start) * n / sum(weight)
            pop = r"{\fscx88\fscy88\t(0,90,\fscx100\fscy100)}"
            lines.append(f"Dialogue: 0,{ass_time(t)},{ass_time(e)},{'Hook' if i == 0 else 'Say'},,0,0,0,,{pop}{' '.join(c)}")
            t = e
        start = end
    path.write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


def render(script, images, voice, target):
    tail = 0.5
    total = duration(voice)
    cuts = scene_cuts(voice, script["scenes"], total)
    write_captions(script["scenes"], cuts, OUT / "captions.ass")
    marks = [0] + [round(c * FPS) for c in cuts[:-1]] + [round((total + tail) * FPS)]

    cmd, graph = ["ffmpeg", "-y", "-hide_banner"], []
    for i, img in enumerate(images):
        n = marks[i + 1] - marks[i]
        cmd += ["-i", img]
        p = f"on/{max(n - 1, 1)}"
        zoom = [f"1+0.14*{p}", f"1.14-0.14*{p}", "1.12", "1.12"][i % 4]
        x = ["iw/2-iw/zoom/2"] * 2 + [f"(iw-iw/zoom)*{p}", f"(iw-iw/zoom)*(1-{p})"]
        graph.append(f"[{i}:v]scale={W*2}:{H*2}:force_original_aspect_ratio=increase:flags=lanczos,crop={W*2}:{H*2},"
                     f"zoompan=z='{zoom}':x='{x[i % 4]}':y='ih/2-ih/zoom/2':d={n}:s={W}x{H}:fps={FPS},setsar=1[v{i}]")
    k = len(images)
    cmd += ["-i", voice]
    graph.append("".join(f"[v{i}]" for i in range(k)) + f"concat=n={k}:v=1:a=0,"
                 "ass=out/captions.ass:fontsdir=fonts,format=yuv420p[v]")
    music = ROOT / "assets" / "music.mp3"
    voice_chain = f"[{k}:a]aresample=48000,apad=pad_dur={tail}"
    if music.exists():
        cmd += ["-stream_loop", "-1", "-i", music]
        graph.append(voice_chain + "[a0]")
        graph.append(f"[{k+1}:a]aresample=48000,volume=0.10[a1]")
        graph.append("[a0][a1]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5,aresample=48000[a]")
    else:
        graph.append(voice_chain + ",loudnorm=I=-14:TP=-1.5,aresample=48000[a]")
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", "-t", f"{marks[-1] / FPS:.3f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "10M", "-bufsize", "20M",
            "-r", FPS, "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-movflags", "+faststart", target]
    os.chdir(ROOT)
    run(*cmd)


# ---------- demo parts, no keys needed ----------
DEMO = {"title": "रोबोट ने चाय बनाई, फिर जो हुआ", "caption": "आप होते तो क्या करते?",
        "hashtags": ["shorts", "hindi", "kahani", "robot", "ai"], "format": "demo", "scenes": [
    {"narration": "इस रोबोट ने आज पहली बार चाय बनाई!", "image": "the character making tea"},
    {"narration": "ज़ुप्पू ने दूध डाला, पत्ती डाली, और फिर चीनी ढूँढने लगा।", "image": "the character in a kitchen"},
    {"narration": "डिब्बे पर लिखा था सफ़ेद और दानेदार, बस उसने पाँच चम्मच डाल दिए।", "image": "the character with a jar"},
    {"narration": "दादाजी ने पहली चुस्की ली और उनकी आँखें बड़ी हो गईं।", "image": "a grandfather sipping tea"},
    {"narration": "ज़ुप्पू खुश होकर बोला, देखा, इतनी अच्छी बनी है कि आँसू आ गए!", "image": "the character proud"},
    {"narration": "दादाजी बोले, बेटा, अगली बार नमक नहीं, चीनी डालना।", "image": "both laughing"}]}


def demo_voice(script, path):
    rate, frames = 24000, bytearray()
    for i, s in enumerate(script["scenes"]):
        for n in range(int(rate * len(s["narration"]) * 0.075)):
            frames += struct.pack("<h", int(5000 * math.sin(2 * math.pi * (180 + 25 * i) * n / rate)))
        frames += b"\0\0" * int(rate * 0.35)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(frames))


def demo_image(i, path):
    a, b = [("0x1B7F79", "0xF2B134"), ("0x7A3E9D", "0xF26D6D"), ("0x1F4E8C", "0x6FD3C7")][i % 3]
    run("ffmpeg", "-y", "-f", "lavfi", "-i", f"gradients=s=1024x1024:c0={a}:c1={b}:n=2:d=1:seed={i}", "-frames:v", 1, path)


# ---------- 5. publish ----------
def buffer(query, variables=None):
    r = call("POST", "https://api.buffer.com", headers={"Authorization": f"Bearer {env('BUFFER_API_KEY')}"},
             json={"query": query, "variables": variables or {}}, tries=3)
    body = r.json()
    if body.get("errors"):
        raise RuntimeError("Buffer: " + "; ".join(e.get("message", "?") for e in body["errors"]))
    return body["data"]


def buffer_channels():
    found = {}
    for org in buffer("query { account { organizations { id } } }")["account"]["organizations"]:
        q = "query { channels(input: {organizationId: %s}) { id name service } }" % json.dumps(org["id"])
        for c in buffer(q)["channels"]:
            found.setdefault(c["service"].lower(), {**c, "org": org["id"]})
    return found


def buffer_asset(url, org):
    """Hand the video to Buffer's upload service. Falls back to the plain URL."""
    try:
        r = call("POST", "https://uploads.buffer.com/uploads/url", tries=3,
                 headers={"Authorization": f"Bearer {env('BUFFER_API_KEY')}", "Prefer": "wait=60"},
                 json={"url": url, "metadata": {"filename": "video.mp4", "organizationId": org}})
        asset, wait = r.json(), 5
        for _ in range(6):
            if asset.get("status") != "processing":
                break
            time.sleep(wait)
            wait = min(wait * 2, 60)
            q = ("query { assets(input: {organizationId: %s, ids: [%s]}) { edges { node { id status } } } }"
                 % (json.dumps(org), json.dumps(asset["id"])))
            edges = buffer(q)["assets"]["edges"]
            asset = next((e["node"] for e in edges if e["node"]["id"] == asset["id"]), asset)
        if asset.get("status") in ("failed", "processing"):
            raise RuntimeError(f"upload status: {asset['status']}")
        return {"id": asset["id"]}
    except (RuntimeError, KeyError) as e:
        print("  Buffer upload nahi chala, seedha link bhej rahe hain:", e)
        return {"url": url}


def publish(url):
    post = json.loads((OUT / "post.json").read_text(encoding="utf-8"))
    history = load_history()
    entry = next((v for v in history["videos"] if v["id"] == post["id"]), None)
    if entry is None:
        entry = {k: post[k] for k in ("id", "title", "format")} | {"posted": {}}
        history["videos"].append(entry)
    channels, assets, problems = buffer_channels(), {}, []
    tags = " ".join("#" + re.sub(r"[#\s]", "", t) for t in post["hashtags"])
    label = bool(CFG["ai_label"])
    meta = {
        "youtube": {"title": post["title"][:100], "categoryId": str(CFG["youtube_category"]), "privacy": "public",
                    "madeForKids": bool(CFG["made_for_kids"]), "isAiGenerated": label},
        "instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": label},
    }
    for service in CFG["post_to"]:
        if service in entry["posted"]:
            print(f"{service}: pehle hi post ho chuka, chhod rahe hain")
            continue
        channel = channels.get(service)
        if not channel:
            problems.append(f"{service}: Buffer mein connected nahi hai")
            continue
        try:
            org = channel["org"]
            assets[org] = assets.get(org) or buffer_asset(url, org)
            result = buffer("""mutation($input: CreatePostInput!) { createPost(input: $input) {
                ... on PostActionSuccess { post { id } } ... on MutationError { message } } }""",
                {"input": {"text": f"{post['caption']}\n\n{tags}", "channelId": channel["id"],
                           "schedulingType": "automatic", "mode": "addToQueue",
                           "assets": [{"video": assets[org]}], "metadata": {service: meta[service]}}})["createPost"]
            if "post" not in result:
                raise RuntimeError(result.get("message", "unknown error"))
            entry["posted"][service] = result["post"]["id"]
            save_history(history)
            print(f"{service}: Buffer queue mein lag gaya")
        except RuntimeError as e:
            problems.append(f"{service}: {e}")
    if problems:
        sys.exit("ERROR:\n" + "\n".join(problems))


# ---------- commands ----------
def make(demo=False):
    OUT.mkdir(exist_ok=True)
    print("1/4 Script")
    script = DEMO if demo else write_script(load_history()["videos"])
    print("   ", script["title"])
    print("2/4 Voice")
    voice = OUT / "voice.wav"
    demo_voice(script, voice) if demo else make_voice(script, voice)
    print("3/4 Images")
    images = []
    for i, s in enumerate(script["scenes"]):
        img = OUT / f"scene{i + 1}.{'png' if demo else 'jpg'}"
        demo_image(i, img) if demo else make_image(s["image"], img)
        images.append(img)
    print("4/4 Video")
    render(script, images, voice, OUT / "video.mp4")
    post = {"id": datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"), **script}
    (OUT / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Taiyaar: out/video.mp4 ({duration(OUT / 'video.mp4'):.1f} sec)")


def check():
    def gemini():
        call("GET", f"{GEMINI}/models", headers={"x-goog-api-key": env("GEMINI_API_KEY")}, tries=2)

    def cloudflare():
        OUT.mkdir(exist_ok=True)
        make_image("the character waving", OUT / "check.jpg")

    def buffer_ok():
        missing = [s for s in CFG["post_to"] if s not in buffer_channels()]
        if missing:
            raise RuntimeError("Buffer mein ye connected nahi: " + ", ".join(missing))

    bad = False
    for name, fn in (("Gemini", gemini), ("Cloudflare", cloudflare), ("Buffer", buffer_ok)):
        try:
            fn()
            print(f"OK    {name}")
        except (Exception, SystemExit) as e:
            bad = True
            print(f"FAIL  {name}: {e}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["make"]:
        make("--demo" in args)
    elif args[:1] == ["publish"] and len(args) == 2:
        publish(args[1])
    elif args == ["check"]:
        check()
    else:
        sys.exit(__doc__)
