import os
import sys
import time
import random
import datetime
import textwrap
import traceback

import requests
from groq import Groq
from PIL import Image, ImageDraw, ImageFont

SCRIPT_VERSION = "v11-dated-history"
print(f"=== generate_daily.py {SCRIPT_VERSION} ===", flush=True)

# --- CONFIGURATION ---
WIDTH, HEIGHT = 800, 480
WHITE = 255
BLACK = 0

FAST_MODEL = "openai/gpt-oss-20b"
SMART_MODEL = "openai/gpt-oss-120b"

# Philippine Time = UTC+8
PHT = datetime.timezone(datetime.timedelta(hours=8))


def now_pht():
    return datetime.datetime.now(tz=PHT)


api_key = os.environ.get("GROQ_API_KEY")
if not api_key:
    print("ERROR: GROQ_API_KEY is not set!", flush=True)
    sys.exit(1)
print(f"API key found: {api_key[:8]}...", flush=True)

client = Groq(api_key=api_key)


def call_model(model_name, system_prompt, user_prompt, max_tokens=1000):
    """One API call. Returns the text, or None with the reason printed."""
    kwargs = {
        "model": model_name,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    # reasoning_effort is only valid on gpt-oss models; retry without it if rejected
    attempts = [dict(kwargs, reasoning_effort="low"), kwargs]
    for i, attempt_kwargs in enumerate(attempts):
        try:
            response = client.chat.completions.create(**attempt_kwargs)
        except TypeError as e:
            print(f"  SDK rejected reasoning_effort ({e}); retrying without it.", flush=True)
            continue
        except Exception as e:
            # Some SDK versions surface bad params as an API error, not TypeError
            if i == 0 and "reasoning_effort" in str(e):
                print(f"  API rejected reasoning_effort; retrying without it.", flush=True)
                continue
            print(f"  EXCEPTION on {model_name}:", flush=True)
            traceback.print_exc(file=sys.stdout)
            sys.stdout.flush()
            return None

        if i == 0:
            print(f"  (reasoning_effort=low accepted)", flush=True)

        choice = response.choices[0]
        text = (choice.message.content or "").strip()
        if text:
            return text

        print(f"  {model_name} returned EMPTY content "
              f"(finish_reason={choice.finish_reason}).", flush=True)
        return None

    return None


def get_content_safe(system_prompt, user_prompt):
    """Try the fast model, then the smart one."""
    for model_name in (FAST_MODEL, SMART_MODEL):
        print(f"  Trying model: {model_name}...", flush=True)
        text = call_model(model_name, system_prompt, user_prompt)
        if text:
            return text
        time.sleep(1)
    return None


KID_SYSTEM = (
    "You are a helpful assistant for kids aged 11 and below. "
    "Output ONLY the requested text — no intro, no commentary, "
    "no character count, no quotation marks. "
    "Keep responses under 180 characters."
)

HISTORY_SYSTEM = (
    "You pick historical facts for children aged 6 to 12.\n"
    "\n"
    "AVOID: wars, battles, treaties, elections, politics, disasters, "
    "anyone dying, and anything frightening.\n"
    "\n"
    "STYLE: Talk to a curious 8-year-old. Short words, one or two sentences. "
    "Include the year. Lead with the surprising part. Never explain that it is "
    "surprising, just say it.\n"
    "\n"
    "Pick a well-known event you are confident about and answer right away. "
    "Do not deliberate over many options.\n"
    "\n"
    "Under 180 characters. Output ONLY the fact — no intro, no quotation marks."
)

# Rotated per run so the model isn't primed toward the same answer every day
history_topics = [
    "space and astronauts", "dinosaurs and fossils", "animals and zoos",
    "video games", "cartoons and animation", "toys and board games",
    "theme parks and rollercoasters", "candy and food inventions",
    "sports records", "robots and gadgets", "world records",
    "kids' books", "movies kids love", "music and instruments",
    "trains, planes and boats", "everyday inventions (bikes, crayons, zippers)",
    "the ocean and deep-sea exploration", "weird weather and nature",
    "famous buildings and bridges", "explorers and expeditions",
    "science experiments and discoveries", "computers and the internet",
]


# Events mentioning any of these are skipped as unsuitable for young kids
UNSUITABLE = (
    "war", "battle", "killed", "kill", "death", "died", "dies", "dead",
    "execut", "massacre", "murder", "assassin", "bomb", "invad", "troops",
    "siege", "genocide", "shot", "shoot", "crash", "earthquake", "hurricane",
    "disaster", "famine", "epidemic", "slave", "riot", "attack", "terror",
    "wounded", "casualt", "coup", "rebellion", "revolt", "nazi", "holocaust",
)

WIKI_URL = "https://en.wikipedia.org/api/rest_v1/feed/onthisday/events/{m}/{d}"
WIKI_HEADERS = {
    "User-Agent": "eink-daily/1.0 (https://github.com/pradohood/quote-feed)",
    "Accept": "application/json",
}

REWRITE_SYSTEM = (
    "You rewrite a historical fact so a child aged 6 to 12 enjoys reading it.\n"
    "\n"
    "RULES:\n"
    "- Use ONLY the information given. Never add facts, names or numbers.\n"
    "- Keep the year exactly as given.\n"
    "- Short words, one or two sentences, under 170 characters.\n"
    "- Lead with the interesting part.\n"
    "- Output ONLY the rewritten fact. No intro, no quotation marks."
)


def fetch_dated_event():
    """Get a real event for today's date from Wikipedia. Returns text or None."""
    now = now_pht()
    url = WIKI_URL.format(m=now.month, d=now.day)
    try:
        print(f"  Fetching dated events for {now.month}/{now.day}...", flush=True)
        r = requests.get(url, headers=WIKI_HEADERS, timeout=20)
        print(f"  Wikipedia HTTP {r.status_code}", flush=True)
        r.raise_for_status()
        events = r.json().get("events", [])
    except Exception as e:
        print(f"  Dated source unavailable: {type(e).__name__}: {e}", flush=True)
        return None

    if not events:
        print("  Dated source returned no events.", flush=True)
        return None

    suitable = [
        e for e in events
        if e.get("text") and e.get("year")
        and not any(w in e["text"].lower() for w in UNSUITABLE)
    ]
    print(f"  {len(events)} events, {len(suitable)} suitable for kids.", flush=True)
    if not suitable:
        return None

    e = random.choice(suitable)
    return f"In {e['year']}, {e['text']}"


def get_history_card():
    """Returns (title, text). Title reflects where the fact came from."""
    raw = fetch_dated_event()

    if raw:
        print(f"  Real event: {raw[:70]}...", flush=True)
        rewritten = call_model(SMART_MODEL, REWRITE_SYSTEM, raw, max_tokens=4000)
        if not rewritten:
            rewritten = call_model(FAST_MODEL, REWRITE_SYSTEM, raw, max_tokens=4000)
        # Even if rewriting fails, the raw fact is true and dated — use it
        return "ON THIS DAY", (rewritten or raw)

    # No verified dated event. Do NOT claim "on this day" for a model-recalled
    # fact: retitle the card so it stays truthful.
    topic = random.choice(history_topics)
    print(f"  No dated event. Falling back to DID YOU KNOW ({topic}).", flush=True)
    user_prompt = (
        f"Tell me one fun moment from the history of {topic} that a kid "
        "would think is cool. Do not mention a specific date."
    )
    text = call_model(SMART_MODEL, HISTORY_SYSTEM, user_prompt, max_tokens=4000)
    if not text:
        text = call_model(FAST_MODEL, HISTORY_SYSTEM, user_prompt, max_tokens=4000)
    return "DID YOU KNOW", text


def create_png(title, text, filename):
    img = Image.new("L", (WIDTH, HEIGHT), WHITE)
    draw = ImageDraw.Draw(img)

    try:
        title_font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 50)
        body_font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 35)
        date_font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 24)
    except Exception:
        title_font = body_font = date_font = ImageFont.load_default()

    draw.text((40, 30), title, font=title_font, fill=BLACK)
    draw.line((40, 100, WIDTH - 40, 100), fill=BLACK, width=4)

    y_text = 140
    MAX_LINES = 5  # 5 lines ends at y=390, clear of the date at y=430
    for line in textwrap.wrap(text, width=35)[:MAX_LINES]:
        draw.text((40, y_text), line, font=body_font, fill=BLACK)
        y_text += 50

    today = now_pht().strftime("%A, %b %d, %Y")
    bbox = draw.textbbox((0, 0), today, font=date_font)
    x_date = (WIDTH - (bbox[2] - bbox[0])) / 2
    draw.text((x_date, 430), today, font=date_font, fill=BLACK)

    img.save(filename)
    print(f"  Saved {filename}", flush=True)


