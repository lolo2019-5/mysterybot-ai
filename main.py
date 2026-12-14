from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import edge_tts
import requests
from apscheduler.schedulers.blocking import BlockingScheduler
from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parent
OUTPUT = BASE / "output"
WORK = BASE / "work"

# On charge .env AVANT de lire les variables (sinon TIMEZONE etc. sont ignorées).
load_dotenv(BASE / ".env")

TZ = ZoneInfo(os.getenv("TIMEZONE", "Europe/Paris"))
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
STORY_MODE = os.getenv("STORY_MODE", "template").lower()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")
VOICE = os.getenv("TTS_VOICE", "fr-FR-DeniseNeural")  # voix du narrateur
VIDEO_SECONDS_MIN = int(os.getenv("VIDEO_SECONDS_MIN", "45"))
VIDEO_SECONDS_MAX = int(os.getenv("VIDEO_SECONDS_MAX", "65"))
DAILY_TIMES = [x.strip() for x in os.getenv("DAILY_TIMES", "12:00,17:00,21:00").split(",") if x.strip()]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler(BASE / "mysterybot.log", encoding="utf-8")],
)
log = logging.getLogger("mysterybot")

RESAMPLE = getattr(Image, "Resampling", Image).LANCZOS

NARRATOR = "narrateur"
MOODS = ("neutral", "scared", "surprised")
HAIR_STYLES = ("short", "long", "bun", "bald")
DEFAULT_VOICES = {"f": "fr-FR-DeniseNeural", "m": "fr-FR-HenriNeural"}
SKINS = ["#f1c27d", "#e0ac69", "#c68642", "#8d5524", "#ffdbac"]
HAIRS = ["#222222", "#3b2314", "#5a3825", "#a0522d", "#d4a017", "#8b8b8b"]
SHIRTS = ["#2e86c1", "#c0392b", "#8e44ad", "#27ae60", "#d68910", "#34495e"]
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
PITCH = re.compile(r"^[+-]\d{1,3}Hz$")


def run(cmd: list[str]) -> None:
    """Run FFmpeg/FFprobe and show a useful error if it fails."""
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"Commande échouée: {' '.join(cmd)}\n{p.stderr[-3000:]}")


def require_tools() -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg est introuvable. Installe FFmpeg puis ajoute-le au PATH.")
    if STORY_MODE == "openai" and not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("STORY_MODE=openai mais OPENAI_API_KEY manque dans .env.")


