import asyncio
import html
import json
import os
import re
import subprocess
import sys
from collections import deque

import discord
import requests
import yt_dlp
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = 615451884097896459

SPOTIFY_PLAYLIST_REGEX = r"https?://open\.spotify\.com/(?:intl-[a-z]+/)?playlist/([a-zA-Z0-9]+)"
SPOTIFY_TRACK_REGEX = r"https?://open\.spotify\.com/(?:intl-[a-z]+/)?track/([a-zA-Z0-9]+)"

AUDIO_FORMAT_SELECTOR = (
    "bestaudio[abr>=160]/"
    "bestaudio[ext=webm]/"
    "bestaudio[ext=m4a]/"
    "bestaudio/best"
)
PREBUFFER_SECONDS = 3.0

intents = discord.Intents.default()
intents.voice_states = True

bot = commands.Bot(command_prefix="!", intents=intents)
HTTP = requests.Session()

# File d'attente par serveur : deque de dicts track_info
SONG_QUEUES: dict[str, deque[dict]] = {}
# Processus yt-dlp actifs par serveur pour éviter les processus orphelins
ACTIVE_PROCESSES: dict[str, subprocess.Popen] = {}
# Flag d'arrêt volontaire par serveur
STOPPED_GUILDS: set[str] = set()
# Dernier message "Lecture en cours" par serveur pour désactiver ses boutons ensuite
LAST_NOW_PLAYING_MSG: dict[str, tuple[discord.Message, "PlayerControlsView"]] = {}

YTDL_OPTIONS = {
    "format": AUDIO_FORMAT_SELECTOR,
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
}

ytdl = yt_dlp.YoutubeDL(YTDL_OPTIONS)


# ---------- Utilitaires d'affichage & boutons ----------

def _format_duration(seconds) -> str:
    if not seconds:
        return "—"
    try:
        total = int(float(seconds))
    except (ValueError, TypeError):
        return "—"
    if total < 0:
        return "—"
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _build_now_playing_embed(track: dict, next_track: dict | None = None) -> discord.Embed:
    embed = discord.Embed(
        title=track.get("title", "Titre inconnu"),
        url=track.get("webpage_url") or None,
        color=discord.Color.blurple(),
    )
    embed.set_author(name="🎶 Lecture en cours")
    embed.add_field(name="Source", value=track.get("source", "YouTube"), inline=True)
    embed.add_field(name="Durée", value=_format_duration(track.get("duration")), inline=True)

    quality_parts = []
    if track.get("abr"):
        quality_parts.append(f"{int(round(track['abr']))} kbps")
    if track.get("acodec"):
        quality_parts.append(str(track["acodec"]).upper())
    if quality_parts:
        embed.add_field(name="Flux", value=" · ".join(quality_parts), inline=True)

    if next_track:
        embed.add_field(
            name="À suivre",
            value=f"`{next_track.get('title', 'Morceau suivant')}`",
            inline=False,
        )

    thumb = track.get("thumbnail")
    if thumb:
        embed.set_thumbnail(url=thumb)

    return embed


def _build_queued_embed(track: dict, position: int, starting: bool = False) -> discord.Embed:
    embed = discord.Embed(
        title=track.get("title", "Titre inconnu"),
        url=track.get("webpage_url") or None,
        color=discord.Color.green() if starting else discord.Color.gold(),
    )
    embed.set_author(name="▶️ Démarrage immédiat" if starting else "➕ Ajouté à la file")
    embed.add_field(name="Source", value=track.get("source", "YouTube"), inline=True)
    embed.add_field(name="Durée", value=_format_duration(track.get("duration")), inline=True)
    embed.add_field(name="Position", value=f"#{position}", inline=True)

    thumb = track.get("thumbnail")
    if thumb:
        embed.set_thumbnail(url=thumb)

    return embed


async def disable_previous_controls(guild_id: str):
    entry = LAST_NOW_PLAYING_MSG.pop(guild_id, None)
    if not entry:
        return
    msg, view = entry
    view.disable_all()
    try:
        await msg.edit(view=view)
    except discord.HTTPException:
        pass


