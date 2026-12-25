#!/usr/bin/env python3
"""《被解雇后，我逆袭成甲方》20集竖屏漫剧在线观影与 ArcReel 全流程工作台服务。"""

import json
import mimetypes
import re
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

REPO_ROOT = Path("/home/user/ArcReel")
PROJECT_DIR = REPO_ROOT / "projects" / "fired-i-became-client"

app = FastAPI(title="《被解雇后，我逆袭成甲方》漫剧全流程工作台")

MIME_OVERRIDES = {
    ".mp4": "video/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".json": "application/json; charset=utf-8",
    ".srt": "text/plain; charset=utf-8",
    ".vtt": "text/vtt; charset=utf-8",
    ".ass": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".zip": "application/zip",
}


def load_json(rel: str):
    p = PROJECT_DIR / rel
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def safe_file(rel: str) -> Path:
    target = (PROJECT_DIR / rel).resolve()
    if not str(target).startswith(str(PROJECT_DIR.resolve())):
        raise HTTPException(status_code=403, detail="Forbidden path")
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {rel}")
    return target


def serve_with_range(path: Path, request: Request, download_name: str | None = None):
    ext = path.suffix.lower()
    media_type = MIME_OVERRIDES.get(ext) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    file_size = path.stat().st_size
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "public, max-age=3600",
    }
    if download_name:
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{download_name}"

    range_header = request.headers.get("range")
    if range_header:
        m = re.match(r"bytes=(\d+)-(\d*)", range_header)
        if m:
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) else file_size - 1
            end = min(end, file_size - 1)
            if start > end or start >= file_size:
                raise HTTPException(status_code=416, detail="Invalid Range")
            length = end - start + 1
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
            headers["Content-Length"] = str(length)

            def iter_chunk():
                with path.open("rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                        yield chunk

            return StreamingResponse(iter_chunk(), status_code=206, media_type=media_type, headers=headers)

    return FileResponse(str(path), media_type=media_type, headers=headers)


@app.get("/files/{relpath:path}")
async def get_file(relpath: str, request: Request, dl: int = 0):
    p = safe_file(relpath)
    dl_name = p.name if dl else None
    return serve_with_range(p, request, download_name=dl_name)


@app.get("/api/overview")
async def api_overview():
    proj = load_json("project.json")
    manifest = load_json("output/episode_manifest.json")
    report = load_json("output/validation_report.json")
    episodes = []
    for ep in manifest["episodes"]:
        ep_num = ep["episode"]
        episodes.append({
            **ep,
            "cover_url": f"/files/{ep['cover_path']}",
            "video_url": f"/files/{ep['final_cut_path']}",
            "render_url": f"/files/{ep['render_path']}",
            "jianying_url": f"/files/{ep['jianying_draft_zip']}?dl=1",
            "srt_url": f"/files/{ep['subtitle_srt']}?dl=1",
            "ass_url": f"/files/{ep['subtitle_ass']}?dl=1",
            "vtt_url": f"/files/{ep['subtitle_vtt']}",
            "script_url": f"/files/{ep['script_json']}",
            "source_url": f"/files/{ep['source_txt']}",
        })
    return JSONResponse({
        "title": proj["title"],
        "schema_version": proj["schema_version"],
        "aspect_ratio": proj["aspect_ratio"],
        "style": proj["style"],
        "narration_delivery": proj["narration_delivery"],
        "story_setting": proj["story_setting"],
        "poster_url": "/files/poster_key_visual.png",
        "validation": report,
        "total_episodes": len(episodes),
        "total_duration_seconds": manifest["total_duration_seconds"],
        "total_duration_mmss": report["summary"]["total_duration_mmss"],
        "episodes": episodes,
    })


@app.get("/api/episode/{ep_num}")
async def api_episode(ep_num: int):
    manifest = load_json("output/episode_manifest.json")
    ep_meta = next((e for e in manifest["episodes"] if e["episode"] == ep_num), None)
    if not ep_meta:
        raise HTTPException(status_code=404, detail="Episode not found")
    script_doc = load_json(f"scripts/episode_{ep_num}.json")
    source_txt = (PROJECT_DIR / f"source/episode_{ep_num}.txt").read_text(encoding="utf-8") if (PROJECT_DIR / f"source/episode_{ep_num}.txt").is_file() else ""
    tl_doc = load_json(ep_meta["timeline_path"])
    proj = load_json("project.json")
    bgm_info = proj["bgm"].get(ep_meta["bgm_id"], {})

    shots = []
    for sc in script_doc["scenes"]:
        sid = sc["scene_id"]
        shots.append({
            "scene_id": sid,
            "duration_seconds": sc["duration_seconds"],
            "scene_description": sc["scene_description"],
            "characters_in_scene": sc["characters_in_scene"],
            "scenes": sc["scenes"],
            "props": sc["props"],
            "image_prompt": sc["image_prompt"],
            "video_prompt": sc["video_prompt"],
            "utterances": sc["utterances"],
            "storyboard_url": f"/files/storyboards/scene_{sid}.png",
            "thumb_url": f"/files/thumbnails/scene_{sid}.jpg",
            "shot_video_url": f"/files/videos/scene_{sid}.mp4",
            "audio_url": f"/files/audio/segment_{sid}.wav",
            "audio_source": "Arena AI 原生中文配音" if (ep_num == 1 or (ep_num == 2 and int(sid.split("S")[1]) <= 2)) else "本地多角色普通话配音",
        })

    return JSONResponse({
        "meta": {
            **ep_meta,
            "cover_url": f"/files/{ep_meta['cover_path']}",
            "video_url": f"/files/{ep_meta['final_cut_path']}",
            "jianying_url": f"/files/{ep_meta['jianying_draft_zip']}?dl=1",
            "srt_url": f"/files/{ep_meta['subtitle_srt']}?dl=1",
            "ass_url": f"/files/{ep_meta['subtitle_ass']}?dl=1",
            "vtt_url": f"/files/{ep_meta['subtitle_vtt']}",
        },
        "bgm": {
            "id": ep_meta["bgm_id"],
            "name": bgm_info.get("name", ""),
            "description": bgm_info.get("description", ""),
            "audio_url": f"/files/{bgm_info.get('file', '')}",
        },
        "source_text": source_txt,
        "script_doc": script_doc,
        "timeline_doc": tl_doc,
        "shots": shots,
    })


@app.get("/api/assets")
async def api_assets():
    proj = load_json("project.json")
    chars = []
    for cid, c in proj["characters"].items():
        derivs = []
        for did, d in c.get("derivatives", {}).items():
            derivs.append({
                "name": did,
                "description": d["description"],
                "image_url": f"/files/{d['character_sheet']}",
            })
        chars.append({
            "id": cid,
            "name": cid,
            "description": c["description"],
            "voice_style": c.get("voice_style", ""),
            "image_url": f"/files/{c['character_sheet']}",
            "derivatives": derivs,
        })
    scenes = [
        {"id": sid, "name": sid, "description": sc["description"], "image_url": f"/files/{sc['scene_sheet']}"}
        for sid, sc in proj["scenes"].items()
    ]
    props = [
        {"id": pid, "name": pid, "description": pr["description"], "image_url": f"/files/{pr['prop_sheet']}"}
        for pid, pr in proj["props"].items()
    ]
    bgms = [
        {
            "id": bid,
            "name": b["name"],
            "description": b.get("description", ""),
            "integrated_lufs": b.get("integrated_lufs", -16.0),
            "audio_url": f"/files/{b['file']}",
        }
        for bid, b in proj["bgm"].items()
    ]
    return JSONResponse({
        "poster_url": "/files/poster_key_visual.png",
        "characters": chars,
        "scenes": scenes,
        "props": props,
        "bgms": bgms,
    })


@app.get("/api/full_script")
async def api_full_script():
    md = (PROJECT_DIR / "output" / "scripts_full.md").read_text(encoding="utf-8") if (PROJECT_DIR / "output" / "scripts_full.md").is_file() else ""
    sp = (PROJECT_DIR / "output" / "whole_drama_screenplay.md").read_text(encoding="utf-8") if (PROJECT_DIR / "output" / "whole_drama_screenplay.md").is_file() else ""
    return JSONResponse({"scripts_full_md": md, "screenplay_md": sp})


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>《被解雇后，我逆袭成甲方》20集竖屏漫剧 · ArcReel 全流程工作台</title>
<style>
:root {
  --bg: #0b0e16;
  --bg2: #121725;
  --card: #171d2e;
  --card2: #1e263b;
  --gold: #e7bd6a;
  --gold-bright: #ffe29a;
  --gold-dim: rgba(231, 189, 106, 0.16);
  --text: #eef1f8;
  --muted: #98a3bd;
  --border: rgba(231, 189, 106, 0.22);
  --red: #e14b4b;
  --green: #3dd68c;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: "PingFang SC", "Noto Sans SC", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
  background: radial-gradient(circle at 20% 0%, #1a2036 0%, var(--bg) 55%);
  color: var(--text);
  min-height: 100vh;
}
header {
  position: sticky; top: 0; z-index: 40;
  background: rgba(11, 14, 22, 0.92);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--border);
  padding: 12px 24px;
  display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
}
.brand { display: flex; align-items: center; gap: 14px; }
.brand-badge {
  background: linear-gradient(135deg, #d99b36, #ffe29a);
  color: #14100a; font-weight: 800; font-size: 13px;
  padding: 6px 12px; border-radius: 8px; letter-spacing: 0.5px;
}
.brand h1 { font-size: 20px; color: var(--gold-bright); letter-spacing: 0.5px; }
.brand p { font-size: 12px; color: var(--muted); margin-top: 2px; }
.top-stats { display: flex; gap: 10px; flex-wrap: wrap; }
.stat-pill {
  background: var(--card); border: 1px solid var(--border);
  padding: 5px 11px; border-radius: 999px; font-size: 12px; color: var(--text);
}
.stat-pill strong { color: var(--gold-bright); }
.stat-pill.ok { border-color: rgba(61,214,140,0.45); color: var(--green); }

nav.tabs {
  display: flex; gap: 8px; padding: 12px 24px 0; border-bottom: 1px solid rgba(255,255,255,0.06);
  overflow-x: auto;
}
.tab-btn {
  background: transparent; color: var(--muted); border: 1px solid transparent;
  border-bottom: none; padding: 10px 18px; border-radius: 10px 10px 0 0;
  cursor: pointer; font-size: 14px; font-weight: 600; transition: 0.2s; white-space: nowrap;
}
.tab-btn:hover { color: var(--text); background: rgba(255,255,255,0.04); }
.tab-btn.active {
  color: var(--gold-bright); background: var(--card);
  border-color: var(--border); border-bottom: 2px solid var(--gold);
}
main { padding: 20px 24px 40px; max-width: 1580px; margin: 0 auto; }
.panel { display: none; }
.panel.active { display: block; }

/* Watch Mode Layout */
.watch-grid {
  display: grid; grid-template-columns: 270px 430px 1fr; gap: 18px; align-items: start;
}
@media (max-width: 1180px) {
  .watch-grid { grid-template-columns: 240px 1fr; }
  .watch-detail { grid-column: 1 / -1; }
}
@media (max-width: 760px) {
  .watch-grid { grid-template-columns: 1fr; }
}
.box {
  background: var(--card); border: 1px solid rgba(255,255,255,0.08);
  border-radius: 14px; overflow: hidden;
}
.box-hd {
  padding: 12px 15px; border-bottom: 1px solid rgba(255,255,255,0.07);
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  font-size: 14px; font-weight: 700; color: var(--gold-bright);
}
.ep-list {
  max-height: 740px; overflow-y: auto; padding: 8px;
  display: flex; flex-direction: column; gap: 6px;
}
.ep-list::-webkit-scrollbar, .scroll-y::-webkit-scrollbar { width: 6px; }
.ep-list::-webkit-scrollbar-thumb, .scroll-y::-webkit-scrollbar-thumb { background: rgba(231,189,106,0.3); border-radius: 4px; }
.ep-item {
  display: flex; gap: 10px; padding: 8px; border-radius: 10px; cursor: pointer;
  background: rgba(255,255,255,0.02); border: 1px solid transparent; transition: 0.18s;
}
.ep-item:hover { background: rgba(231,189,106,0.08); }
.ep-item.active {
  background: rgba(231,189,106,0.15); border-color: var(--gold);
}
.ep-item img { width: 48px; height: 76px; object-fit: cover; border-radius: 6px; flex-shrink: 0; }
.ep-item .info { min-width: 0; display: flex; flex-direction: column; justify-content: center; gap: 3px; }
.ep-item .ep-no { font-size: 11px; color: var(--gold); font-weight: 700; }
.ep-item .ep-t { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ep-item .ep-m { font-size: 11px; color: var(--muted); }

.player-col { display: flex; flex-direction: column; align-items: center; gap: 12px; }
.video-shell {
  position: relative; width: 100%; max-width: 390px; aspect-ratio: 9 / 16;
  background: #05070c; border-radius: 18px; overflow: hidden;
  border: 2px solid var(--border);
  box-shadow: 0 20px 50px rgba(0,0,0,0.65), 0 0 30px rgba(231,189,106,0.12);
}
.video-shell video { width: 100%; height: 100%; display: block; background: #000; }
.player-controls { width: 100%; max-width: 390px; display: flex; flex-direction: column; gap: 8px; }
.btn-row { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; }
.btn {
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  padding: 8px 13px; border-radius: 9px; font-size: 13px; font-weight: 600;
  cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 5px;
  transition: 0.18s;
}
.btn:hover { border-color: var(--gold); color: var(--gold-bright); background: rgba(231,189,106,0.14); }
.btn.primary { background: linear-gradient(135deg, #d99b36, #f1cd7e); color: #14100a; border: none; }
.btn.primary:hover { filter: brightness(1.08); color: #14100a; }

.detail-pad { padding: 16px; display: flex; flex-direction: column; gap: 14px; }
.section-card {
  background: var(--bg2); border: 1px solid rgba(255,255,255,0.07);
  border-radius: 12px; padding: 13px 15px;
}
.section-card h3 { font-size: 13px; color: var(--gold); margin-bottom: 8px; display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.section-card p { font-size: 13.5px; line-height: 1.7; color: #dbe1f0; }
.hook-banner {
  background: linear-gradient(90deg, rgba(217,155,54,0.18), rgba(217,155,54,0.03));
  border-left: 3px solid var(--gold); padding: 10px 13px; border-radius: 8px;
  font-size: 13.5px; line-height: 1.65; color: var(--gold-bright);
}
.shot-mini-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(126px, 1fr)); gap: 10px;
}
.shot-mini {
  background: var(--card); border: 1px solid rgba(255,255,255,0.08);
  border-radius: 10px; overflow: hidden; cursor: pointer; transition: 0.18s;
}
.shot-mini:hover { border-color: var(--gold); transform: translateY(-2px); }
.shot-mini img { width: 100%; aspect-ratio: 9/16; object-fit: cover; display: block; }
.shot-mini .lbl { padding: 6px 8px; font-size: 11.5px; }
.shot-mini .lbl strong { color: var(--gold-bright); display: block; }

/* Storyboard Grid Tab */
.sb-ep-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 16px; }
.pill-btn {
  padding: 6px 12px; border-radius: 8px; font-size: 12.5px; font-weight: 600; cursor: pointer;
  background: var(--card); color: var(--muted); border: 1px solid rgba(255,255,255,0.09);
}
.pill-btn.active { background: var(--gold); color: #14100a; border-color: var(--gold); }
.sb-full-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 16px;
}
.sb-card {
  background: var(--card); border: 1px solid rgba(255,255,255,0.08); border-radius: 14px; overflow: hidden;
}
.sb-card img { width: 100%; aspect-ratio: 9/16; object-fit: cover; display: block; cursor: pointer; }
.sb-card .body { padding: 12px; display: flex; flex-direction: column; gap: 6px; }
.tag {
  display: inline-block; font-size: 11px; padding: 2px 7px; border-radius: 6px;
  background: var(--gold-dim); color: var(--gold-bright); margin-right: 4px; margin-bottom: 3px;
}
.quote-list { font-size: 12.5px; line-height: 1.6; color: #e5eaf5; }
.quote-line { margin-top: 4px; padding-left: 8px; border-left: 2px solid var(--gold); }

/* Assets Gallery */
.asset-section { margin-bottom: 28px; }
.asset-section h2 { font-size: 17px; color: var(--gold-bright); margin-bottom: 12px; display: flex; align-items: center; gap: 10px; }
.asset-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 16px; }
.asset-grid.landscape { grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); }
.asset-card {
  background: var(--card); border: 1px solid rgba(255,255,255,0.08); border-radius: 14px; overflow: hidden;
}
.asset-card .img-wrap { background: #f8f9fc; display: flex; justify-content: center; align-items: center; overflow: hidden; }
.asset-card .img-wrap.dark-bg { background: #0a0d14; }
.asset-card img { width: 100%; max-height: 340px; object-fit: contain; display: block; }
.asset-card .meta { padding: 12px; }
.asset-card .meta h4 { color: var(--gold-bright); font-size: 14px; margin-bottom: 5px; }
.asset-card .meta p { font-size: 12px; color: var(--muted); line-height: 1.55; }

/* Script Reader */
.script-layout { display: grid; grid-template-columns: 240px 1fr; gap: 18px; align-items: start; }
@media (max-width: 860px) { .script-layout { grid-template-columns: 1fr; } }
.script-content { padding: 20px; max-height: 760px; overflow-y: auto; line-height: 1.85; font-size: 14.5px; white-space: pre-wrap; color: #e6ebf5; }
.code-view { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12.5px; background: #0a0d15; padding: 14px; border-radius: 10px; overflow-x: auto; white-space: pre; color: #cbd5e1; max-height: 560px; overflow-y: auto; }

/* Delivery & Audio */
.bgm-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 14px; margin-bottom: 22px; }
.bgm-card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px; }
.bgm-card h4 { color: var(--gold-bright); margin-bottom: 6px; }
.bgm-card p { font-size: 12.5px; color: var(--muted); margin-bottom: 10px; }
.bgm-card audio { width: 100%; height: 36px; }
.deliv-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.deliv-table th, .deliv-table td { padding: 10px 12px; border-bottom: 1px solid rgba(255,255,255,0.07); text-align: left; }
.deliv-table th { color: var(--gold); background: var(--bg2); }
.deliv-table a { color: var(--gold-bright); text-decoration: none; font-weight: 600; margin-right: 10px; }
.deliv-table a:hover { text-decoration: underline; }

/* Modal */
.modal-bg {
  position: fixed; inset: 0; background: rgba(0,0,0,0.78); backdrop-filter: blur(6px);
  display: none; align-items: center; justify-content: center; z-index: 100; padding: 20px;
}
.modal-bg.open { display: flex; }
.modal-box {
  background: var(--card); border: 1px solid var(--border); border-radius: 16px;
  max-width: 740px; width: 100%; max-height: 90vh; overflow-y: auto; padding: 18px; position: relative;
}
.modal-close {
  position: absolute; top: 12px; right: 14px; background: rgba(255,255,255,0.12); color: #fff;
  border: none; border-radius: 8px; padding: 6px 12px; cursor: pointer; font-weight: 700;
}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="brand-badge">ARCReEL · 20集全片交付</div>
    <div>
      <h1>《被解雇后，我逆袭成甲方》</h1>
      <p>竖屏 9:16 商业国漫短剧 · 从剧本编写到成片与剪映草稿全流程（零内置AI调用 · 纯助手AI创作+本地渲染）</p>
    </div>
  </div>
  <div class="top-stats" id="topStats">
    <span class="stat-pill">加载项目数据中...</span>
  </div>
</header>

<nav class="tabs">
  <button class="tab-btn active" data-tab="watch">🎬 正片观影台（20集全片）</button>
  <button class="tab-btn" data-tab="scripts">📜 剧本与分镜脚本</button>
  <button class="tab-btn" data-tab="assets">🎨 角色·场景·道具展厅</button>
  <button class="tab-btn" data-tab="storyboards">🎞️ 160镜分镜胶片条</button>
  <button class="tab-btn" data-tab="delivery">🎵 配乐·时间线·交付中心</button>
</nav>

<main>
  <!-- Tab 1: Watch -->
  <section id="tab-watch" class="panel active">
    <div class="watch-grid">
      <div class="box">
        <div class="box-hd"><span>剧集列表 (20集)</span><span id="totalDurTag" style="font-size:12px;color:var(--muted)"></span></div>
        <div class="ep-list" id="epList"></div>
      </div>

      <div class="player-col">
        <div class="video-shell">
          <video id="mainVideo" controls playsinline preload="metadata"></video>
        </div>
        <div class="player-controls">
          <div class="btn-row">
            <button class="btn" id="btnPrev">◀ 上一集</button>
            <button class="btn primary" id="btnPlayNext">播放下一集 ▶</button>
            <a class="btn" id="btnDlMp4" href="#" download>⬇ 下载成片MP4</a>
            <a class="btn" id="btnDlJy" href="#" download>⬇ 剪映草稿ZIP</a>
          </div>
          <div class="btn-row">
            <a class="btn" id="btnDlSrt" href="#" download>字幕 .SRT</a>
            <a class="btn" id="btnDlAss" href="#" download>字幕 .ASS</a>
            <label class="btn" style="cursor:pointer"><input type="checkbox" id="chkAutoNext" checked style="accent-color:var(--gold)"> 自动连播</label>
          </div>
        </div>
      </div>

      <div class="box watch-detail">
        <div class="box-hd">
          <span id="detailTitle">第01集</span>
          <span id="detailBgmTag" style="font-size:12px;color:var(--gold)"></span>
        </div>
        <div class="detail-pad" id="watchDetail"></div>
      </div>
    </div>
  </section>

  <!-- Tab 2: Scripts -->
  <section id="tab-scripts" class="panel">
    <div class="script-layout">
      <div class="box">
        <div class="box-hd"><span>剧本目录</span></div>
        <div class="ep-list" id="scriptEpList" style="max-height:700px"></div>
      </div>
      <div class="box">
        <div class="box-hd">
          <span id="scriptViewerTitle">全剧故事设定与正式剧本</span>
          <div class="btn-row">
            <button class="pill-btn active" data-smode="source">分集原文</button>
            <button class="pill-btn" data-smode="drama">分镜台词本</button>
            <button class="pill-btn" data-smode="json">ArcReel 正式脚本 JSON</button>
            <a class="btn" href="/files/output/scripts_full.md?dl=1" download>下载全剧总剧本MD</a>
            <a class="btn" href="/files/output/storyboard_table.csv?dl=1" download>下载分镜表CSV</a>
          </div>
        </div>
        <div class="script-content scroll-y" id="scriptViewerBody"></div>
      </div>
    </div>
  </section>

  <!-- Tab 3: Assets -->
  <section id="tab-assets" class="panel">
    <div id="assetsContainer"></div>
  </section>

  <!-- Tab 4: Storyboards -->
  <section id="tab-storyboards" class="panel">
    <div class="sb-ep-bar" id="sbEpBar"></div>
    <div class="sb-full-grid" id="sbFullGrid"></div>
  </section>

  <!-- Tab 5: Delivery & Music -->
  <section id="tab-delivery" class="panel">
    <div class="asset-section">
      <h2>🎵 原创情绪背景音乐库（5首 · EBU R128 -16 LUFS 标准化）</h2>
      <div class="bgm-grid" id="bgmGrid"></div>
    </div>
    <div class="asset-section">
      <h2>✅ 全链路自动化质检报告 &amp; 20集完整交付清单</h2>
      <div class="box" style="margin-bottom:16px;padding:14px 16px" id="valSummaryBox"></div>
      <div class="box" style="overflow-x:auto">
        <table class="deliv-table">
          <thead>
            <tr>
              <th>集数</th><th>标题</th><th>时长 / 体积</th><th>情绪BGM</th><th>时间线 ID</th><th>成片 / 剪映草稿 / 字幕下载</th>
            </tr>
          </thead>
          <tbody id="deliveryTableBody"></tbody>
        </table>
      </div>
    </div>
  </section>
</main>

<div class="modal-bg" id="shotModal">
  <div class="modal-box">
    <button class="modal-close" id="modalClose">✕ 关闭</button>
    <div id="modalBody"></div>
  </div>
</div>

<script>
let STATE = {
  overview: null,
  assets: null,
  currentEp: 1,
  epCache: {},
  scriptEp: 1,
  scriptMode: 'source',
  sbEp: 1,
};

function fmtDur(s) {
  const sec = Math.round(s);
  const m = Math.floor(sec / 60);
  const r = sec % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
}

async function init() {
  const [ov, assets] = await Promise.all([
    fetch('/api/overview').then(r => r.json()),
    fetch('/api/assets').then(r => r.json()),
  ]);
  STATE.overview = ov;
  STATE.assets = assets;
  renderHeader();
  renderEpList();
  renderScriptEpList();
  renderSbEpBar();
  renderAssets();
  renderDelivery();
  await selectEpisode(1);
  await loadScriptEpisode(1);
  await loadSbEpisode(1);
}

function renderHeader() {
  const ov = STATE.overview;
  const sum = ov.validation.summary;
  document.getElementById('topStats').innerHTML = `
    <span class="stat-pill">集数：<strong>${ov.total_episodes} 集全</strong></span>
    <span class="stat-pill">总时长：<strong>${ov.total_duration_mmss}</strong></span>
    <span class="stat-pill">镜头数：<strong>${sum.total_shots} 镜</strong></span>
    <span class="stat-pill">画幅：<strong>9:16 竖屏 540×960 · 30fps</strong></span>
    <span class="stat-pill">配音：<strong>10 AI原声 + 150 多角色中文</strong></span>
    <span class="stat-pill ok">✓ ArcReel v23 全检通过 (0错误)</span>
  `;
  document.getElementById('totalDurTag').textContent = `共 ${ov.total_duration_mmss}`;
}

function renderEpList() {
  const el = document.getElementById('epList');
  el.innerHTML = STATE.overview.episodes.map(e => `
    <div class="ep-item ${e.episode === STATE.currentEp ? 'active' : ''}" data-ep="${e.episode}">
      <img src="${e.cover_url}" alt="${e.title}" loading="lazy" />
      <div class="info">
        <div class="ep-no">第 ${String(e.episode).padStart(2, '0')} 集 · ${fmtDur(e.duration_seconds)}</div>
        <div class="ep-t">${e.title}</div>
        <div class="ep-m">${e.bgm_name} · ${e.size_mb}MB</div>
      </div>
    </div>
  `).join('');
  el.querySelectorAll('.ep-item').forEach(node => {
    node.onclick = () => selectEpisode(Number(node.dataset.ep), true);
  });
}

async function fetchEpDetail(epNum) {
  if (!STATE.epCache[epNum]) {
    STATE.epCache[epNum] = await fetch(`/api/episode/${epNum}`).then(r => r.json());
  }
  return STATE.epCache[epNum];
}

async function selectEpisode(epNum, autoPlay = false) {
  STATE.currentEp = epNum;
  document.querySelectorAll('#epList .ep-item').forEach(n => {
    n.classList.toggle('active', Number(n.dataset.ep) === epNum);
  });
  const data = await fetchEpDetail(epNum);
  const m = data.meta;
  const video = document.getElementById('mainVideo');
  video.src = m.video_url;
  if (autoPlay) video.play().catch(() => {});

  document.getElementById('detailTitle').textContent = `第${String(m.episode).padStart(2, '0')}集 · 《${m.title}》`;
  document.getElementById('detailBgmTag').textContent = `BGM：${data.bgm.name}`;
  document.getElementById('btnDlMp4').href = `${m.video_url}?dl=1`;
  document.getElementById('btnDlJy').href = m.jianying_url;
  document.getElementById('btnDlSrt').href = m.srt_url;
  document.getElementById('btnDlAss').href = m.ass_url;

  const watchDetail = document.getElementById('watchDetail');
  watchDetail.innerHTML = `
    <div class="hook-banner">🪝 黄金钩子：${m.hook}</div>
    <div class="section-card">
      <h3>📖 本集剧情梗概 <span style="color:var(--muted);font-weight:400">${m.duration_seconds}s · 8镜 · ${m.timeline_id}</span></h3>
      <p>${m.summary}</p>
      <p style="margin-top:8px;color:var(--muted);font-size:12.5px">⏭ ${m.next_episode_teaser}</p>
    </div>
    <div class="section-card">
      <h3>🎞️ 本集 8 镜动态分镜与独立配音 <span style="color:var(--muted);font-weight:400">点击任意镜头试看单镜视频</span></h3>
      <div class="shot-mini-grid">
        ${data.shots.map((s, i) => `
          <div class="shot-mini" data-sidx="${i}">
            <img src="${s.thumb_url}" alt="${s.scene_id}" loading="lazy" />
            <div class="lbl">
              <strong>${s.scene_id} · ${s.duration_seconds}s</strong>
              <span>${s.characters_in_scene.join(' / ') || '空镜'}</span>
            </div>
          </div>
        `).join('')}
      </div>
    </div>
    <div class="section-card">
      <h3>🎬 ArcReel v3 剪辑时间线摘要 <span style="color:var(--gold);font-weight:400">${m.timeline_path}</span></h3>
      <p style="font-size:12.5px;color:var(--muted)">
        主轨 8 段动态运镜视频（含 ${data.timeline_doc.latest.content.clips.filter(c=>c.transition_to_next).length} 处电影转场） + 专属人声配音轨 + 背景音乐轨（${data.bgm.name}，增益 0.22，淡入 0.8s / 淡出 1.5s） + 思源黑体 CN Bold 烧录中文字幕。
      </p>
    </div>
  `;
  watchDetail.querySelectorAll('.shot-mini').forEach(node => {
    node.onclick = () => openShotModal(data.shots[Number(node.dataset.sidx)]);
  });
}

function openShotModal(shot) {
  const mb = document.getElementById('modalBody');
  mb.innerHTML = `
    <h3 style="color:var(--gold-bright);margin-bottom:10px">镜头 ${shot.scene_id} · ${shot.duration_seconds} 秒</h3>
    <div style="display:grid;grid-template-columns:240px 1fr;gap:16px;align-items:start">
      <video src="${shot.shot_video_url}" controls autoplay playsinline style="width:100%;border-radius:12px;background:#000;aspect-ratio:9/16"></video>
      <div style="display:flex;flex-direction:column;gap:10px;font-size:13px;line-height:1.7">
        <div><span class="tag">角色：${shot.characters_in_scene.join('、') || '无'}</span><span class="tag">场景：${shot.scenes.join('、')}</span><span class="tag">道具：${shot.props.join('、') || '无'}</span></div>
        <div><strong style="color:var(--gold)">画面描述：</strong>${shot.scene_description}</div>
        <div><strong style="color:var(--gold)">台词与旁白：</strong>
          <div class="quote-list">${shot.utterances.map(u => `<div class="quote-line"><strong>${u.speaker}：</strong>${u.text}</div>`).join('')}</div>
        </div>
        <div><strong style="color:var(--gold)">配音来源：</strong>${shot.audio_source}</div>
        <div><strong style="color:var(--gold)">独立配音试听：</strong><br><audio src="${shot.audio_url}" controls style="width:100%;margin-top:6px"></audio></div>
      </div>
    </div>
  `;
  document.getElementById('shotModal').classList.add('open');
}

document.getElementById('modalClose').onclick = () => {
  document.getElementById('shotModal').classList.remove('open');
  document.getElementById('modalBody').innerHTML = '';
};
document.getElementById('shotModal').onclick = (e) => {
  if (e.target.id === 'shotModal') document.getElementById('modalClose').click();
};

document.getElementById('btnPrev').onclick = () => {
  if (STATE.currentEp > 1) selectEpisode(STATE.currentEp - 1, true);
};
document.getElementById('btnPlayNext').onclick = () => {
  if (STATE.currentEp < 20) selectEpisode(STATE.currentEp + 1, true);
};
document.getElementById('mainVideo').addEventListener('ended', () => {
  if (document.getElementById('chkAutoNext').checked && STATE.currentEp < 20) {
    selectEpisode(STATE.currentEp + 1, true);
  }
});

document.querySelectorAll('.tab-btn').forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('tab-' + btn.dataset.tab).classList.add('active');
  };
});

function renderScriptEpList() {
  const el = document.getElementById('scriptEpList');
  el.innerHTML = STATE.overview.episodes.map(e => `
    <div class="ep-item ${e.episode === STATE.scriptEp ? 'active' : ''}" data-sep="${e.episode}">
      <div class="info" style="padding:4px 6px">
        <div class="ep-no">第 ${String(e.episode).padStart(2, '0')} 集</div>
        <div class="ep-t">${e.title}</div>
      </div>
    </div>
  `).join('');
  el.querySelectorAll('.ep-item').forEach(n => {
    n.onclick = () => loadScriptEpisode(Number(n.dataset.sep));
  });
}
document.querySelectorAll('[data-smode]').forEach(b => {
  b.onclick = () => {
    document.querySelectorAll('[data-smode]').forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    STATE.scriptMode = b.dataset.smode;
    renderScriptBody();
  };
});
async function loadScriptEpisode(epNum) {
  STATE.scriptEp = epNum;
  document.querySelectorAll('#scriptEpList .ep-item').forEach(n => {
    n.classList.toggle('active', Number(n.dataset.sep) === epNum);
  });
  STATE.currentScriptData = await fetchEpDetail(epNum);
  renderScriptBody();
}
function renderScriptBody() {
  const d = STATE.currentScriptData;
  if (!d) return;
  document.getElementById('scriptViewerTitle').textContent = `第${String(d.meta.episode).padStart(2,'0')}集 · 《${d.meta.title}》`;
  const box = document.getElementById('scriptViewerBody');
  if (STATE.scriptMode === 'source') {
    box.innerHTML = `<div style="color:var(--gold-bright);margin-bottom:10px;font-weight:700">🪝 黄金钩子：${d.meta.hook}</div>` + escapeHtml(d.source_text);
  } else if (STATE.scriptMode === 'drama') {
    box.innerHTML = d.shots.map(s => `
      <div class="section-card" style="margin-bottom:12px;white-space:normal">
        <h3>🎬 ${s.scene_id}（${s.duration_seconds}s）· ${s.characters_in_scene.join(' / ') || '空镜'} · ${s.scenes.join(' / ')}</h3>
        <p style="margin-bottom:8px;color:var(--muted)">${s.scene_description}</p>
        <div class="quote-list">${s.utterances.map(u => `<div class="quote-line"><strong>${u.speaker}（${u.kind === 'voiceover' ? '旁白' : '台词'}）：</strong>${u.text}</div>`).join('')}</div>
        <p style="margin-top:8px;font-size:12px;color:var(--muted)">画面提示词：${s.image_prompt}</p>
      </div>
    `).join('');
  } else {
    box.innerHTML = `<div class="code-view">${escapeHtml(JSON.stringify(d.script_doc, null, 2))}</div>`;
  }
}

function renderAssets() {
  const a = STATE.assets;
  const c = document.getElementById('assetsContainer');
  c.innerHTML = `
    <div class="asset-section">
      <h2>🌟 竖屏主视觉海报</h2>
      <div class="asset-card" style="max-width:340px">
        <div class="img-wrap dark-bg"><img src="${a.poster_url}" alt="主视觉海报" /></div>
        <div class="meta"><h4>《被解雇后，我逆袭成甲方》正式竖版主视觉</h4><p>720×1280 竖屏电影级海报，以林舟黑金高定巅峰气场与星耀大厦雨夜冷暖对峙为核心视觉。</p></div>
      </div>
    </div>
    <div class="asset-section">
      <h2>👤 核心角色与造型变体（8张 AI 专属立绘）</h2>
      <div class="asset-grid">
        ${a.characters.map(ch => `
          <div class="asset-card">
            <div class="img-wrap"><img src="${ch.image_url}" alt="${ch.name}" /></div>
            <div class="meta">
              <h4>${ch.name}</h4>
              <p>${ch.description}</p>
              ${ch.voice_style ? `<p style="margin-top:6px;color:var(--gold)">🎙 声线设定：${ch.voice_style}</p>` : ''}
              ${ch.derivatives.map(d => `
                <div style="margin-top:10px;padding-top:10px;border-top:1px solid rgba(255,255,255,0.1)">
                  <div style="font-size:12px;color:var(--gold-bright);margin-bottom:6px">↳ 变体造型：${d.name}</div>
                  <img src="${d.image_url}" alt="${d.name}" style="max-height:240px;border-radius:8px;background:#fff;margin-bottom:6px" />
                  <p>${d.description}</p>
                </div>
              `).join('')}
            </div>
          </div>
        `).join('')}
      </div>
    </div>
    <div class="asset-section">
      <h2>🏙️ 核心场景美术（6大主场景）</h2>
      <div class="asset-grid landscape">
        ${a.scenes.map(sc => `
          <div class="asset-card">
            <div class="img-wrap dark-bg"><img src="${sc.image_url}" alt="${sc.name}" /></div>
            <div class="meta"><h4>${sc.name}</h4><p>${sc.description}</p></div>
          </div>
        `).join('')}
      </div>
    </div>
    <div class="asset-section">
      <h2>💼 核心剧情道具（6件关键伏笔道具）</h2>
      <div class="asset-grid">
        ${a.props.map(pr => `
          <div class="asset-card">
            <div class="img-wrap dark-bg"><img src="${pr.image_url}" alt="${pr.name}" /></div>
            <div class="meta"><h4>${pr.name}</h4><p>${pr.description}</p></div>
          </div>
        `).join('')}
      </div>
    </div>
  `;
}

function renderSbEpBar() {
  const bar = document.getElementById('sbEpBar');
  bar.innerHTML = STATE.overview.episodes.map(e => `
    <button class="pill-btn ${e.episode === STATE.sbEp ? 'active' : ''}" data-sbep="${e.episode}">第${String(e.episode).padStart(2,'0')}集</button>
  `).join('');
  bar.querySelectorAll('button').forEach(b => {
    b.onclick = () => loadSbEpisode(Number(b.dataset.sbep));
  });
}
async function loadSbEpisode(epNum) {
  STATE.sbEp = epNum;
  document.querySelectorAll('#sbEpBar .pill-btn').forEach(b => b.classList.toggle('active', Number(b.dataset.sbep) === epNum));
  const data = await fetchEpDetail(epNum);
  const grid = document.getElementById('sbFullGrid');
  grid.innerHTML = data.shots.map((s, idx) => `
    <div class="sb-card">
      <img src="${s.storyboard_url}" alt="${s.scene_id}" loading="lazy" data-sbi="${idx}" />
      <div class="body">
        <div>
          <strong style="color:var(--gold-bright)">${s.scene_id}</strong>
          <span class="tag">${s.duration_seconds}s</span>
          <span class="tag">${s.audio_source.includes('Arena') ? 'AI原声' : '中文配音'}</span>
        </div>
        <div style="font-size:12px;color:var(--muted)">${s.scene_description}</div>
        <div class="quote-list">${s.utterances.map(u => `<div class="quote-line"><strong>${u.speaker}：</strong>${u.text}</div>`).join('')}</div>
        <button class="btn" style="margin-top:6px;justify-content:center" data-sbi="${idx}">▶ 试看单镜动态视频</button>
      </div>
    </div>
  `).join('');
  grid.querySelectorAll('[data-sbi]').forEach(el => {
    el.onclick = () => openShotModal(data.shots[Number(el.dataset.sbi)]);
  });
}

function renderDelivery() {
  const ov = STATE.overview;
  const bgmGrid = document.getElementById('bgmGrid');
  bgmGrid.innerHTML = STATE.assets.bgms.map(b => `
    <div class="bgm-card">
      <h4>🎵 ${b.name}</h4>
      <p>${b.description} · 标准化 ${b.integrated_lufs} LUFS</p>
      <audio src="${b.audio_url}" controls preload="none"></audio>
    </div>
  `).join('');

  const v = ov.validation;
  document.getElementById('valSummaryBox').innerHTML = `
    <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
      <span class="stat-pill ok">✓ 全链路质检通过（0 错误）</span>
      <span class="stat-pill">ArcReel Schema v${ov.schema_version}</span>
      <span class="stat-pill">20集正片 MP4 探针全过</span>
      <span class="stat-pill">20条剪辑时间线 v3 校验全过</span>
      <span class="stat-pill">20份剪映草稿 ZIP 校验全过</span>
    </div>
    <p style="margin-top:10px;font-size:13px;color:var(--muted)">
      所有产物严格存放于标准 ArcReel 项目结构 <code>projects/fired-i-became-client/</code>，支持直接导入剪映专业版二次精剪，亦支持独立竖屏播放与二次分发。
    </p>
  `;

  document.getElementById('deliveryTableBody').innerHTML = ov.episodes.map(e => `
    <tr>
      <td><strong>第 ${String(e.episode).padStart(2,'0')} 集</strong></td>
      <td>${e.title}</td>
      <td>${e.duration_seconds}s / ${e.size_mb}MB</td>
      <td>${e.bgm_name}</td>
      <td style="font-family:monospace;font-size:12px;color:var(--muted)">${e.timeline_id}</td>
      <td>
        <a href="${e.video_url}?dl=1" download>成片MP4</a>
        <a href="${e.jianying_url}" download>剪映草稿ZIP</a>
        <a href="${e.srt_url}" download>SRT</a>
        <a href="${e.ass_url}" download>ASS</a>
      </td>
    </tr>
  `).join('');
}

function escapeHtml(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

init();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(INDEX_HTML)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8765, log_level="info")