# ---------------------------------------------------------------------------
# HISTOIRES
# Format : des personnages (apparence + voix) et des scènes.
# Chaque scène : qui parle ("narrateur" ou un personnage), le texte, l'humeur
# (neutral / scared / surprised), qui est à l'écran, et la requête vidéo de fond.
# ---------------------------------------------------------------------------
def template_library() -> list[dict]:
    return [
        {
            "title": "La porte du phare",
            "caption": "Une histoire mystérieuse fictive : que cache la porte du vieux phare ?",
            "hashtags": ["#mystere", "#histoire", "#frisson", "#storytime"],
            "characters": {
                "Léa": {"gender": "f", "pitch": "+10Hz", "skin": "#f1c27d", "hair": "#5a3825",
                        "hair_style": "long", "shirt": "#2e86c1", "glasses": False},
                "Marc": {"gender": "m", "pitch": "-8Hz", "skin": "#e0ac69", "hair": "#8b8b8b",
                         "hair_style": "bald", "shirt": "#7d6608", "glasses": True},
            },
            "scenes": [
                {"speaker": NARRATOR, "text": "Au bout d'une côte oubliée, un vieux phare restait allumé chaque nuit. Pourtant, il n'y avait plus de gardien depuis vingt ans.",
                 "mood": "neutral", "on_screen": ["Marc"], "visual_query": "lonely lighthouse stormy coast at night"},
                {"speaker": "Marc", "text": "Ne monte pas là-haut, petite. La porte tout en haut s'ouvre parfois toute seule.",
                 "mood": "scared", "on_screen": ["Marc", "Léa"], "visual_query": "dark spiral staircase old lighthouse"},
                {"speaker": "Léa", "text": "Les histoires de village ne me font pas peur. Je veux juste une photo.",
                 "mood": "neutral", "on_screen": ["Marc", "Léa"], "visual_query": "stormy sea lighthouse night"},
                {"speaker": NARRATOR, "text": "Elle monta, et entendit trois coups derrière la porte condamnée.",
                 "mood": "scared", "on_screen": ["Léa"], "visual_query": "mysterious old wooden door candlelight"},
                {"speaker": "Léa", "text": "Il y a quelqu'un ? Le faisceau vient de s'éteindre !",
                 "mood": "surprised", "on_screen": ["Léa"], "visual_query": "lighthouse beam turning off foggy night"},
                {"speaker": NARRATOR, "text": "Dans le silence, une voix murmura son prénom. Mais personne ne connaissait son nom dans ce village.",
                 "mood": "scared", "on_screen": ["Léa"], "visual_query": "empty foggy lighthouse corridor cinematic"},
                {"speaker": "Marc", "text": "Tu l'as entendue, n'est-ce pas ? Elle appelle toujours ceux qu'elle ne connaît pas.",
                 "mood": "scared", "on_screen": ["Marc", "Léa"], "visual_query": "foggy night old village street"},
                {"speaker": NARRATOR, "text": "Le lendemain, la photo de Léa montrait une silhouette derrière la vitre. Cette histoire est une fiction.",
                 "mood": "scared", "on_screen": ["Léa"], "visual_query": "shadow silhouette behind lighthouse window"},
            ],
        },
        {
            "title": "Le train sans destination",
            "caption": "Fiction mystérieuse : le train qui apparaît sur une voie abandonnée.",
            "hashtags": ["#mystere", "#trainfantome", "#fiction", "#histoire"],
            "characters": {
                "Hugo": {"gender": "m", "pitch": "+6Hz", "skin": "#c68642", "hair": "#222222",
                         "hair_style": "short", "shirt": "#c0392b", "glasses": False},
                "Mme Roche": {"gender": "f", "pitch": "-6Hz", "skin": "#f1c27d", "hair": "#8b8b8b",
                              "hair_style": "bun", "shirt": "#5d6d7e", "glasses": True},
            },
            "scenes": [
                {"speaker": NARRATOR, "text": "À minuit pile, une ancienne gare semblait reprendre vie. Un train silencieux y entrait, sans horaire et sans destination.",
                 "mood": "neutral", "on_screen": ["Hugo"], "visual_query": "abandoned railway station fog night"},
                {"speaker": "Mme Roche", "text": "N'approche pas de ce train, jeune homme. Il ne s'arrête que pour ceux qu'il attend.",
                 "mood": "scared", "on_screen": ["Mme Roche", "Hugo"], "visual_query": "mysterious empty train glowing windows night"},
                {"speaker": "Hugo", "text": "Je vais juste filmer l'intérieur. Deux minutes et je reviens.",
                 "mood": "neutral", "on_screen": ["Mme Roche", "Hugo"], "visual_query": "vintage train interior clocks dim light"},
                {"speaker": NARRATOR, "text": "À bord, toutes les horloges affichaient minuit. Sur un siège, un billet portait son nom, avec une date vieille de cinquante ans.",
                 "mood": "surprised", "on_screen": ["Hugo"], "visual_query": "old train ticket on velvet seat close up"},
                {"speaker": "Hugo", "text": "Mon nom, et cette date ? Il faut que je descende, maintenant !",
                 "mood": "scared", "on_screen": ["Hugo"], "visual_query": "train platform thick fog cinematic"},
                {"speaker": NARRATOR, "text": "Le train siffla. Hugo sauta juste avant le départ, mais sa vidéo montrait un wagon rempli de voyageurs immobiles.",
                 "mood": "scared", "on_screen": ["Hugo", "Mme Roche"], "visual_query": "ghost passengers train window dark"},
                {"speaker": "Mme Roche", "text": "Ils attendent quelqu'un depuis cinquante ans. La prochaine fois, il ne repartira pas sans toi.",
                 "mood": "scared", "on_screen": ["Mme Roche"], "visual_query": "railway tracks night mist"},
                {"speaker": NARRATOR, "text": "Le lendemain, la voie avait disparu sous les herbes. Cette histoire est une légende inventée.",
                 "mood": "neutral", "on_screen": ["Hugo"], "visual_query": "overgrown abandoned railway tracks mist"},
            ],
        },
        {
            "title": "La chambre numéro 9",
            "caption": "Récit fictif : pourquoi la chambre 9 n'apparaît-elle sur aucun plan ?",
            "hashtags": ["#chambrehantée", "#mystere", "#fiction", "#frisson"],
            "characters": {
                "Théo": {"gender": "m", "pitch": "+0Hz", "skin": "#f1c27d", "hair": "#3b2314",
                         "hair_style": "short", "shirt": "#1f3a5f", "glasses": False},
                "Inès": {"gender": "f", "pitch": "+10Hz", "skin": "#8d5524", "hair": "#222222",
                         "hair_style": "long", "shirt": "#b9770e", "glasses": False},
            },
            "scenes": [
                {"speaker": NARRATOR, "text": "Dans un hôtel ancien, il existait une chambre dont personne ne parlait. Elle portait le numéro neuf, mais n'apparaissait sur aucun plan.",
                 "mood": "neutral", "on_screen": ["Théo"], "visual_query": "old hotel corridor dim red light"},
                {"speaker": "Inès", "text": "Excusez-moi, ma clé indique la chambre neuf. Je ne la trouve nulle part.",
                 "mood": "neutral", "on_screen": ["Inès", "Théo"], "visual_query": "antique hotel reception bell night"},
                {"speaker": "Théo", "text": "Il n'y a pas de chambre neuf, madame. Pourtant, chaque nuit, la sonnette de l'étage fermé retentit.",
                 "mood": "scared", "on_screen": ["Inès", "Théo"], "visual_query": "dark hotel hallway door light"},
                {"speaker": NARRATOR, "text": "Cette nuit-là, ils suivirent le bruit. Au bout du couloir, une porte était entrouverte.",
                 "mood": "neutral", "on_screen": ["Inès", "Théo"], "visual_query": "mysterious hotel door slightly open dark hallway"},
                {"speaker": "Inès", "text": "Tout est couvert de poussière, sauf ce téléphone. Et il sonne !",
                 "mood": "surprised", "on_screen": ["Inès"], "visual_query": "dusty abandoned hotel room vintage telephone"},
                {"speaker": NARRATOR, "text": "Inès décrocha. Une voix lui murmura : ne laisse entrer personne.",
                 "mood": "scared", "on_screen": ["Inès"], "visual_query": "vintage telephone receiver eerie cinematic"},
                {"speaker": "Théo", "text": "Inès, j'entends des pas derrière nous. Ce sont les miens.",
                 "mood": "scared", "on_screen": ["Inès", "Théo"], "visual_query": "empty hotel hallway shadows"},
                {"speaker": NARRATOR, "text": "Ils se retournèrent : le couloir était vide. Au matin, la porte avait disparu. C'est une fiction.",
                 "mood": "neutral", "on_screen": ["Inès"], "visual_query": "empty antique hotel hallway morning haze"},
            ],
        },
    ]