class PlayerControlsView(discord.ui.View):
    def __init__(self, guild_id: str):
        super().__init__(timeout=None)
        self.guild_id = guild_id

    def disable_all(self):
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True

    @discord.ui.button(label="Pause", style=discord.ButtonStyle.secondary, emoji="⏸️", custom_id="pegasi_pause_resume")
    async def pause_resume_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        vc = interaction.guild.voice_client if interaction.guild else None
        if not vc or not vc.is_connected():
            return await interaction.response.send_message("Je ne suis pas connecté à un salon vocal.", ephemeral=True)

        if vc.is_playing():
            vc.pause()
            button.label = "Reprendre"
            button.emoji = "▶️"
            await interaction.response.edit_message(view=self)
        elif vc.is_paused():
            vc.resume()
            button.label = "Pause"
            button.emoji = "⏸️"
            await interaction.response.edit_message(view=self)
        else:
            await interaction.response.send_message("Aucune lecture active à mettre en pause.", ephemeral=True)

    @discord.ui.button(label="Passer", style=discord.ButtonStyle.primary, emoji="⏭️", custom_id="pegasi_skip")
    async def skip_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
            await interaction.response.send_message("⏭️ Morceau passé.", ephemeral=True)
        else:
            await interaction.response.send_message("Aucune musique en cours.", ephemeral=True)

    @discord.ui.button(label="Stop", style=discord.ButtonStyle.danger, emoji="⏹️", custom_id="pegasi_stop")
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild_id = str(interaction.guild_id)
        STOPPED_GUILDS.add(guild_id)
        if guild_id in SONG_QUEUES:
            SONG_QUEUES[guild_id].clear()
        cleanup_process(guild_id)

        self.disable_all()
        await interaction.response.edit_message(view=self)

        vc = interaction.guild.voice_client if interaction.guild else None
        if vc and vc.is_connected():
            if vc.is_playing() or vc.is_paused():
                vc.stop()
            await vc.disconnect()


# ---------- Fonctions Spotify (sans API officielle) ----------

SPOTIFY_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
}


def get_spotify_track_title(url: str) -> str:
    match = re.search(SPOTIFY_TRACK_REGEX, url)
    if not match:
        return url

    track_id = match.group(1)
    clean_url = f"https://open.spotify.com/track/{track_id}"
    resp = HTTP.get(clean_url, headers=SPOTIFY_HEADERS, timeout=10)
    resp.raise_for_status()

    title_match = re.search(r'<meta\s+property=["\']og:title["\']\s+content=["\']([^"\']+)["\']', resp.text)
    desc_match = re.search(r'<meta\s+property=["\']og:description["\']\s+content=["\']([^"\']+)["\']', resp.text)

    if title_match:
        title = html.unescape(title_match.group(1)).strip()
        if desc_match:
            desc = html.unescape(desc_match.group(1)).strip()
            artist = desc.split(" · ")[0].strip()
            if artist and artist.lower() != title.lower():
                return f"{title} - {artist}"
        return title

    return url


def _extract_tracks_from_next_data(data: dict) -> list[str]:
    """Extrait uniquement les pistes d'une playlist (évite l'en-tête de la playlist)."""
    found: list[str] = []

    def parse_track_item(item: dict) -> str | None:
        if not isinstance(item, dict):
            return None
        # Certains objets enveloppent la piste dans {"track": {...}}
        if isinstance(item.get("track"), dict):
            item = item["track"]

        title = item.get("title") or item.get("name")
        if not isinstance(title, str) or not title.strip():
            return None
        title = html.unescape(title).strip()

        subtitle = item.get("subtitle")
        if isinstance(subtitle, str) and subtitle.strip():
            artist = html.unescape(subtitle).strip()
            if artist.lower() != "spotify":
                return f"{title} - {artist}"
            return None

        artists = item.get("artists")
        if isinstance(artists, list):
            names = [
                html.unescape(a["name"]).strip()
                for a in artists
                if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip()
            ]
            if names:
                return f"{title} - {', '.join(names)}"

        return None

    def walk(node):
        if isinstance(node, dict):
            # Cible explicitement les listes de pistes (trackList / tracks / items)
            for key in ("trackList", "tracks", "items"):
                val = node.get(key)
                if isinstance(val, list) and len(val) > 0:
                    parsed = [p for p in (parse_track_item(entry) for entry in val) if p]
                    if len(parsed) >= 2 or (len(parsed) == 1 and key == "trackList"):
                        found.extend(parsed)
                        return

            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)

    seen: set[str] = set()
    unique_tracks: list[str] = []
    for item in found:
        if item not in seen:
            seen.add(item)
            unique_tracks.append(item)
    return unique_tracks


def get_spotify_playlist_tracks(url: str) -> list[str]:
    match = re.search(SPOTIFY_PLAYLIST_REGEX, url)
    if not match:
        return []

    playlist_id = match.group(1)
    embed_url = f"https://open.spotify.com/embed/playlist/{playlist_id}"
    resp = HTTP.get(embed_url, headers=SPOTIFY_HEADERS, timeout=10)
    resp.raise_for_status()

    script_match = re.search(
        r'<script\s+id=["\']__NEXT_DATA__["\']\s+type=["\']application/json["\']>(.*?)</script>',
        resp.text,
        flags=re.DOTALL,
    )
    if script_match:
        data = json.loads(script_match.group(1))
        tracks = _extract_tracks_from_next_data(data)
        if tracks:
            return tracks

    return []


# ---------- Résolution & lecture audio via pipe yt-dlp ----------

