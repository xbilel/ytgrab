"""
ytgrab — un seul fichier, backend + interface intégrée.

Lancement :
    pip install -r requirements.txt
    python app.py

Puis ouvre http://127.0.0.1:8000 — tout est servi depuis ce seul process
(l'API et la page HTML/CSS/JS, embarquée ci-dessous en tant que chaîne).

Nécessite ffmpeg installé sur la machine (merge video+audio, extraction mp3).
Fonctionne avec n'importe quel site pris en charge par yt-dlp (YouTube,
Vimeo, Twitter/X, Twitch, SoundCloud, etc.) — rien n'est codé en dur pour
un site en particulier.
"""

import os
import uuid
import shutil
import zipfile
from pathlib import Path
from typing import Optional, List

import yt_dlp
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(exist_ok=True)

app = FastAPI(title="ytgrab")


# ============================================================
#  SCHÉMAS
# ============================================================

class InfoRequest(BaseModel):
    url: str
    noplaylist: bool = False


class DownloadRequest(BaseModel):
    url: str
    mode: str  # "video" ou "audio"
    format_id: Optional[str] = None


class PlaylistDownloadRequest(BaseModel):
    urls: List[str]
    mode: str


# ============================================================
#  HELPERS
# ============================================================

def human_size(num_bytes):
    if not num_bytes:
        return None
    for unit in ["o", "Ko", "Mo", "Go"]:
        if num_bytes < 1024:
            return f"{num_bytes:.0f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} To"


def _cleanup_file(path: Path):
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass


def _cleanup_dir(path: Path):
    shutil.rmtree(path, ignore_errors=True)


# ============================================================
#  API
# ============================================================