def normalize_story(story: dict) -> dict:
    """Complète/valide une histoire (utile surtout quand elle vient de l'IA)."""
    chars = story.get("characters") or {}
    if isinstance(chars, list):
        chars = {c["name"]: c for c in chars if isinstance(c, dict) and c.get("name")}
    clean: dict[str, dict] = {}
    for i, (name, spec) in enumerate(list(chars.items())[:3]):
        spec = spec if isinstance(spec, dict) else {}
        gender = "m" if str(spec.get("gender", "f")).lower().startswith("m") else "f"
        style = spec.get("hair_style")
        clean[str(name)] = {
            "gender": gender,
            "voice": spec.get("voice") or DEFAULT_VOICES[gender],
            "pitch": spec.get("pitch") if PITCH.match(str(spec.get("pitch", ""))) else "+0Hz",
            "skin": spec.get("skin") if HEX.match(str(spec.get("skin", ""))) else SKINS[i % len(SKINS)],
            "hair": spec.get("hair") if HEX.match(str(spec.get("hair", ""))) else HAIRS[i % len(HAIRS)],
            "hair_style": style if style in HAIR_STYLES else HAIR_STYLES[i % len(HAIR_STYLES)],
            "shirt": spec.get("shirt") if HEX.match(str(spec.get("shirt", ""))) else SHIRTS[i % len(SHIRTS)],
            "glasses": bool(spec.get("glasses", False)),
        }
    story["characters"] = clean

    scenes = []
    for sc in story.get("scenes", []):
        text = str(sc.get("text") or sc.get("narration") or "").strip()
        if not text:
            continue
        speaker = sc.get("speaker", NARRATOR)
        if speaker not in clean:
            speaker = NARRATOR
        mood = sc.get("mood") if sc.get("mood") in MOODS else "neutral"
        on_screen = [n for n in (sc.get("on_screen") or []) if n in clean]
        if not on_screen:
            on_screen = list(clean)[:3]
        if speaker != NARRATOR and speaker not in on_screen:
            on_screen = [speaker] + on_screen[:2]
        scenes.append({
            "speaker": speaker,
            "text": text,
            "mood": mood,
            "on_screen": on_screen[:3],
            "visual_query": str(sc.get("visual_query") or "mysterious cinematic landscape"),
        })
    story["scenes"] = scenes
    return story


