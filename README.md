# 🎵 PegasiBot — Discord Music Bot

**PegasiBot** (`MusicBot.py`) est un bot musical Discord écrit en Python, conçu pour fonctionner en local ou sur un serveur dédié. Il assure une lecture audio haute qualité en streaming direct via pipe (`yt-dlp` -> `FFmpeg`), une interface moderne avec embeds et boutons interactifs, ainsi que la prise en charge des liens **Spotify sans clé d'API**.

---

## ✨ Fonctionnalités

* **Lecture audio en streaming direct (Pipe)** : `yt-dlp` redirige le flux audio vers la sortie standard (`-o -`) et `FFmpegPCMAudio` le diffuse en temps réel dans le salon vocal (`pipe=True`), avec gestion du pré-buffer (`PREBUFFER_SECONDS`) et sélection prioritaire des flux haut débit (`abr>=160`).
* **Support Spotify sans API officielle** :
  * **Piste unique (Track)** : Récupération automatique du titre et de l'artiste via les métadonnées publiques (`og:title` / `og:description`), suivie d'une recherche sur YouTube.
  * **Playlist publique** : Extraction de la liste des morceaux depuis les données intégrées de l'embed Spotify (`__NEXT_DATA__`), ajout en file d'attente et résolution progressive sur YouTube.
* **Interface Discord interactive** :
  * **Embeds dynamiques** : Affichage clair pour *Lecture en cours*, *Ajouté à la file*, *Playlist Spotify* et *File d'attente*.
  * **Boutons de contrôle** : **Pause / Reprendre**, **Passer** et **Stop** intégrés directement sous le lecteur (les boutons des anciens messages sont automatiquement désactivés à chaque changement de piste ou arrêt).

---

## 🛠️ Prérequis

Avant d'installer le bot, assure-toi de disposer des éléments suivants :

1. **Python 3.12** (l'utilisation d'un environnement virtuel `.venv` est fortement recommandée).
2. **FFmpeg** installé sur le système et ajouté aux variables d'environnement (`PATH`).
3. **Un runtime JavaScript** (ex. **Deno**) installé, nécessaire à `yt-dlp` pour résoudre les challenges JS de YouTube.

### Dépendances Python (`requirements.txt`)
```text
discord.py[voice]
davey>=0.1.0,<0.2.0
yt-dlp[default]
PyNaCl
python-dotenv
requests
```
> ⚠️ **Important concernant `davey` :** Assure-toi de respecter strictement la contrainte `davey>=0.1.0,<0.2.0` (nécessaire pour le chiffrement vocal DAVE de Discord). Si le bot rejoint le vocal mais qu'aucun son ne sort, vérifie en priorité la version de ce paquet.

---

## 🚀 Installation & Configuration

### 1. Cloner le projet et créer l'environnement virtuel
Sous Windows (PowerShell) :
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -U -r requirements.txt
```

*(Sous Linux / macOS : `source .venv/bin/activate`)*

### 2. Configurer les variables d'environnement
Crée un fichier `.env` à la racine du projet et ajoutes-y le token de ton application Discord :
```env
DISCORD_TOKEN=ton_token_discord
```

### 3. Ajuster les paramètres du bot (Optionnel)
Ouvre `MusicBot.py` et vérifie/modifie les constantes suivantes selon tes besoins :
* `GUILD_ID` : L'identifiant de ton serveur Discord (pour la synchronisation rapide des commandes slash).
* `PREBUFFER_SECONDS` : Durée de mise en mémoire tampon avant le lancement de l'audio (utile pour éviter les micro-coupures).

---

## ▶️ Lancement

Une fois l'environnement virtuel activé et configuré, lance le bot avec :

```powershell
.\.venv\Scripts\python.exe MusicBot.py
```

---

## 🎮 Commandes du bot

| Commande | Description |
| :--- | :--- |
| `/pegasiplay <song_query>` | Joue un morceau ou l'ajoute à la file d'attente (accepte des mots-clés, un lien YouTube, ou un lien track/playlist Spotify public). |
| `/pegasiskip` | Passe immédiatement au morceau suivant dans la file d'attente. |
| `/pegasiqueue` | Affiche la liste des prochains morceaux en attente de lecture. |
| `/pegasistop` | Arrête la lecture, vide la file d'attente, ferme proprement le processus `yt-dlp` actif et déconnecte le bot du salon vocal. |

---

## ⚠️ Limites connues & Dépannage

* **Playlists Spotify restreintes** : Les playlists privées ou générées dynamiquement côté client (comme les *Daily Mix* ou *Radar des sorties*) n'exposent pas leurs pistes dans `__NEXT_DATA__` et ne peuvent pas être extraites sans API officielle.
* **Latence au démarrage d'une piste** : Le lancement d'un sous-processus `yt-dlp` à chaque nouveau morceau introduit un léger délai avant le début du son (particulièrement en hébergement local). Tu peux ajuster `PREBUFFER_SECONDS` dans `MusicBot.py` pour trouver le meilleur équilibre entre réactivité et stabilité.
* **Absence de son en vocal** : Vérifie que `FFmpeg` est bien reconnu dans ton terminal (`ffmpeg -version`) et que la version de `davey` est bien comprise entre `0.1.0` et `0.2.0`.

  
* **Hébergement** : Si vous décider d'héberger le bot, la plus part des sites d'hébergements gratuit sont flag par YouTube et ne vous permettrons pas d'utiliser cette méthode (https://github.com/yt-dlp/yt-dlp).
* **Methode N°1** : Héberger en local sur votre PC ou sur un server personnel.
* **Methode N°2** : Vous pouvez utiliser Soundcloud pour lire des sons mais : de nombreuses musiques officiels n'y sont pas présentes.
* **Methode N°3** : Essayer les alternatives préscrites sur le GitHub de yt-dlp (Presque impossible à faire fonctionner) : https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies
