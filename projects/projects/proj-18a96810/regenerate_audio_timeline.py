#!/usr/bin/env python3
"""把 Agent 重新生成的 E1/E2 音频登记为项目素材，并写入剪辑时间线的音轨。

链路与 App 自身一致：
- 音频文件放在 ``materials/audio/mat_<id>.<ext>``，元数据登记进 ``materials/index.json``
  （content_version_id / sha256 / 时长由本脚本按文件实测得出）；
- 音轨写进 ``edit_timelines/episode_<N>/<tl>.json`` 的新修订，同时补齐
  ``revisions/timeline/<tl>/`` 的修订索引与快照，保证 App 之后还能继续编辑。

台词按镜头起点 +0.4 秒落位、同镜内句间留 0.5 秒；环境音取视频 prompt 里的
Ambiance_Audio，铺在该镜头整段上（素材短于镜头时按素材长度收尾）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
import uuid
import wave
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "audio_regen_manifest.json"
MATERIAL_INDEX = ROOT / "materials" / "index.json"
TIMELINES = ROOT / "edit_timelines"
REVISIONS = ROOT / "revisions" / "timeline"

DIALOGUE_LEAD_US = 400_000
DIALOGUE_GAP_US = 500_000
AMBIENCE_VOLUME = 0.3
AMBIENCE_FADE_US = 200_000


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / float(handle.getframerate())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest() -> list[dict]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def material_file(item: dict) -> Path:
    return ROOT / "materials" / "audio" / f"{item['material_id']}.wav"


def register_materials(manifest: list[dict], *, dry_run: bool) -> tuple[int, list[dict], dict[str, str]]:
    """把已生成的音频登记进素材库；返回（新增条数，已就绪的素材，素材 ID → 内容版本）。"""
    index = json.loads(MATERIAL_INDEX.read_text(encoding="utf-8"))
    known = {row["id"] for row in index["items"]}
    versions = {row["id"]: row["content_version_id"] for row in index["items"]}
    ready: list[dict] = []
    added = 0
    for item in manifest:
        path = material_file(item)
        if not path.is_file():
            continue
        duration = round(wav_duration(path), 6)
        ready.append({**item, "path": path, "duration": duration})
        if item["material_id"] in known:
            continue
        stamp = now_iso()
        version_id = uuid.uuid4().hex
        versions[item["material_id"]] = version_id
        index["items"].append(
            {
                "id": item["material_id"],
                "scope": "project",
                "media_type": "audio",
                "name": item["name"],
                "favorite": False,
                "relative_path": f"materials/audio/{item['material_id']}.wav",
                "extension": ".wav",
                "content_version_id": version_id,
                "content_digest": sha256_file(path),
                "size_bytes": path.stat().st_size,
                "storage": None,
                "width": None,
                "height": None,
                "duration_seconds": duration,
                "has_audio": None,
                "loudness_lufs": None,
                "source_kind": "generated",
                "source_detail": {
                    "engine": "agent-speech",
                    "episode": item["episode"],
                    "shot": item["shot"],
                    "kind": item["kind"],
                    **({"speaker": item["speaker"]} if item.get("speaker") else {}),
                },
                "prompt": item["text"],
                "generation_params": (
                    {"voice_id": item["voice_id"]} if item.get("voice_id") else {"bed": "ambiance"}
                ),
                "created_by_user_id": None,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        known.add(item["material_id"])
        added += 1
    if added and not dry_run:
        write_json(MATERIAL_INDEX, index)
    return added, ready, versions


def revision_index_path(timeline_id: str) -> Path:
    return REVISIONS / timeline_id / "index.json"


def revision_snapshot_path(timeline_id: str, number: int) -> Path:
    return REVISIONS / timeline_id / f"{number}.json"


def revision_info(*, number: int, author: dict, summary: str, changed_ids, clip_count: int, created_at: str) -> dict:
    return {
        "number": number,
        "author": author,
        "summary": summary,
        "changed_ids": list(changed_ids),
        "anchors": [],
        "moved_ids": [],
        "restored_from": None,
        "was_restored": False,
        "writing_base": None,
        "migrated": False,
        "clip_count": clip_count,
        "task_ids": [],
        "created_at": created_at,
    }


def persist_revision(timeline_id: str, content: dict, info: dict, *, dry_run: bool) -> None:
    """补齐修订索引与快照：App 之后追加修订时索引末尾须与正文修订号对齐。"""
    if dry_run:
        return
    write_json(revision_snapshot_path(timeline_id, info["number"]), content)
    path = revision_index_path(timeline_id)
    entries = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    entries = [row for row in entries if row["number"] != info["number"]]
    entries.append(info)
    entries.sort(key=lambda row: row["number"])
    write_json(path, entries)


def slot_layout(content: dict) -> tuple[list[tuple[str, int, int]], int]:
    """按修订累计切点：返回 [(unit_id, start_us, duration_us)] 与时间线总长。"""
    cursor = 0
    layout: list[tuple[str, int, int]] = []
    for clip in content["clips"]:
        trim = clip.get("trim") or {}
        duration = trim.get("out_us", 0) - trim.get("in_us", 0) + clip.get("hold_us", 0)
        source = clip.get("source") or {}
        layout.append((source.get("unit_id", ""), cursor, duration))
        cursor += duration
    return layout, cursor


def build_audio_clips(ready: list[dict], content: dict) -> list[dict]:
    layout, total = slot_layout(content)
    by_shot: dict[str, tuple[int, int]] = {unit: (start, dur) for unit, start, dur in layout}
    shots_in_order = [unit for unit, _, _ in layout]
    clips: list[dict] = []
    for shot in shots_in_order:
        if shot not in by_shot:
            continue
        shot_start, shot_dur = by_shot[shot]
        shot_end = shot_start + shot_dur
        lines = [row for row in ready if row["shot"] == shot and row["kind"] == "dialogue"]
        lines.sort(key=lambda row: row["index"])
        cursor = shot_start + DIALOGUE_LEAD_US
        for row in lines:
            length = round(row["duration"] * 1_000_000)
            start = cursor
            if start + length > total:
                start = max(shot_start, total - length)
            clips.append(
                {
                    "material": row,
                    "role": "voiceover",
                    "start_us": int(start),
                    "out_us": int(length),
                    "volume": 1.0,
                    "fade_in_us": 0,
                    "fade_out_us": 0,
                }
            )
            cursor = start + length + DIALOGUE_GAP_US
        beds = [row for row in ready if row["shot"] == shot and row["kind"] == "ambience"]
        for row in beds:
            length = min(round(row["duration"] * 1_000_000), shot_dur)
            if length <= AMBIENCE_FADE_US:
                continue
            clips.append(
                {
                    "material": row,
                    "role": "ambience",
                    "start_us": int(min(shot_start, max(0, total - length))),
                    "out_us": int(length),
                    "volume": AMBIENCE_VOLUME,
                    "fade_in_us": AMBIENCE_FADE_US,
                    "fade_out_us": AMBIENCE_FADE_US,
                }
            )
    clips.sort(key=lambda row: (row["start_us"], row["role"], row["material"]["shot"]))
    return clips


def finish_document(
    document: dict, ready: list[dict], versions: dict[str, str], *, summary: str, author: dict, dry_run: bool
) -> tuple[dict, int]:
    """按现有修订重算音轨；内容没变时不产生新修订。"""
    latest = document["latest"]
    content = dict(latest["content"])
    built = build_audio_clips(ready, content)

    # 同一条音轨重算时沿用原片段编号：只换编号不该产生新修订。
    previous = latest["content"].get("audio_clips") or []
    previous_ids: dict[tuple, str] = {}
    for clip in previous:
        key = (
            clip["material_id"],
            clip["role"],
            clip["start_us"],
            clip["in_us"],
            clip["out_us"],
            clip["volume"],
        )
        previous_ids.setdefault(key, clip["id"])
    taken = {clip["id"] for clip in previous}
    number = document["next_audio_number"]
    audio_clips = []
    for row in built:
        key = (row["material"]["material_id"], row["role"], row["start_us"], 0, row["out_us"], row["volume"])
        clip_id = previous_ids.get(key)
        if clip_id is None:
            while f"a{number}" in taken:
                number += 1
            clip_id = f"a{number}"
            taken.add(clip_id)
        audio_clips.append(
            {
                "id": clip_id,
                "material_id": row["material"]["material_id"],
                "content_version_id": versions[row["material"]["material_id"]],
                "role": row["role"],
                "start_us": row["start_us"],
                "in_us": 0,
                "out_us": row["out_us"],
                "volume": row["volume"],
                "fade_in_us": row["fade_in_us"],
                "fade_out_us": row["fade_out_us"],
            }
        )
    number = max(number, max((int(clip["id"][1:]) + 1 for clip in audio_clips), default=1))
    content["audio_clips"] = audio_clips
    if latest["content"].get("audio_clips") == audio_clips:
        return document, 0
    stamp = now_iso()
    revision = {
        "number": latest["number"] + 1,
        "parent": latest["number"],
        "author": author,
        "summary": summary,
        "created_at": stamp,
        "content": content,
        "changed_clip_ids": [row["id"] for row in audio_clips],
    }
    document = dict(document)
    document["latest"] = revision
    document["next_audio_number"] = number
    if not dry_run:
        persist_revision(
            document["id"],
            latest["content"],
            revision_info(
                number=latest["number"],
                author=latest["author"],
                summary=latest["summary"],
                changed_ids=latest.get("changed_clip_ids") or [],
                clip_count=len(latest["content"]["clips"]),
                created_at=latest["created_at"],
            ),
            dry_run=dry_run,
        )
        persist_revision(
            document["id"],
            content,
            revision_info(
                number=revision["number"],
                author=author,
                summary=summary,
                changed_ids=revision["changed_clip_ids"],
                clip_count=len(content["clips"]),
                created_at=stamp,
            ),
            dry_run=dry_run,
        )
        write_json(TIMELINES / f"episode_{document['episode']}" / f"{document['id']}.json", document)
        (ROOT / ".last_activity").write_text(now_iso(), encoding="utf-8")
    return document, len(audio_clips)


def new_timeline_document(episode: int, script: dict, author: dict) -> dict:
    """按脚本机械新建一条剪法：每个镜头整段使用、全部硬切、旁白挂在首个片段上。"""
    clips = []
    for index, scene in enumerate(script["scenes"], start=1):
        duration_us = int(round(float(scene["duration_seconds"]) * 1_000_000))
        clips.append(
            {
                "id": f"c{index}",
                "source": {"kind": "shot", "unit_id": scene["scene_id"]},
                "trim": {"in_us": 0, "out_us": duration_us, "basis_version": None},
                "source_volume": 1.0,
                "hold_us": 0,
                "carries_narration": True,
                "reason": None,
                "transition_to_next": None,
            }
        )
    stamp = now_iso()
    return {
        "schema_version": 3,
        "id": f"tl-{secrets.token_hex(4)}",
        "episode": episode,
        "name": "剪法 1",
        "created_at": stamp,
        "next_clip_number": len(clips) + 1,
        "next_audio_number": 1,
        "latest": {
            "number": 1,
            "parent": None,
            "author": author,
            "summary": "按当前脚本机械新建：每个视频单元整段使用、全部硬切",
            "created_at": stamp,
            "content": {"clips": clips},
        },
    }


def ensure_timeline(episode: int, author: dict, *, dry_run: bool) -> dict:
    for path in sorted((TIMELINES / f"episode_{episode}").glob("tl-*.json")):
        return json.loads(path.read_text(encoding="utf-8"))
    script = json.loads((ROOT / "scripts" / f"episode_{episode}.json").read_text(encoding="utf-8"))
    document = new_timeline_document(episode, script, author)
    if not dry_run:
        persist_revision(
            document["id"],
            document["latest"]["content"],
            revision_info(
                number=1,
                author=author,
                summary=document["latest"]["summary"],
                changed_ids=[clip["id"] for clip in document["latest"]["content"]["clips"]],
                clip_count=len(document["latest"]["content"]["clips"]),
                created_at=document["latest"]["created_at"],
            ),
            dry_run=dry_run,
        )
        write_json(TIMELINES / f"episode_{episode}" / f"{document['id']}.json", document)
        print(f"[ep{episode}] 新建剪法 {document['id']}（{len(document['latest']['content']['clips'])} 个镜头）")
    return document


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    manifest = load_manifest()
    added, ready, versions = register_materials(manifest, dry_run=args.dry_run)
    print(f"素材：新增 {added} 条，已就绪 {len(ready)}/{len(manifest)}")

    author = {"kind": "external_agent", "user_id": None}
    for episode in (1, 2):
        expected = [row for row in manifest if row["episode"] == episode]
        have = [row for row in ready if row["episode"] == episode]
        missing = len(expected) - len(have)
        if missing:
            print(f"[ep{episode}] 音频 {len(have)}/{len(expected)}，还缺 {missing} 条，暂不写时间线")
            continue
        document = ensure_timeline(episode, author, dry_run=args.dry_run)
        finished, count = finish_document(
            document,
            have,
            versions,
            summary=f"Agent 重新生成 E{episode} 全部音频：台词 {sum(1 for r in have if r['kind'] == 'dialogue')} 条 + "
            f"环境音 {sum(1 for r in have if r['kind'] == 'ambience')} 条（依据 video_prompt 的 Ambiance_Audio）",
            author=author,
            dry_run=args.dry_run,
        )
        tracks = finished["latest"]["content"]["audio_clips"]
        note = "内容未变，不追加修订" if count == 0 else "已写入新修订"
        print(
            f"[ep{episode}] 剪法 {finished['id']} 修订 {finished['latest']['number']}："
            f"音轨 {len(tracks)} 条（台词 {sum(1 for c in tracks if c['role'] == 'voiceover')}"
            f" / 环境音 {sum(1 for c in tracks if c['role'] == 'ambience')}），{note}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