def _extract_selected_audio_meta(info: dict) -> tuple[str | None, float | None]:
    """Récupère le bitrate audio (abr) et le codec audio (acodec) du format sélectionné."""
    acodec = info.get("acodec")
    abr = info.get("abr") or info.get("tbr")

    requested = info.get("requested_formats") or []
    for fmt in requested:
        if fmt.get("acodec") and fmt.get("acodec") != "none":
            acodec = fmt.get("acodec")
            abr = fmt.get("abr") or fmt.get("tbr") or abr
            break

    return acodec, abr


def get_video_info(query: str) -> dict:
    info = ytdl.extract_info(query, download=False)
    if not info:
        raise RuntimeError(f"Aucun résultat pour '{query}'")
    if "entries" in info:
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise RuntimeError(f"Aucune entrée vidéo pour '{query}'")
        info = entries[0]

    acodec, abr = _extract_selected_audio_meta(info)

    return {
        "query": query,
        "title": info.get("title") or query,
        "webpage_url": info.get("webpage_url") or query,
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "source": "YouTube",
        "acodec": acodec,
        "abr": abr,
    }


def cleanup_process(guild_id: str):
    proc = ACTIVE_PROCESSES.pop(guild_id, None)
    if proc and proc.poll() is None:
        proc.kill()