# --- TOPICS ---
animal_topics = [
    "ocean creature", "jungle animal", "bird", "insect", "reptile",
    "arctic animal", "dinosaur", "desert animal", "rainforest animal",
    "nocturnal animal", "mammal", "amphibian", "Australian animal",
    "African animal", "strange/weird animal", "endangered animal",
]
joke_topics = [
    "pun", "knock-knock joke", "science joke", "animal joke",
    "school joke", "food joke", "space joke", "sports joke",
    "math joke", "music joke", "history joke", "winter/snow joke",
    "summer/beach joke", "pirate joke", "robot joke",
]
affirm_topics = [
    "confidence", "kindness", "learning", "friendship", "bravery",
    "creativity", "gratitude", "patience", "honesty", "resilience",
    "generosity", "curiosity", "health/strength", "family", "nature",
]

tasks = {
    "history.png": {
        # Title is decided at runtime by get_history_card()
        "title": "DID YOU KNOW",
        "prompt": None,
        "backup": "Honey never spoils. Jars buried 3,000 years ago are still good!",
    },
    "animal.png": {
        "title": "ANIMAL FACT",
        "prompt": f"Tell me one cool fact about a {random.choice(animal_topics)}.",
        "backup": "Did you know? Cats sleep 70% of their lives!",
    },
    "affirmation.png": {
        "title": "AFFIRMATION",
        "prompt": f"Give me one positive affirmation for kids about {random.choice(affirm_topics)}.",
        "backup": "I am capable of solving any problem!",
    },
    "joke.png": {
        "title": "DAD JOKE",
        "prompt": f"Tell me one funny kid-friendly dad joke about {random.choice(joke_topics)}.",
        "backup": "Why did the computer go to the doctor? It had a virus!",
    },
}

# --- RUN ---
failures = 0
for filename, data in tasks.items():
    print(f"\n--- Generating {filename} ---", flush=True)

    title = data["title"]

    if filename == "history.png":
        title, content = get_history_card()
    else:
        content = get_content_safe(KID_SYSTEM, data["prompt"])

    if not content:
        failures += 1
        print("  Falling back to backup text.", flush=True)
        content = data["backup"]
        if filename == "history.png":
            # Backup text is undated, so never title it "ON THIS DAY"
            title = "DID YOU KNOW"

    create_png(title, content, filename)
    time.sleep(2)

print(f"\nDone. {len(tasks) - failures}/{len(tasks)} cards used live content.", flush=True)
