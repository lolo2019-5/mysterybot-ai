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
VOICE = os.getenv("TTS_VOICE", "fr-FR-DeniseNeural")
VIDEO_SECONDS_MIN = int(os.getenv("VIDEO_SECONDS_MIN", "45"))
VIDEO_SECONDS_MAX = int(os.getenv("VIDEO_SECONDS_MAX", "65"))
DAILY_TIMES = [x.strip() for x in os.getenv("DAILY_TIMES", "12:00,17:00,21:00").split(",") if x.strip()]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler(BASE / "mysterybot.log", encoding="utf-8")],
)
log = logging.getLogger("mysterybot")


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


def create_story() -> dict:
    # Free starter mode uses original locally stored fictional story beats.
    # Set STORY_MODE=openai to enable AI-written scripts (OpenAI API usage is billed separately).
    if STORY_MODE != "openai":
        library = [
            {
                "title": "La porte du phare",
                "caption": "Une histoire mystérieuse fictive : que cache la porte du vieux phare ?",
                "hashtags": ["#mystere", "#histoire", "#frisson", "#storytime"],
                "scenes": [
                    {"narration": "Au bout d'une côte oubliée, un vieux phare restait allumé chaque nuit. Pourtant, il n'y avait plus de gardien depuis vingt ans.", "visual_query": "lonely lighthouse stormy coast at night"},
                    {"narration": "Les habitants racontaient qu'une porte condamnée, tout en haut de la tour, s'ouvrait parfois toute seule.", "visual_query": "dark spiral staircase old lighthouse"},
                    {"narration": "Un soir, une photographe décida de vérifier. Elle entendit trois coups derrière la porte.", "visual_query": "mysterious old wooden door candlelight"},
                    {"narration": "Elle posa la main sur la poignée. À cet instant, le faisceau du phare s'éteignit pour la première fois.", "visual_query": "lighthouse beam turning off foggy night"},
                    {"narration": "Dans le silence, une voix murmura son prénom. Mais personne ne connaissait son nom dans ce village.", "visual_query": "empty foggy lighthouse corridor cinematic"},
                    {"narration": "Elle redescendit sans se retourner. Le lendemain, sa photo montrait une silhouette derrière la vitre. Cette histoire est une fiction.", "visual_query": "shadow silhouette behind lighthouse window"},
                ],
            },
            {
                "title": "Le train sans destination",
                "caption": "Fiction mystérieuse : le train qui apparaît sur une voie abandonnée.",
                "hashtags": ["#mystere", "#trainfantome", "#fiction", "#histoire"],
                "scenes": [
                    {"narration": "À minuit pile, une ancienne gare semblait reprendre vie. Un train silencieux y entrait, sans horaire et sans destination.", "visual_query": "abandoned railway station fog night"},
                    {"narration": "Aucun conducteur n'était visible. Pourtant, les portes s'ouvraient et une lumière chaude brillait dans les wagons.", "visual_query": "mysterious empty train glowing windows night"},
                    {"narration": "Un étudiant monta à bord pour filmer l'intérieur. Toutes les horloges affichaient la même heure : minuit.", "visual_query": "vintage train interior clocks dim light"},
                    {"narration": "Sur un siège, il trouva un billet portant son nom et une date vieille de cinquante ans.", "visual_query": "old train ticket on velvet seat close up"},
                    {"narration": "Le train siffla. Il descendit juste avant le départ, mais sa vidéo montrait un wagon rempli de voyageurs immobiles.", "visual_query": "train platform thick fog cinematic"},
                    {"narration": "Le lendemain, la voie avait disparu sous les herbes. Cette histoire est une légende inventée.", "visual_query": "overgrown abandoned railway tracks mist"},
                ],
            },
            {
                "title": "La chambre numéro 9",
                "caption": "Récit fictif : pourquoi la chambre 9 n'apparaît-elle sur aucun plan ?",
                "hashtags": ["#chambrehantée", "#mystere", "#fiction", "#frisson"],
                "scenes": [
                    {"narration": "Dans un hôtel ancien, il existait une chambre dont personne ne parlait. Elle portait le numéro neuf, mais n'apparaissait sur aucun plan.", "visual_query": "old hotel corridor dim red light"},
                    {"narration": "Un réceptionniste de nuit entendait chaque soir une sonnette venant de l'étage fermé.", "visual_query": "antique hotel reception bell night"},
                    {"narration": "Une nuit, il suivit le bruit. Au bout du couloir, une porte était entrouverte.", "visual_query": "mysterious hotel door slightly open dark hallway"},
                    {"narration": "À l'intérieur, tout était couvert de poussière, sauf un téléphone qui sonnait.", "visual_query": "dusty abandoned hotel room vintage telephone"},
                    {"narration": "Il décrocha. Une voix lui dit : ne laisse entrer personne. Puis il entendit ses propres pas derrière lui.", "visual_query": "vintage telephone receiver eerie cinematic"},
                    {"narration": "Il se retourna : le couloir était vide. Au matin, la porte avait disparu. C'est une fiction.", "visual_query": "empty antique hotel hallway morning haze"},
                ],
            },
        ]
        return random.choice(library)

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    target = random.randint(VIDEO_SECONDS_MIN, VIDEO_SECONDS_MAX)
    prompt = f"""
Tu es scénariste de vidéos verticales françaises sur les mystères, énigmes historiques,
lieux insolites et légendes. Écris une histoire originale d'environ {target} secondes.
Elle doit accrocher dès les 2 premières secondes, avoir une progression claire et une
fin surprenante. Ne présente jamais une invention comme un fait vérifié : si l'histoire
est fictive ou légendaire, indique-le clairement dans la narration ou la légende.
Pas de diffamation, pas de conseil dangereux, pas de contenu copié.

Réponds uniquement en JSON valide, sans Markdown, avec cette structure :
{{
 "title": "titre court",
 "caption": "description TikTok en français",
 "hashtags": ["#mystere", "#histoire"],
 "scenes": [
   {{"narration": "une ou deux phrases dites à voix haute", "visual_query": "requête vidéo en anglais pour trouver une séquence d'ambiance"}}
 ]
}}
Fournis 6 à 9 scènes. Chaque narration doit être courte, naturelle et adaptée à une voix masculine française.
Les requêtes visuelles doivent être concrètes (forêt brumeuse, vieux couloir, phare de nuit, etc.).
"""
    response = client.responses.create(model=OPENAI_MODEL, input=prompt)
    raw = response.output_text.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    data = json.loads(raw)
    if not isinstance(data.get("scenes"), list) or len(data["scenes"]) < 4:
        raise ValueError("Le scénario généré ne contient pas assez de scènes.")
    data["scenes"] = data["scenes"][:9]
    return data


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


