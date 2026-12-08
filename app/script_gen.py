# language: Python, file: script_gen.py, target: Termux / GitHub Actions
import os, json, random, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "scripts"
OUT.mkdir(parents=True, exist_ok=True)

NICHES = ["vlog", "educational", "horror_story", "tech"]
TOPICS = {
    "vlog": ["a day in my life", "my morning routine", "why I quit my job", "the habit that changed my life"],
    "educational": ["how the brain works", "why the sky is blue", "history of money", "how habits are formed"],
    "horror_story": ["the hotel room 404", "the voice in the walls", "last train home", "the mirror that blinked"],
    "tech": ["how VPNs work", "the real cost of AI", "why your phone slows down", "how passwords get hacked"],
}


def fallback(niche, topic):
    return {
        "niche": niche,
        "topic": topic,
        "title": f"{topic.title()} | {niche.replace('_', ' ').title()} Shorts",
        "hook": f"Stop scrolling - {topic} is not what you think.",
        "body": f"Here is the truth about {topic}. Most people get this wrong. " * 3,
        "cta": "Follow for more.",
        "desc": f"{topic} explained in under a minute. #shorts #{niche}",
    }


def gemini(niche, topic):
    key = os.environ.get("GEMINI_KEY", "").strip()
    if not key:
        return None
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
    prompt = (
        f"Write a 45-55 second YouTube Shorts script about '{topic}' in the niche '{niche}'. "
        "Return ONLY JSON with keys: title, hook (1 line), body (4-6 short sentences), cta (1 line), desc (with hashtags). "
        "No markdown, no code fences."
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        txt = data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as e:
        print(f"[warn] gemini failed: {e}", file=sys.stderr)
        return None
    txt = txt.strip().strip("`")
    if txt.startswith("json"):
        txt = txt[4:].strip()
    try:
        d = json.loads(txt)
    except Exception as e:
        print(f"[warn] gemini json parse failed: {e}", file=sys.stderr)
        return None
    d.setdefault("niche", niche)
    d.setdefault("topic", topic)
    d.setdefault("desc", f"{topic} #shorts #{niche}")
    d.setdefault("cta", "Follow for more.")
    return d


def gen_script(niche):
    topic = random.choice(TOPICS[niche])
    return gemini(niche, topic) or fallback(niche, topic)


if __name__ == "__main__":
    niche = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in NICHES else random.choice(NICHES)
    data = gen_script(niche)
    p = OUT / f"{niche}_{abs(hash(data['title'])) % 99999}.json"
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    print(p)