@app.post("/api/info")
def get_info(req: InfoRequest):
    flat_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": True,
        "noplaylist": req.noplaylist,
    }
    try:
        with yt_dlp.YoutubeDL(flat_opts) as ydl:
            info = ydl.extract_info(req.url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise HTTPException(status_code=400, detail=f"Impossible de lire cette URL : {e}")
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    if info is None:
        raise HTTPException(status_code=400, detail="Aucune information trouvée pour cette URL")

    if info.get("_type") == "playlist":
        entries = []
        for e in info.get("entries", []):
            if not e:
                continue
            entry_url = e.get("webpage_url") or e.get("url")
            entries.append({
                "id": e.get("id"),
                "title": e.get("title") or entry_url,
                "url": entry_url,
                "duration": e.get("duration"),
            })
        return {
            "type": "playlist",
            "playlist_title": info.get("title") or "Playlist",
            "count": len(entries),
            "entries": entries,
            "extractor": info.get("extractor_key") or info.get("extractor"),
        }

    full_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(full_opts) as ydl:
            info = ydl.extract_info(req.url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise HTTPException(status_code=400, detail=f"Impossible de lire cette URL : {e}")

    formats = []
    for f in info.get("formats", []) or []:
        has_video = f.get("vcodec") not in (None, "none")
        has_audio = f.get("acodec") not in (None, "none")
        if not has_video and not has_audio:
            continue
        formats.append({
            "format_id": f.get("format_id"),
            "ext": f.get("ext"),
            "resolution": f.get("resolution") or f.get("format_note") or "audio",
            "fps": f.get("fps"),
            "vcodec": f.get("vcodec"),
            "acodec": f.get("acodec"),
            "abr": f.get("abr"),
            "filesize_h": human_size(f.get("filesize") or f.get("filesize_approx")),
            "has_video": has_video,
            "has_audio": has_audio,
        })

    return {
        "type": "video",
        "title": info.get("title"),
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "webpage_url": info.get("webpage_url"),
        "extractor": info.get("extractor_key") or info.get("extractor"),
        "formats": formats,
    }


@app.post("/api/download")
def download(req: DownloadRequest, background_tasks: BackgroundTasks):
    job_id = uuid.uuid4().hex
    outtmpl = str(DOWNLOAD_DIR / f"{job_id}.%(ext)s")

    if req.mode == "audio":
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
    else:
        fmt = f"{req.format_id}+bestaudio/best" if req.format_id else "bv*+ba/best"
        ydl_opts = {
            "format": fmt,
            "outtmpl": outtmpl,
            "merge_output_format": "mp4",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([req.url])
    except yt_dlp.utils.DownloadError as e:
        raise HTTPException(status_code=400, detail=f"Échec du téléchargement : {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    produced = None
    for fname in os.listdir(DOWNLOAD_DIR):
        if fname.startswith(job_id):
            produced = DOWNLOAD_DIR / fname
            break

    if not produced or not produced.exists():
        raise HTTPException(status_code=500, detail="Fichier introuvable après téléchargement")

    background_tasks.add_task(_cleanup_file, produced)

    ext = produced.suffix.lstrip(".")
    download_name = f"video.{ext}" if req.mode == "video" else f"audio.{ext}"

    return FileResponse(
        path=produced,
        filename=download_name,
        media_type="application/octet-stream",
        background=background_tasks,
    )


@app.post("/api/download-playlist")
def download_playlist(req: PlaylistDownloadRequest, background_tasks: BackgroundTasks):
    if not req.urls:
        raise HTTPException(status_code=400, detail="Aucune vidéo sélectionnée")

    job_id = uuid.uuid4().hex
    job_dir = DOWNLOAD_DIR / job_id
    job_dir.mkdir()

    failures = []

    for idx, url in enumerate(req.urls, start=1):
        outtmpl = str(job_dir / f"{idx:02d} - %(title).80s.%(ext)s")

        if req.mode == "audio":
            ydl_opts = {
                "format": "bestaudio/best",
                "outtmpl": outtmpl,
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }],
            }
        else:
            ydl_opts = {
                "format": "bv*+ba/best",
                "outtmpl": outtmpl,
                "merge_output_format": "mp4",
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
            }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
        except Exception as e:
            failures.append(f"{url} : {e}")
            continue

    files = list(job_dir.iterdir())
    if not files:
        _cleanup_dir(job_dir)
        detail = "Aucun fichier n'a pu être téléchargé."
        if failures:
            detail += " Détails : " + " | ".join(failures[:5])
        raise HTTPException(status_code=500, detail=detail)

    zip_path = DOWNLOAD_DIR / f"{job_id}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, arcname=f.name)

    _cleanup_dir(job_dir)
    background_tasks.add_task(_cleanup_file, zip_path)

    return FileResponse(
        path=zip_path,
        filename="playlist.zip",
        media_type="application/zip",
        background=background_tasks,
    )


# ============================================================
#  INTERFACE (HTML/CSS/JS embarqué)
# ============================================================
# API_BASE = "" -> les appels fetch() utilisent des chemins relatifs, donc
# ça marche peu importe le port/host sur lequel tu lances le serveur.

HTML_PAGE = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ytgrab</title>
<style>
  :root{
    --bg: #0f1113;
    --bg-panel: #16191c;
    --line: #262b2f;
    --text: #e8e6e1;
    --text-dim: #8b9096;
    --accent: #baff29;
    --accent-dim: #7a9e1e;
    --mono: "SF Mono", "JetBrains Mono", Consolas, monospace;
    --sans: -apple-system, "Inter", "Segoe UI", sans-serif;
  }
  *{box-sizing:border-box;}
  body{
    margin:0; background:var(--bg); color:var(--text);
    font-family:var(--sans); min-height:100vh;
    padding: 48px 20px 80px;
  }
  .wrap{max-width:720px; margin:0 auto;}

  header{margin-bottom:36px;}
  .logo{
    font-family:var(--mono); font-size:14px; color:var(--accent);
    letter-spacing:.12em; text-transform:uppercase; margin-bottom:6px;
  }
  h1{font-size:28px; font-weight:600; margin:0 0 8px; letter-spacing:-.01em;}
  .sub{color:var(--text-dim); font-size:14px; line-height:1.5; max-width:52ch;}

  .bar{display:flex; gap:8px; margin: 28px 0 8px;}
  input[type=text]{
    flex:1; background:var(--bg-panel); border:1px solid var(--line);
    color:var(--text); font-family:var(--mono); font-size:14px;
    padding:14px 16px; border-radius:6px; outline:none;
    transition:border-color .15s;
  }
  input[type=text]:focus{border-color:var(--accent);}
  input[type=text]::placeholder{color:#565b60;}

  button{
    font-family:var(--sans); font-weight:600; font-size:14px;
    border:none; border-radius:6px; padding:14px 22px; cursor:pointer;
    transition:opacity .15s, transform .1s;
  }
  button:active{transform:scale(.98);}
  button:disabled{opacity:.4; cursor:default;}
  .btn-primary{background:var(--accent); color:#0f1113;}
  .btn-primary:hover:not(:disabled){opacity:.88;}
  .btn-ghost{background:transparent; color:var(--text); border:1px solid var(--line);}
  .btn-ghost:hover:not(:disabled){border-color:var(--text-dim);}
  .btn-small{padding:8px 14px; font-size:12.5px;}

  #status{
    font-family:var(--mono); font-size:12.5px; color:var(--text-dim);
    min-height:18px; margin-bottom:24px;
  }
  #status.error{color:#ff6b6b;}

  #videoResult, #playlistResult{display:none;}

  .meta{
    display:flex; gap:16px; padding:18px; background:var(--bg-panel);
    border:1px solid var(--line); border-radius:8px; margin-bottom:22px;
  }
  .meta img{width:120px; height:68px; object-fit:cover; border-radius:4px; flex-shrink:0;}
  .meta-info{min-width:0;}
  .meta-title{font-weight:600; font-size:15px; margin-bottom:4px; line-height:1.35;
    display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden;}
  .meta-sub{font-family:var(--mono); font-size:12px; color:var(--text-dim);}
  .extractor-tag{
    display:inline-block; margin-top:6px; font-family:var(--mono); font-size:10.5px;
    color:var(--accent-dim); border:1px solid var(--line); border-radius:4px;
    padding:2px 6px; text-transform:uppercase; letter-spacing:.05em;
  }

  .section-label{
    font-family:var(--mono); font-size:11px; letter-spacing:.1em; text-transform:uppercase;
    color:var(--accent-dim); margin: 22px 0 10px;
  }

  .mode-toggle{display:flex; gap:8px; margin-bottom:18px;}
  .mode-toggle button{flex:1;}
  .mode-toggle button.active{background:var(--accent); color:#0f1113;}
  .mode-toggle button:not(.active){background:var(--bg-panel); color:var(--text-dim); border:1px solid var(--line);}

  .quick-row{display:flex; gap:8px; margin-bottom:22px;}
  .quick-row button{flex:1;}

  table{width:100%; border-collapse:collapse; font-size:13px;}
  thead th{
    text-align:left; font-family:var(--mono); font-weight:500; font-size:11px;
    color:var(--text-dim); text-transform:uppercase; letter-spacing:.06em;
    padding:8px 10px; border-bottom:1px solid var(--line);
  }
  tbody td{padding:9px 10px; border-bottom:1px solid var(--line); font-family:var(--mono); font-size:12.5px;}
  tbody tr{cursor:pointer; transition:background .1s;}
  tbody tr:hover{background:var(--bg-panel);}
  tbody tr.selected{background:rgba(186,255,41,.08); box-shadow:inset 2px 0 0 var(--accent);}
  .res-cell{color:var(--text);}
  .dim{color:var(--text-dim);}

  .pl-header{
    display:flex; justify-content:space-between; align-items:center; margin-bottom:14px;
  }
  .pl-count{font-family:var(--mono); font-size:12px; color:var(--text-dim);}
  .pl-list{
    max-height:340px; overflow-y:auto; border:1px solid var(--line); border-radius:8px;
    margin-bottom:18px;
  }
  .pl-item{
    display:flex; align-items:center; gap:12px; padding:10px 14px;
    border-bottom:1px solid var(--line); font-size:13px;
  }
  .pl-item:last-child{border-bottom:none;}
  .pl-item input[type=checkbox]{
    width:16px; height:16px; accent-color:var(--accent); flex-shrink:0; cursor:pointer;
  }
  .pl-item-idx{font-family:var(--mono); color:var(--text-dim); font-size:11px; width:24px; flex-shrink:0;}
  .pl-item-title{flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
  .pl-item-dur{font-family:var(--mono); color:var(--text-dim); font-size:11px; flex-shrink:0;}

  footer{margin-top:56px; font-size:11.5px; color:#565b60; font-family:var(--mono); line-height:1.6;}
  footer code{color:var(--text-dim);}

  @media (max-width:520px){
    .bar{flex-direction:column;}
    .meta img{width:88px; height:50px;}
  }
</style>
</head>
<body>
<div class="wrap">

  <header>
    <div class="logo">ytgrab</div>
    <h1>Colle un lien, récupère le fichier.</h1>
    <div class="sub">Marche avec n'importe quel site pris en charge par yt-dlp (YouTube, Vimeo, Twitter/X, Twitch, SoundCloud…). Une playlist est détectée automatiquement.</div>
  </header>

  <div class="bar">
    <input type="text" id="urlInput" placeholder="https://..." autocomplete="off">
    <button class="btn-primary" id="analyzeBtn">Analyser</button>
  </div>
  <div id="status"></div>

  <div id="videoResult">
    <div class="meta">
      <img id="thumb" src="" alt="">
      <div class="meta-info">
        <div class="meta-title" id="title"></div>
        <div class="meta-sub" id="duration"></div>
        <div class="extractor-tag" id="extractorTag"></div>
      </div>
    </div>

    <div id="backToPlaylistRow" style="display:none; margin-bottom:18px;">
      <button class="btn-ghost btn-small" id="backToPlaylistBtn">&larr; Revenir à la playlist</button>
    </div>

    <div class="section-label">Téléchargement rapide</div>
    <div class="quick-row">
      <button class="btn-primary" id="bestVideoBtn">Meilleure vidéo (mp4)</button>
      <button class="btn-ghost" id="audioOnlyBtn">Audio seul (mp3)</button>
    </div>

    <div class="section-label">Ou choisis une piste vidéo précise</div>
    <table>
      <thead><tr><th>Résolution</th><th>Codec</th><th>fps</th><th>Taille</th></tr></thead>
      <tbody id="formatsBody"></tbody>
    </table>
    <div class="quick-row" style="margin-top:16px;">
      <button class="btn-primary" id="downloadSelectedBtn" disabled>Télécharger la piste sélectionnée</button>
    </div>
  </div>

  <div id="playlistResult">
    <div class="meta">
      <div class="meta-info">
        <div class="meta-title" id="plTitle"></div>
        <div class="meta-sub" id="plExtractorTag" class="extractor-tag"></div>
      </div>
    </div>

    <div class="mode-toggle">
      <button class="active" id="modePlaylistBtn">Playlist complète</button>
      <button id="modeSingleBtn">Juste cette vidéo</button>
    </div>

    <div class="pl-header">
      <div class="pl-count" id="plCount"></div>
      <button class="btn-ghost btn-small" id="toggleAllBtn">Tout désélectionner</button>
    </div>
    <div class="pl-list" id="plList"></div>

    <div class="section-label">Télécharger la sélection (.zip)</div>
    <div class="quick-row">
      <button class="btn-primary" id="plVideoBtn">En vidéo (mp4)</button>
      <button class="btn-ghost" id="plAudioBtn">En audio (mp3)</button>
    </div>
  </div>

  <footer>
    Serveur : <code>python app.py</code>, puis reste sur cette page.<br>
    Usage personnel uniquement — respecte les droits d'auteur et les CGU des plateformes.
  </footer>

</div>

<script>
const API = "";

const urlInput = document.getElementById("urlInput");
const analyzeBtn = document.getElementById("analyzeBtn");
const statusEl = document.getElementById("status");
const videoResult = document.getElementById("videoResult");
const playlistResult = document.getElementById("playlistResult");

let currentUrl = null;
let selectedFormatId = null;
let playlistEntries = [];
let originalPlaylistUrl = null;

function setStatus(msg, isError=false){
  statusEl.textContent = msg || "";
  statusEl.className = isError ? "error" : "";
}

function fmtDuration(sec){
  if(!sec) return "";
  const m = Math.floor(sec/60), s = Math.floor(sec%60);
  return `${m}:${s.toString().padStart(2,"0")}`;
}

analyzeBtn.addEventListener("click", () => runAnalyze(urlInput.value.trim(), false));
urlInput.addEventListener("keydown", e => { if(e.key === "Enter") runAnalyze(urlInput.value.trim(), false); });

async function runAnalyze(url, noplaylist){
  if(!url){ setStatus("Colle une URL d'abord.", true); return; }

  currentUrl = url;
  videoResult.style.display = "none";
  playlistResult.style.display = "none";
  analyzeBtn.disabled = true;
  setStatus("Analyse en cours…");

  try{
    const res = await fetch(`${API}/api/info`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({url, noplaylist})
    });
    const data = await res.json();
    if(!res.ok) throw new Error(data.detail || "Erreur inconnue");

    if(data.type === "playlist"){
      renderPlaylist(data, url);
    } else {
      renderVideo(data, noplaylist);
    }
    setStatus("");
  } catch(err){
    setStatus(err.message, true);
  } finally {
    analyzeBtn.disabled = false;
  }
}

function renderVideo(data, cameFromPlaylist){
  document.getElementById("title").textContent = data.title || "(sans titre)";
  document.getElementById("duration").textContent = fmtDuration(data.duration);
  const tag = document.getElementById("extractorTag");
  tag.textContent = data.extractor || "";
  tag.style.display = data.extractor ? "inline-block" : "none";

  const thumb = document.getElementById("thumb");
  if(data.thumbnail){ thumb.src = data.thumbnail; thumb.style.display = "block"; }
  else { thumb.style.display = "none"; }

  document.getElementById("backToPlaylistRow").style.display = cameFromPlaylist && originalPlaylistUrl ? "block" : "none";

  const body = document.getElementById("formatsBody");
  body.innerHTML = "";
  selectedFormatId = null;
  document.getElementById("downloadSelectedBtn").disabled = true;

  const videoFormats = (data.formats || []).filter(f => f.has_video);
  videoFormats.forEach(f => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="res-cell">${f.resolution || "?"}</td>
      <td class="dim">${f.vcodec === "none" ? "-" : f.vcodec}</td>
      <td class="dim">${f.fps || "-"}</td>
      <td class="dim">${f.filesize_h || "?"}</td>
    `;
    tr.addEventListener("click", () => {
      document.querySelectorAll("#formatsBody tr").forEach(r => r.classList.remove("selected"));
      tr.classList.add("selected");
      selectedFormatId = f.format_id;
      document.getElementById("downloadSelectedBtn").disabled = false;
    });
    body.appendChild(tr);
  });

  videoResult.style.display = "block";
}

document.getElementById("backToPlaylistBtn").addEventListener("click", () => {
  if(originalPlaylistUrl) runAnalyze(originalPlaylistUrl, false);
});

async function triggerDownload(mode, formatId){
  setStatus(mode === "audio" ? "Extraction audio en cours…" : "Téléchargement en cours…");
  try{
    const res = await fetch(`${API}/api/download`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({url: currentUrl, mode, format_id: formatId || null})
    });
    if(!res.ok){
      const data = await res.json().catch(()=>({}));
      throw new Error(data.detail || "Échec du téléchargement");
    }
    await triggerBlobSave(res, mode === "audio" ? "audio.mp3" : "video.mp4");
    setStatus("Terminé ✓");
  } catch(err){
    setStatus(err.message, true);
  }
}

document.getElementById("bestVideoBtn").addEventListener("click", () => triggerDownload("video", null));
document.getElementById("audioOnlyBtn").addEventListener("click", () => triggerDownload("audio", null));
document.getElementById("downloadSelectedBtn").addEventListener("click", () => triggerDownload("video", selectedFormatId));

function renderPlaylist(data, url){
  originalPlaylistUrl = url;
  playlistEntries = data.entries || [];

  document.getElementById("plTitle").textContent = data.playlist_title || "Playlist";
  const tag = document.getElementById("plExtractorTag");
  tag.textContent = data.extractor || "";

  document.getElementById("plCount").textContent = `${playlistEntries.length} vidéo${playlistEntries.length > 1 ? "s" : ""}`;

  const list = document.getElementById("plList");
  list.innerHTML = "";
  playlistEntries.forEach((e, i) => {
    const row = document.createElement("label");
    row.className = "pl-item";
    row.innerHTML = `
      <input type="checkbox" checked data-idx="${i}">
      <span class="pl-item-idx">${(i+1).toString().padStart(2,"0")}</span>
      <span class="pl-item-title">${e.title || e.url}</span>
      <span class="pl-item-dur">${fmtDuration(e.duration)}</span>
    `;
    list.appendChild(row);
  });

  document.getElementById("modePlaylistBtn").classList.add("active");
  document.getElementById("modeSingleBtn").classList.remove("active");

  playlistResult.style.display = "block";
}

document.getElementById("modeSingleBtn").addEventListener("click", () => {
  runAnalyze(originalPlaylistUrl, true);
});
document.getElementById("modePlaylistBtn").addEventListener("click", () => {
  if(originalPlaylistUrl) runAnalyze(originalPlaylistUrl, false);
});

let allSelected = true;
document.getElementById("toggleAllBtn").addEventListener("click", (e) => {
  allSelected = !allSelected;
  document.querySelectorAll("#plList input[type=checkbox]").forEach(cb => cb.checked = allSelected);
  e.target.textContent = allSelected ? "Tout désélectionner" : "Tout sélectionner";
});

function getSelectedUrls(){
  const checked = Array.from(document.querySelectorAll("#plList input[type=checkbox]:checked"));
  return checked.map(cb => playlistEntries[parseInt(cb.dataset.idx)].url);
}

async function triggerPlaylistDownload(mode){
  const urls = getSelectedUrls();
  if(urls.length === 0){ setStatus("Sélectionne au moins une vidéo.", true); return; }

  setStatus(`Téléchargement de ${urls.length} vidéo(s) en cours… ça peut prendre du temps, patience.`);
  try{
    const res = await fetch(`${API}/api/download-playlist`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({urls, mode})
    });
    if(!res.ok){
      const data = await res.json().catch(()=>({}));
      throw new Error(data.detail || "Échec du téléchargement");
    }
    await triggerBlobSave(res, "playlist.zip");
    setStatus("Terminé ✓ (les vidéos en échec, s'il y en a, sont ignorées)");
  } catch(err){
    setStatus(err.message, true);
  }
}

document.getElementById("plVideoBtn").addEventListener("click", () => triggerPlaylistDownload("video"));
document.getElementById("plAudioBtn").addEventListener("click", () => triggerPlaylistDownload("audio"));

async function triggerBlobSave(res, fallbackName){
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : fallbackName;

  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index():
    return HTML_PAGE


# ============================================================
#  LANCEMENT DIRECT : python app.py
# ============================================================

if __name__ == "__main__":
    import uvicorn
    # PORT est fourni automatiquement par les plateformes d'hébergement
    # (Render, Railway…). En local, ça retombe sur 8000.
    port = int(os.environ.get("PORT", 8000))
    host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
    print(f"ytgrab démarre sur http://{host}:{port}")
    uvicorn.run(app, host=host, port=port)