def make_caption_image(text: str, path: Path) -> None:
    """Create a transparent 1080x1920 subtitle overlay with wrapped text.

    La taille de police diminue automatiquement si le texte est long,
    pour que toute la narration reste visible (6 lignes maximum).
    """
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    max_lines = 6
    size = 46
    lines: list[str] = []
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
    img.save(path)


def pixabay_video(query: str, destination: Path) -> bool:
    if not PIXABAY_API_KEY:
        log.warning("Clé Pixabay absente.")
        return False

    try:
        response = requests.get(
            "https://pixabay.com/api/videos/",
            params={
                "key": PIXABAY_API_KEY,
                "q": query,
                "per_page": 50,
                "safesearch": "true",
            },
            timeout=30,
        )
        response.raise_for_status()
        videos = response.json().get("hits", [])

        candidates = []
        for video in videos:
            formats = video.get("videos", {})
            file_info = formats.get("medium") or formats.get("large")
            if file_info and file_info.get("url"):
                candidates.append(file_info)

        if not candidates:
            return False

        file_info = random.choice(candidates)
        media = requests.get(file_info["url"], timeout=90)
        media.raise_for_status()
        destination.write_bytes(media.content)
        return True

    except Exception as exc:
        log.warning("Pixabay indisponible pour '%s' : %s", query, exc)
        return False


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


def make_fallback_background(query: str, path: Path) -> None:
    """Create a simple branded background if no stock clip is available."""
    img = Image.new("RGB", (1080, 1920), (10, 8, 12))
    draw = ImageDraw.Draw(img)
    # Subtle red atmospheric bands.
    for y in range(0, 1920, 8):
        alpha = int(20 + 20 * (y / 1920))
        draw.line((0, y, 1080, y), fill=(alpha + 8, 4, 12), width=8)
    draw.ellipse((250, 380, 830, 960), outline=(110, 12, 30), width=8)
    draw.text((90, 1120), "DOSSIER MYSTÈRE", font=get_font(64), fill=(245, 45, 70))
    label = query[:65]
    draw.text((90, 1210), label, font=get_font(38, False), fill=(230, 220, 220))
    img.save(path)


async def speak(text: str, destination: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=VOICE, rate="+0%", volume="+0%")
    await communicate.save(str(destination))


def audio_duration(path: Path) -> float:
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return max(1.0, float(p.stdout.strip()))


def render_scene(index: int, scene: dict, folder: Path) -> Path:
    import asyncio
    narration = str(scene["narration"]).strip()
    query = str(scene.get("visual_query", "mysterious cinematic landscape"))
    audio = folder / f"voice_{index:02d}.mp3"
    asyncio.run(speak(narration, audio))
    duration = audio_duration(audio) + 0.15

    clip = folder / f"source_{index:02d}.mp4"
    still = folder / f"fallback_{index:02d}.jpg"
    overlay = folder / f"caption_{index:02d}.png"
    segment = folder / f"segment_{index:02d}.mp4"
    make_caption_image(narration, overlay)

    has_clip = pixabay_video_with_fallback(query, clip)
    if has_clip:
        video_input = ["-stream_loop", "-1", "-i", str(clip)]
    else:
        make_fallback_background(query, still)
        video_input = ["-loop", "1", "-i", str(still)]

    cmd = [
        "ffmpeg", "-y", *video_input, "-i", str(audio), "-i", str(overlay),
        "-t", f"{duration:.3f}",
        "-filter_complex",
        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[bg];"
        "[bg][2:v]overlay=0:0:format=auto,format=yuv420p[v]",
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
        segments.append(render_scene(i, scene, folder))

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
    }
    final_path.with_suffix(".json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return final_path


def generate_one() -> None:
    require_tools()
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

