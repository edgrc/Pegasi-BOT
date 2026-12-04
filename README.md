# PegasiBot (Discord Music Bot)

Bot musical Discord en Python (`MusicBot.py`) fonctionnant en local ou sur serveur dédié, avec lecture audio via pipe `yt-dlp` -> `FFmpegPCMAudio`, embeds Discord, boutons de contrôle et extraction des pistes/playlists Spotify **sans API Spotify**.

## Fonctionnalités

* **Lecture audio via pipe (`yt-dlp` -> FFmpeg)** : `yt-dlp` envoie le flux audio vers `stdout` (`-o -`) et FFmpeg le transmet au salon vocal (`pipe=True`), avec pré-buffer (`PREBUFFER_SECONDS`) et sélection prioritaire des flux audio haut débit (`abr>=160`).
* **Support Spotify sans API** :
  * **Track** : extraction du titre et de l'artiste via les balises `<meta>` (`og:title` / `og:description`) de la page publique, puis recherche YouTube.
  * **Playlist** : extraction des titres depuis l'embed Spotify (`__NEXT_DATA__`), ajoutés en file d'attente puis résolus sur YouTube.
* **Interface Discord** : embeds détaillés (*Lecture en cours*, *Ajouté à la file*, *Playlist Spotify*, *File d'attente*) et boutons interactifs **Pause / Reprendre**, **Passer** et **Stop** (automatiquement désactivés sur l'ancien message à chaque changement de piste ou arrêt).

## Prérequis

* **Python 3.12** (environnement virtuel `.venv` recommandé)
* **FFmpeg** installé et accessible dans le `PATH`
* **Runtime JavaScript** (ex. **Deno**) pour la résolution des challenges JS YouTube par `yt-dlp`
* Dépendances Python (`requirements.txt`) :
  * `discord.py[voice]`
  * `davey>=0.1.0,<0.2.0`  `  Vraiment important pour être à jour. Si le son ne semble pas marcher c'est que la version n'est pas bonne.    `
  * `yt-dlp[default]`
  * `PyNaCl`
  * `python-dotenv`
  * `requests`

## Installation & Configuration

1. Créer et activer l'environnement virtuel :
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -U -r requirements.txt