def create_story() -> dict:
    # Free starter mode uses original locally stored fictional story beats.
    # Set STORY_MODE=openai to enable AI-written scripts (OpenAI API usage is billed separately).
    if STORY_MODE != "openai":
        return normalize_story(random.choice(template_library()))

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    target = random.randint(VIDEO_SECONDS_MIN, VIDEO_SECONDS_MAX)
    prompt = f"""
Tu es scénariste de vidéos verticales françaises sur les mystères, énigmes historiques,
lieux insolites et légendes. Écris une histoire originale d'environ {target} secondes,
avec 2 ou 3 personnages qui dialoguent, en plus d'un narrateur.
Elle doit accrocher dès les 2 premières secondes, avoir une progression claire et une
fin surprenante. Ne présente jamais une invention comme un fait vérifié : si l'histoire
est fictive ou légendaire, indique-le clairement dans la narration ou la légende.
Pas de diffamation, pas de conseil dangereux, pas de contenu copié.

Réponds uniquement en JSON valide, sans Markdown, avec cette structure :
{{
 "title": "titre court",
 "caption": "description TikTok en français",
 "hashtags": ["#mystere", "#histoire"],
 "characters": {{
   "Prénom": {{"gender": "f ou m", "skin": "#f1c27d", "hair": "#5a3825",
              "hair_style": "short, long, bun ou bald", "shirt": "#2e86c1", "glasses": false}}
 }},
 "scenes": [
   {{"speaker": "narrateur ou le prénom d'un personnage",
    "text": "une ou deux phrases dites à voix haute",
    "mood": "neutral, scared ou surprised",
    "on_screen": ["Prénom"],
    "visual_query": "requête vidéo en anglais (2 à 4 mots) pour une séquence d'ambiance"}}
 ]
}}
Fournis 6 à 9 scènes. Les couleurs sont au format #RRGGBB. Chaque texte doit être court
et naturel. Les requêtes visuelles doivent être concrètes (foggy forest, old corridor, etc.).
"""
    response = client.responses.create(model=OPENAI_MODEL, input=prompt)
    raw = response.output_text.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    data = normalize_story(json.loads(raw))
    if len(data["scenes"]) < 4:
        raise ValueError("Le scénario généré ne contient pas assez de scènes.")
    data["scenes"] = data["scenes"][:9]
    return data


# ---------------------------------------------------------------------------
# DESSIN DES PERSONNAGES (100 % code, aucune image externe)
# ---------------------------------------------------------------------------
CHAR_W, CHAR_H = 520, 900
SS = 2  # supersampling : on dessine en 2x puis on réduit pour des bords lisses
OUTLINE = (25, 20, 30, 255)


def rgb(hex_color: str) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)


def darker(color: tuple, factor: float = 0.75) -> tuple:
    return (int(color[0] * factor), int(color[1] * factor), int(color[2] * factor), 255)