async def play_next_song(voice_client: discord.VoiceClient, guild_id: str, channel: discord.abc.Messageable):
    cleanup_process(guild_id)
    await disable_previous_controls(guild_id)

    if guild_id in STOPPED_GUILDS:
        return

    if not voice_client or not voice_client.is_connected():
        return

    queue = SONG_QUEUES.get(guild_id)
    if not queue:
        if channel:
            await channel.send("📭 File d'attente terminée.")
        return

    track = queue.popleft()
    next_track = queue[0] if queue else None

    if not track.get("resolved"):
        try:
            meta = await asyncio.to_thread(get_video_info, track["query"])
            track.update(meta)
            track["resolved"] = True
        except Exception as e:
            print(f"Erreur recherche ({track.get('query')}):", e)
            if channel:
                await channel.send(f"⚠️ Impossible de trouver **{track.get('query')}**, passage au suivant...")
            await play_next_song(voice_client, guild_id, channel)
            return

    ytdlp_cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "-f",
        AUDIO_FORMAT_SELECTOR,
        "-o",
        "-",
        "--quiet",
        "--no-warnings",
        "--no-playlist",
        "--source-address",
        "0.0.0.0",
        track["webpage_url"],
    ]

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    ytdlp_proc = subprocess.Popen(
        ytdlp_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    ACTIVE_PROCESSES[guild_id] = ytdlp_proc

    # Pré-buffer de 3 secondes pour laisser yt-dlp alimenter le pipe avant de démarrer
    await asyncio.sleep(PREBUFFER_SECONDS)

    if guild_id in STOPPED_GUILDS or not voice_client.is_connected():
        cleanup_process(guild_id)
        return

    if ytdlp_proc.poll() is not None and ytdlp_proc.stdout.peek(1) == b"":
        cleanup_process(guild_id)
        await play_next_song(voice_client, guild_id, channel)
        return

    source = discord.FFmpegPCMAudio(
        ytdlp_proc.stdout,
        pipe=True,
        before_options="-probesize 64k -analyzeduration 100000",
        options="-vn",
    )

    def after_playing(error):
        if error:
            print("Erreur FFmpeg:", error)
        cleanup_process(guild_id)
        if guild_id in STOPPED_GUILDS:
            return
        asyncio.run_coroutine_threadsafe(
            play_next_song(voice_client, guild_id, channel),
            bot.loop,
        )

    voice_client.play(source, after=after_playing)
    if channel:
        view = PlayerControlsView(guild_id)
        msg = await channel.send(embed=_build_now_playing_embed(track, next_track), view=view)
        LAST_NOW_PLAYING_MSG[guild_id] = (msg, view)


# ---------- Événements & commandes slash ----------

@bot.event
async def on_ready():
    if GUILD_ID:
        guild = discord.Object(id=GUILD_ID)
        bot.tree.clear_commands(guild=guild)
        await bot.tree.sync(guild=guild)
    await bot.tree.sync()
    print(f"Bot prêt : {bot.user} (Slash commands synchronisées)")


@bot.tree.command(name="pegasiplay", description="Play a song or add it to the queue.")
@app_commands.describe(song_query="Mots-clés de recherche, lien YouTube ou lien Spotify")
async def pegasiplay(interaction: discord.Interaction, song_query: str):
    await interaction.response.defer()

    voice_channel = getattr(interaction.user.voice, "channel", None)
    if voice_channel is None:
        return await interaction.followup.send("Tu dois être connecté à un salon vocal.")

    voice_client = interaction.guild.voice_client
    if voice_client is None:
        voice_client = await voice_channel.connect()
    elif voice_channel != voice_client.channel:
        await voice_client.move_to(voice_channel)

    guild_id = str(interaction.guild_id)
    STOPPED_GUILDS.discard(guild_id)
    queue = SONG_QUEUES.setdefault(guild_id, deque())
    query_text = song_query.strip()

    # --- 1. SPOTIFY PLAYLIST ---
    if re.search(SPOTIFY_PLAYLIST_REGEX, query_text):
        try:
            tracks = await asyncio.to_thread(get_spotify_playlist_tracks, query_text)
        except Exception as e:
            print("Spotify playlist error:", e)
            return await interaction.followup.send("Impossible de lire la playlist Spotify.")

        if not tracks:
            return await interaction.followup.send(
                "Impossible d'extraire les pistes de cette playlist Spotify sans API (page dynamique ou playlist privée)."
            )

        for track_title in tracks:
            queue.append({
                "query": track_title,
                "title": track_title,
                "source": "Spotify → YouTube",
                "resolved": False,
            })

        embed = discord.Embed(
            title=f"{len(tracks)} titres ajoutés à la file",
            description=f"Premier titre : **{tracks[0]}**",
            color=discord.Color.brand_green(),
        )
        embed.set_author(name="📃 Playlist Spotify")
        await interaction.followup.send(embed=embed)

        if not voice_client.is_playing() and not voice_client.is_paused():
            await play_next_song(voice_client, guild_id, interaction.channel)
        return

    # --- 2. SPOTIFY TRACK UNIQUE ---
    if re.search(SPOTIFY_TRACK_REGEX, query_text):
        try:
            query_text = await asyncio.to_thread(get_spotify_track_title, query_text)
        except Exception as e:
            print("Spotify track error:", e)
            return await interaction.followup.send("Impossible de lire ce lien Spotify.")

    # --- 3. RECHERCHE YOUTUBE OU LIEN DIRECT ---
    try:
        track = await asyncio.to_thread(get_video_info, query_text)
        track["resolved"] = True
    except Exception as e:
        print("Resolution error:", e)
        return await interaction.followup.send("Aucun résultat audio trouvé pour cette requête.")

    is_busy = voice_client.is_playing() or voice_client.is_paused()
    queue.append(track)

    queued_embed = _build_queued_embed(
        track,
        position=len(queue),
        starting=not is_busy,
    )
    await interaction.followup.send(embed=queued_embed)

    if not is_busy:
        await play_next_song(voice_client, guild_id, interaction.channel)


@bot.tree.command(name="pegasiskip", description="Skip the current song.")
async def pegasiskip(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if voice_client and (voice_client.is_playing() or voice_client.is_paused()):
        voice_client.stop()
        await interaction.response.send_message("⏭️ Morceau passé.")
    else:
        await interaction.response.send_message("Aucune musique en cours.", ephemeral=True)


@bot.tree.command(name="pegasistop", description="Stop playback and clear the queue.")
async def pegasistop(interaction: discord.Interaction):
    guild_id = str(interaction.guild_id)
    STOPPED_GUILDS.add(guild_id)
    if guild_id in SONG_QUEUES:
        SONG_QUEUES[guild_id].clear()

    cleanup_process(guild_id)
    await disable_previous_controls(guild_id)

    voice_client = interaction.guild.voice_client
    if voice_client:
        if voice_client.is_playing() or voice_client.is_paused():
            voice_client.stop()
        await voice_client.disconnect()
        await interaction.response.send_message("⏹️ Déconnecté et file vidée.")
    else:
        await interaction.response.send_message("Je ne suis pas connecté en vocal.", ephemeral=True)


@bot.tree.command(name="pegasiqueue", description="Show the next songs in the queue.")
async def pegasiqueue(interaction: discord.Interaction):
    guild_id = str(interaction.guild_id)
    queue = SONG_QUEUES.get(guild_id)

    if not queue:
        return await interaction.response.send_message("La file d'attente est vide.", ephemeral=True)

    lines = []
    for i, item in enumerate(list(queue)[:10], start=1):
        dur = _format_duration(item.get("duration"))
        dur_str = f" `[{dur}]`" if dur != "—" else ""
        lines.append(f"**{i}.** {item.get('title', item.get('query'))}{dur_str}")

    extra = f"\n*...et {len(queue) - 10} autres titres.*" if len(queue) > 10 else ""
    embed = discord.Embed(
        title=f"File d'attente ({len(queue)} titre{'s' if len(queue) > 1 else ''})",
        description="\n".join(lines) + extra,
        color=discord.Color.blurple(),
    )
    await interaction.response.send_message(embed=embed)


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN introuvable dans le fichier .env")
    bot.run(DISCORD_TOKEN)