def draw_character(spec: dict, mood: str, mouth_open: bool, scale: float = 1.0) -> Image.Image:
    s = SS
    img = Image.new("RGBA", (CHAR_W * s, CHAR_H * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def P(*v):
        return tuple(int(x * s) for x in v)

    lw = 5 * s
    skin, hair, shirt = rgb(spec["skin"]), rgb(spec["hair"]), rgb(spec["shirt"])
    style = spec["hair_style"]
    mouth_dark = (90, 20, 35, 255)

    # Cheveux longs : derrière la tête et les épaules
    if style == "long":
        d.rounded_rectangle(P(85, 130, 435, 700), radius=120 * s, fill=hair, outline=OUTLINE, width=lw)

    # Corps, cou et col
    d.rectangle(P(225, 450, 295, 575), fill=skin, outline=OUTLINE, width=lw)
    d.rounded_rectangle(P(60, 545, 460, 1000), radius=110 * s, fill=shirt, outline=OUTLINE, width=lw)
    d.polygon(P(222, 547, 298, 547, 260, 615), fill=skin, outline=OUTLINE)

    # Oreilles puis tête
    d.ellipse(P(92, 295, 135, 355), fill=skin, outline=OUTLINE, width=lw)
    d.ellipse(P(385, 295, 428, 355), fill=skin, outline=OUTLINE, width=lw)
    d.ellipse(P(110, 130, 410, 480), fill=skin, outline=OUTLINE, width=lw)

    # Cheveux de devant
    if style == "bun":
        d.ellipse(P(212, 62, 308, 152), fill=hair, outline=OUTLINE, width=lw)
    if style in ("short", "long", "bun"):
        d.chord(P(102, 118, 418, 430), 180, 360, fill=hair, outline=OUTLINE, width=lw)

    # Yeux selon l'humeur
    rx, ry, pr = {"neutral": (22, 26, 9), "scared": (27, 34, 6), "surprised": (28, 36, 8)}[mood]
    for cx in (205, 315):
        d.ellipse(P(cx - rx, 345 - ry, cx + rx, 345 + ry), fill=(255, 255, 255, 255), outline=OUTLINE, width=4 * s)
        d.ellipse(P(cx - pr, 345 - pr, cx + pr, 345 + pr), fill=OUTLINE)

    # Sourcils selon l'humeur
    brows = {
        "neutral": ((175, 300, 235, 296), (285, 296, 345, 300)),
        "scared": ((172, 300, 238, 282), (282, 282, 348, 300)),
        "surprised": ((175, 288, 238, 284), (282, 284, 345, 288)),
    }[mood]
    for b in brows:
        d.line(P(*b), fill=OUTLINE, width=9 * s)

    # Lunettes
    if spec.get("glasses"):
        for cx in (205, 315):
            d.ellipse(P(cx - 40, 345 - 38, cx + 40, 345 + 38), outline=OUTLINE, width=5 * s)
        d.line(P(245, 345, 275, 345), fill=OUTLINE, width=5 * s)

    # Nez
    d.line(P(262, 372, 255, 398, 270, 401), fill=darker(skin), width=4 * s)

    # Bouche
    big = mood in ("scared", "surprised")
    if mouth_open:
        box = (228, 418, 292, 488) if big else (225, 420, 295, 470)
        d.ellipse(P(*box), fill=mouth_dark, outline=OUTLINE, width=4 * s)
        d.ellipse(P(box[0] + 14, box[3] - 22, box[2] - 14, box[3] - 4), fill=(220, 95, 105, 255))
    elif mood == "neutral":
        d.arc(P(225, 415, 295, 455), 20, 160, fill=mouth_dark, width=5 * s)
    elif mood == "scared":
        d.line(P(232, 442, 248, 434, 264, 443, 288, 436), fill=mouth_dark, width=5 * s)
    else:
        d.ellipse(P(247, 425, 273, 455), outline=mouth_dark, width=5 * s)

    size = (int(CHAR_W * scale), int(CHAR_H * scale))
    return img.resize(size, RESAMPLE)


def layout(n: int) -> tuple[float, list[int], int]:
    """Échelle, positions x et position y des n personnages (bas aligné à y=1540)."""
    scale = {1: 1.0, 2: 0.86, 3: 0.66}[n]
    w, h = int(CHAR_W * scale), int(CHAR_H * scale)
    gap = {1: 0, 2: 20, 3: -20}[n]
    total = n * w + (n - 1) * gap
    x0 = (1080 - total) // 2
    return scale, [x0 + i * (w + gap) for i in range(n)], 1540 - h


# ---------------------------------------------------------------------------
# SOUS-TITRES
# ---------------------------------------------------------------------------
def get_font(size: int, bold: bool = True):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    """Coupe le texte en lignes qui tiennent dans max_width pixels."""
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if draw.textbbox((0, 0), trial, font=font, stroke_width=2)[2] <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def make_caption_image(text: str, path: Path, speaker: str | None = None) -> None:
    """Sous-titres sur fond transparent 1080x1920, avec le nom de celui qui parle.

    La taille de police diminue automatiquement si le texte est long,
    pour que toute la narration reste visible (6 lignes maximum).
    """
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    max_lines = 6
    size = 46
    lines: list[str] = []
    font = get_font(size)
    for size in (46, 40, 34):
        font = get_font(size)
        lines = wrap_text(draw, text, font, 940)
        if len(lines) <= max_lines:
            break
    lines = lines[:max_lines]

    line_h = int(size * 1.35)
    total_h = len(lines) * line_h + 50
    y0 = 1450 - total_h  # bas du bloc à y=1450 : hors de la zone masquée par l'interface TikTok
    draw.rounded_rectangle((45, y0, 1035, y0 + total_h), radius=28, fill=(0, 0, 0, 175))
    y = y0 + 22
    for line in lines:
        box = draw.textbbox((0, 0), line, font=font, stroke_width=2)
        x = (1080 - (box[2] - box[0])) // 2
        draw.text((x, y), line, font=font, fill=(255, 255, 255, 255),
                  stroke_width=3, stroke_fill=(0, 0, 0, 255))
        y += line_h

    # Étiquette avec le nom du personnage qui parle
    if speaker:
        tag_font = get_font(38)
        tb = draw.textbbox((0, 0), speaker, font=tag_font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        tx = 70
        ty = y0 - th - 50
        draw.rounded_rectangle((tx, ty, tx + tw + 50, ty + th + 30), radius=22, fill=(245, 45, 70, 235))
        draw.text((tx + 25, ty + 13 - tb[1]), speaker, font=tag_font, fill=(255, 255, 255, 255))
    img.save(path)


# ---------------------------------------------------------------------------
# FOND (Pixabay) ET VOIX
# ---------------------------------------------------------------------------
_pixabay_off = False  # passe à True si Pixabay refuse la clé (on arrête d'insister)
GENERIC_QUERIES = ["foggy forest", "dark night", "mist", "old building night", "cloudy sky"]


def pixabay_get(url: str, params: dict) -> dict | None:
    """Appelle Pixabay et explique clairement dans le journal ce qui ne va pas."""
    global _pixabay_off
    if _pixabay_off:
        return None
    if not PIXABAY_API_KEY:
        log.warning("PIXABAY_API_KEY est vide : aucun fond ne sera téléchargé (vérifie le secret GitHub).")
        _pixabay_off = True
        return None
    try:
        r = requests.get(url, params={"key": PIXABAY_API_KEY, "safesearch": "true", **params}, timeout=30)
        if r.status_code in (400, 401, 403) and "key" in r.text.lower():
            log.error("Pixabay refuse la clé API (HTTP %s) : %s", r.status_code, r.text[:150])
            _pixabay_off = True
            return None
        if r.status_code == 429:
            log.warning("Pixabay : trop de requêtes (429), passage au fond suivant.")
            return None
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        log.warning("Pixabay indisponible pour '%s' : %s", params.get("q"), exc)
        return None


def download(url: str, destination: Path) -> bool:
    try:
        media = requests.get(url, timeout=90)
        media.raise_for_status()
        destination.write_bytes(media.content)
        return True
    except Exception as exc:
        log.warning("Téléchargement Pixabay échoué : %s", exc)
        return False


def pixabay_video(query: str, destination: Path) -> bool:
    data = pixabay_get("https://pixabay.com/api/videos/", {"q": query, "per_page": 50})
    if not data:
        return False
    urls = []
    for video in data.get("hits", []):
        formats = video.get("videos", {})
        info = formats.get("medium") or formats.get("large")
        if info and info.get("url"):
            urls.append(info["url"])
    if not urls:
        log.info("Pixabay vidéo : aucun résultat pour '%s'", query)
        return False
    return download(random.choice(urls), destination)


def pixabay_image(query: str, destination: Path) -> bool:
    """Photo verticale Pixabay, utilisée comme fond quand aucune vidéo n'est trouvée."""
    data = pixabay_get("https://pixabay.com/api/", {
        "q": query, "image_type": "photo", "orientation": "vertical", "per_page": 30})
    if not data:
        return False
    urls = [h.get("largeImageURL") or h.get("webformatURL") for h in data.get("hits", [])]
    urls = [u for u in urls if u]
    if not urls:
        log.info("Pixabay photo : aucun résultat pour '%s'", query)
        return False
    return download(random.choice(urls), destination)


def pixabay_video_with_fallback(query: str, destination: Path) -> bool:
    """Essaie la requête complète, puis des versions plus courtes (Pixabay aime les requêtes courtes)."""
    if pixabay_video(query, destination):
        return True
    words = query.split()
    for n in (3, 2):
        if len(words) > n:
            short = " ".join(words[:n])
            log.info("Nouvel essai Pixabay avec : %s", short)
            if pixabay_video(short, destination):
                return True
    return False


def find_background(query: str, clip: Path, still: Path) -> str:
    """Cherche un fond : 'video' (Pixabay), 'image' (photo Pixabay) ou 'none' (fond de secours)."""
    if pixabay_video_with_fallback(query, clip):
        return "video"
    for q in random.sample(GENERIC_QUERIES, 2):
        log.info("Fond générique Pixabay : %s", q)
        if pixabay_video(q, clip):
            return "video"
    for q in (" ".join(query.split()[:2]), random.choice(GENERIC_QUERIES)):
        if q and pixabay_image(q, still):
            return "image"
    return "none"


def pixabay_selfcheck() -> None:
    """Test rapide au début de chaque vidéo : le journal dit si Pixabay marche."""
    data = pixabay_get("https://pixabay.com/api/videos/", {"q": "fog", "per_page": 3})
    if data is not None:
        log.info("Pixabay OK : la clé fonctionne.")
    else:
        log.error("Pixabay NE FONCTIONNE PAS (voir le message juste au-dessus) : fond de secours utilisé.")


def make_fallback_background(query: str, path: Path) -> None:
    """Fond de secours si Pixabay ne renvoie rien : simple dégradé sombre, sans texte."""
    img = Image.new("RGB", (1080, 1920), (8, 10, 18))
    draw = ImageDraw.Draw(img)
    for y in range(1920):
        t = y / 1919
        color = (int(48 - 38 * t), int(62 - 48 * t), int(108 - 82 * t))
        draw.line((0, y, 1080, y), fill=color)
    img.save(path)


async def speak(text: str, voice: str, pitch: str, destination: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate="+0%", volume="+0%", pitch=pitch)
    await communicate.save(str(destination))


def audio_duration(path: Path) -> float:
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return max(1.0, float(p.stdout.strip()))


# ---------------------------------------------------------------------------
# MONTAGE
# ---------------------------------------------------------------------------
def render_scene(index: int, scene: dict, folder: Path, characters: dict) -> Path:
    import asyncio
    narration = scene["text"]
    query = scene["visual_query"]
    speaker = scene["speaker"]
    mood = scene["mood"]

    if speaker == NARRATOR:
        voice, pitch = VOICE, "+0Hz"
    else:
        voice, pitch = characters[speaker]["voice"], characters[speaker]["pitch"]

    audio = folder / f"voice_{index:02d}.mp3"
    asyncio.run(speak(narration, voice, pitch, audio))
    duration = audio_duration(audio) + 0.15

    clip = folder / f"source_{index:02d}.mp4"
    still = folder / f"fallback_{index:02d}.jpg"
    overlay = folder / f"caption_{index:02d}.png"
    segment = folder / f"segment_{index:02d}.mp4"
    make_caption_image(narration, overlay, None if speaker == NARRATOR else speaker)

    kind = find_background(query, clip, still)
    if kind == "video":
        video_input = ["-stream_loop", "-1", "-i", str(clip)]
    else:
        if kind == "none":
            make_fallback_background(query, still)
        video_input = ["-loop", "1", "-i", str(still)]

    cmd = ["ffmpeg", "-y", *video_input, "-i", str(audio), "-i", str(overlay)]
    filters = [
        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,"
        "eq=brightness=-0.10:saturation=0.9[bg]"
    ]
    label, next_input = "bg", 3

    names = scene["on_screen"]
    if names:
        scale, xs, y = layout(len(names))
        for i, name in enumerate(names):
            talking = name == speaker
            amp = 7 if talking else 3
            bob = f"y='{y}+{amp}*sin(t*{3.2 + i * 0.7:.1f}+{i * 1.3:.1f})'"

            closed = folder / f"char_{index:02d}_{i}_closed.png"
            draw_character(characters[name], mood, False, scale).save(closed)
            cmd += ["-i", str(closed)]
            filters.append(f"[{label}][{next_input}:v]overlay=x={xs[i]}:{bob}[c{i}]")
            label, next_input = f"c{i}", next_input + 1

            if talking:
                opened = folder / f"char_{index:02d}_{i}_open.png"
                draw_character(characters[name], mood, True, scale).save(opened)
                cmd += ["-i", str(opened)]
                # Bouche qui s'ouvre et se ferme à un rythme irrégulier, comme quand on parle
                flap = "enable='gt(sin(t*21)+sin(t*13.3),-0.3)'"
                filters.append(f"[{label}][{next_input}:v]overlay=x={xs[i]}:{bob}:{flap}[o{i}]")
                label, next_input = f"o{i}", next_input + 1

    filters.append(f"[{label}][2:v]overlay=0:0:format=auto,format=yuv420p[v]")

    cmd += [
        "-t", f"{duration:.3f}",
        "-filter_complex", ";".join(filters),
        "-map", "[v]", "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
        "-shortest", "-movflags", "+faststart", str(segment),
    ]
    run(cmd)
    return segment


def render_video(story: dict, timestamp: datetime) -> Path:
    stamp = timestamp.strftime("%Y%m%d_%H%M%S")
    folder = WORK / stamp
    folder.mkdir(parents=True, exist_ok=True)
    segments = []
    for i, scene in enumerate(story["scenes"], start=1):
        log.info("Création scène %s/%s", i, len(story["scenes"]))
        segments.append(render_scene(i, scene, folder, story["characters"]))

    concat_file = folder / "concat.txt"
    concat_file.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in segments), encoding="utf-8"
    )
    OUTPUT.mkdir(exist_ok=True)
    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "_", story.get("title", "mystere"))[:45]
    final_path = OUTPUT / f"{stamp}_{safe_title}.mp4"
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
        "-pix_fmt", "yuv420p", str(final_path),
    ])

    metadata = {
        "title": story.get("title", ""),
        "caption": story.get("caption", ""),
        "hashtags": story.get("hashtags", []),
        "video": str(final_path),
        "created_at": timestamp.isoformat(),
        "publication": "À publier manuellement ou via une intégration TikTok officiellement autorisée.",
        "pixabay_used": bool(PIXABAY_API_KEY),
        # L'histoire complète est gardée ici : elle servira à écrire une suite plus tard.
        "story": story,
    }
    final_path.with_suffix(".json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return final_path


def generate_one() -> None:
    require_tools()
    pixabay_selfcheck()
    now = datetime.now(TZ)
    log.info("Début de génération MysteryBot.")
    story = create_story()
    video = render_video(story, now)
    caption = story.get("caption", "").strip()
    hashtags = " ".join(story.get("hashtags", []))
    sidecar = video.with_suffix(".txt")
    sidecar.write_text(f"{caption}\n\n{hashtags}\n", encoding="utf-8")
    log.info("Vidéo terminée : %s", video)
    log.info("Légende TikTok : %s", sidecar)


def main():
    parser = argparse.ArgumentParser(description="MYSTERYBOT AI - générateur de vidéos mystère TikTok")
    parser.add_argument("--once", action="store_true", help="Génère une seule vidéo puis quitte.")
    parser.add_argument("--now", action="store_true", help="Génère une vidéo maintenant puis lance le planning.")
    args = parser.parse_args()

    OUTPUT.mkdir(exist_ok=True)
    WORK.mkdir(exist_ok=True)

    if args.once:
        generate_one()
        return

    scheduler = BlockingScheduler(timezone=TZ)
    for clock in DAILY_TIMES:
        try:
            hour, minute = map(int, clock.split(":"))
            scheduler.add_job(
                generate_one, "cron", hour=hour, minute=minute,
                id=f"video_{hour:02d}_{minute:02d}", max_instances=1,
                coalesce=True, misfire_grace_time=3600,
            )
            log.info("Production planifiée à %02d:%02d (%s)", hour, minute, TZ)
        except ValueError:
            log.error("Horaire invalide ignoré : %s", clock)

    if args.now:
        generate_one()

    log.info("MysteryBot actif. Laisse ce programme tourner pour respecter le planning.")
    scheduler.start()


if __name__ == "__main__":
    main()
