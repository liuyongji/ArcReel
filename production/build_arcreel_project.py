#!/usr/bin/env python3
"""构建标准 ArcReel v23 项目结构：整本原文、20集本集原文、20集正式分镜脚本、修订历史与可读剧本交付物。"""

import csv
import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path("/home/user/ArcReel")
PROD_DIR = REPO_ROOT / "production"
sys.path.insert(0, str(PROD_DIR))

from drama_bible import (
    ASPECT_RATIO,
    BGM_TRACKS,
    CHARACTERS,
    PROJECT_NAME,
    PROJECT_TITLE,
    PROPS,
    SCENES,
    STYLE_PROMPT,
    STYLE_TEMPLATE_ID,
    STORY_SETTING,
)
from episodes_01_10 import EPISODES_PART1
from episodes_11_20 import EPISODES_PART2

ALL_EPISODES = EPISODES_PART1 + EPISODES_PART2

PROJECT_DIR = REPO_ROOT / "projects" / PROJECT_NAME
SUBDIRS = [
    "source",
    "scripts",
    "drafts",
    "edit_timelines",
    "characters",
    "characters/derivatives",
    "scenes",
    "props",
    "products",
    "storyboards",
    "end_frames",
    "videos",
    "audio",
    "subtitles",
    "presentations",
    "thumbnails",
    "output",
    "versions",
    "revisions",
    "materials",
    "grids",
    "bgm",
    "renders",
]


def estimate_utterance_seconds(text: str, ups: float = 5.0) -> float:
    cjk = sum(1 for c in text if "一" <= c <= "鿿")
    punct = sum(1 for c in text if c in "，。！？…；：")
    return (cjk + punct * 0.6) / ups


def estimate_shot_duration(shot: dict) -> int:
    total = sum(estimate_utterance_seconds(u["text"]) for u in shot["utterances"])
    # 留足表演与情绪呼吸空间，保证自然完整播完台词
    return max(4, math.ceil(total + 1.4))


def build_episode_source_text(ep: dict) -> str:
    lines = [
        f"第{ep['episode']}集《{ep['title']}》",
        "",
        f"【本集简介】{ep['summary']}",
        "",
    ]
    for idx, shot in enumerate(ep["shots"], 1):
        chars = "、".join(c.split("/")[0] for c in shot["characters"]) if shot["characters"] else "空镜"
        scn = "、".join(shot["scenes"]) if shot["scenes"] else "都市内景"
        lines.append(f"场次 {idx}｜{scn}｜出场：{chars}")
        lines.append(shot["source_text"])
        lines.append("")
    lines.append(f"【集尾钩子】{ep['hook']}")
    lines.append(f"【下集预告】{ep['next_episode_teaser']}")
    return "\n".join(lines).strip() + "\n"


def build_prompts(shot: dict, ep_num: int) -> tuple[str, str]:
    chars_desc = "、".join(shot["characters"]) if shot["characters"] else "无人物空镜"
    scn_desc = "、".join(shot["scenes"]) if shot["scenes"] else "现代都市商务空间"
    prop_desc = "、".join(shot["props"]) if shot["props"] else "无特殊道具"
    utter = " / ".join(f"{u['speaker'] or '旁白'}：{u['text']}" for u in shot["utterances"])
    shot_type_zh = {
        "wide": "远景全景",
        "medium": "中景",
        "closeup": "近景特写",
        "extreme_closeup": "大特写",
        "two_shot": "双人中近景对峙",
        "prop_insert": "道具特写插入镜头",
    }.get(shot["shot_type"], "中景")
    image_prompt = (
        f"{STYLE_PROMPT}，竖屏9:16，{shot_type_zh}，场景：{scn_desc}，"
        f"出场：{chars_desc}，道具：{prop_desc}，氛围：{shot['mood']}，"
        f"画面内容：{shot['scene_description']}，戏剧光影饱满，商业国漫精细线稿与电影级色彩。"
    )
    motion_zh = {
        "push_in": "缓慢推近聚焦人物神情",
        "pull_out": "平稳拉远展现场景格局",
        "pan_right": "平稳向右横移运镜",
        "pan_left": "平稳向左横移运镜",
        "dramatic_shake": "冲击瞬间微震镜头强化爆发力",
        "tilt_up": "自下而上仰拍上移彰显气场",
        "zoom_shock": "快速急推特写强化反转打脸张力",
    }.get(shot["camera_motion"], "平稳推镜")
    video_prompt = (
        f"{STYLE_PROMPT}，{motion_zh}，动态氛围特效：{shot['fx']}，"
        f"动作与情绪表演：{shot['scene_description']}，台词情绪：{utter}，画面流畅连贯、人物造型严格一致。"
    )
    return image_prompt, video_prompt


def main():
    now_iso = datetime.now(UTC).isoformat()

    # 1. 创建完整目录结构
    PROJECT_DIR.mkdir(parents=True, exist_ok=True)
    for sub in SUBDIRS:
        (PROJECT_DIR / sub).mkdir(parents=True, exist_ok=True)

    # 2. 生成整本原文与分集原文
    whole_lines = [
        f"《{PROJECT_TITLE}》全20集都市职场逆袭漫剧完整剧本原著",
        "=" * 48,
        "",
        f"【故事梗概】{STORY_SETTING['synopsis']}",
        f"【题材类型】{STORY_SETTING['genre']}",
        f"【世界观】{STORY_SETTING['worldview']}",
        f"【核心冲突】{STORY_SETTING['core_conflict']}",
        f"【视觉风格】{STYLE_PROMPT}",
        "",
        "【人物小传】",
    ]
    for cname, cinfo in CHARACTERS.items():
        whole_lines.append(f"- {cname}：{cinfo['description']}（声音特征：{cinfo['voice_style']}）")
        for dname, dinfo in cinfo.get("derivatives", {}).items():
            whole_lines.append(f"  · 造型【{cname}/{dname}】：{dinfo['description']}")
    whole_lines.append("")
    whole_lines.append("【核心场景】")
    for sname, sinfo in SCENES.items():
        whole_lines.append(f"- {sname}：{sinfo['description']}")
    whole_lines.append("")
    whole_lines.append("【关键道具】")
    for pname, pinfo in PROPS.items():
        whole_lines.append(f"- {pname}：{pinfo['description']}")
    whole_lines.append("")
    whole_lines.append("=" * 48)
    whole_lines.append("")

    episode_entries = []
    script_summary_rows = []

    for ep in ALL_EPISODES:
        ep_num = ep["episode"]
        ep_source_text = build_episode_source_text(ep)
        (PROJECT_DIR / "source" / f"episode_{ep_num}.txt").write_text(ep_source_text, encoding="utf-8")
        whole_lines.append(ep_source_text)
        whole_lines.append("-" * 48)
        whole_lines.append("")

        total_dur = 0
        drama_scenes = []
        outline_beats = []
        for idx, shot in enumerate(ep["shots"], 1):
            scene_id = f"E{ep_num}S{idx}"
            dur = estimate_shot_duration(shot)
            total_dur += dur
            img_p, vid_p = build_prompts(shot, ep_num)
            outline_beats.append(f"{scene_id}：{shot['source_text']}")
            scene_obj = {
                "scene_id": scene_id,
                "duration_seconds": dur,
                "characters_in_scene": shot["characters"],
                "scenes": shot["scenes"],
                "props": shot["props"],
                "image_prompt": img_p,
                "video_prompt": vid_p,
                "utterances": shot["utterances"],
                "source_text": shot["source_text"],
                "scene_description": shot["scene_description"],
                "generated_assets": {
                    "storyboard_image": f"storyboards/scene_{scene_id}.png",
                    "storyboard_last_image": None,
                    "video_clip": f"videos/scene_{scene_id}.mp4",
                    "video_thumbnail": f"thumbnails/scene_{scene_id}.jpg",
                    "video_uri": None,
                    "narration_audio": None,
                    "status": "pending",
                },
                "needs_replan": False,
                "pending_authoring": False,
            }
            drama_scenes.append(scene_obj)
            utter_str = " | ".join(f"{u['speaker'] or '旁白'}: {u['text']}" for u in shot["utterances"])
            script_summary_rows.append(
                {
                    "集数": ep_num,
                    "集名": ep["title"],
                    "镜号": scene_id,
                    "时长(秒)": dur,
                    "场景": "、".join(shot["scenes"]),
                    "出场角色": "、".join(shot["characters"]),
                    "道具": "、".join(shot["props"]),
                    "景别": shot["shot_type"],
                    "氛围": shot["mood"],
                    "运镜": shot["camera_motion"],
                    "特效": shot["fx"],
                    "台词/旁白": utter_str,
                    "画面描述": shot["scene_description"],
                    "分镜图提示词": img_p,
                    "视频提示词": vid_p,
                }
            )

        script_doc = {
            "episode": ep_num,
            "title": ep["title"],
            "content_mode": "drama",
            "duration_seconds": total_dur,
            "summary": ep["summary"],
            "novel": {
                "title": PROJECT_TITLE,
                "chapter": f"第{ep_num}集 {ep['title']}",
            },
            "hook": ep["hook"],
            "next_episode_teaser": ep["next_episode_teaser"],
            "scenes": drama_scenes,
        }
        script_path = PROJECT_DIR / "scripts" / f"episode_{ep_num}.json"
        script_path.write_text(json.dumps(script_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        # 写入 ArcReel 脚本修订历史快照 (v1)
        rev_dir = PROJECT_DIR / "revisions" / "script" / f"episode_{ep_num}"
        rev_dir.mkdir(parents=True, exist_ok=True)
        rev_index = [
            {
                "number": 1,
                "author": {"kind": "external_agent", "user_id": None},
                "summary": f"完成第{ep_num}集《{ep['title']}》正式分镜脚本编写（共{len(drama_scenes)}镜）",
                "changed_ids": [s["scene_id"] for s in drama_scenes],
                "anchors": [None] * len(drama_scenes),
                "moved_ids": [],
                "restored_from": None,
                "was_restored": False,
                "writing_base": 0,
                "migrated": False,
                "created_at": now_iso,
                "clip_count": len(drama_scenes),
                "task_ids": [],
            }
        ]
        (rev_dir / "index.json").write_text(json.dumps(rev_index, ensure_ascii=False, indent=2), encoding="utf-8")
        (rev_dir / "1.json").write_text(json.dumps(script_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        episode_entries.append(
            {
                "episode": ep_num,
                "title": ep["title"],
                "script_file": f"scripts/episode_{ep_num}.json",
                "source_origin": "own",
                "source_kind": "screenplay",
                "hook": ep["hook"],
                "outline": {
                    "summary": ep["summary"],
                    "beats": outline_beats,
                    "next_episode_teaser": ep["next_episode_teaser"],
                },
            }
        )

    (PROJECT_DIR / "source" / "whole_drama.md").write_text("\n".join(whole_lines), encoding="utf-8")

    # 3. 构造标准 ArcReel v23 project.json
    project_characters = {}
    for cname, cinfo in CHARACTERS.items():
        project_characters[cname] = {
            "description": cinfo["description"],
            "character_sheet": cinfo["character_sheet"],
            "voice_style": cinfo["voice_style"],
            "reference_image": cinfo["reference_image"],
            "reference_audio": cinfo["reference_audio"],
            "voice_notice_dismissed_at": cinfo["voice_notice_dismissed_at"],
            "aliases": cinfo["aliases"],
            "derivatives": cinfo["derivatives"],
        }

    project_scenes = {}
    for sname, sinfo in SCENES.items():
        project_scenes[sname] = {
            "description": sinfo["description"],
            "scene_sheet": sinfo["scene_sheet"],
            "aliases": sinfo["aliases"],
        }

    project_props = {}
    for pname, pinfo in PROPS.items():
        project_props[pname] = {
            "description": pinfo["description"],
            "prop_sheet": pinfo["prop_sheet"],
            "aliases": pinfo["aliases"],
        }

    project_bgm = {}
    for track in BGM_TRACKS:
        project_bgm[track["id"]] = {
            "name": track["name"],
            "file": f"bgm/{track['filename']}",
            "duration_us": 60_000_000,
            "integrated_lufs": -16.0,
            "gain_db": 0.0,
            "content_digest": "pending",
            "uploaded_at": now_iso,
        }

    project_doc = {
        "schema_version": 23,
        "storyboard_basis_version": 3,
        "title": PROJECT_TITLE,
        "content_mode": "drama",
        "generation_mode": "storyboard",
        "aspect_ratio": ASPECT_RATIO,
        "style": STYLE_PROMPT,
        "style_template_id": STYLE_TEMPLATE_ID,
        "default_duration": 6,
        "episode_target_duration": 60,
        "speech_rate_units_per_second": 5.0,
        "source_language": "zh",
        "narration_delivery": "post_production",
        "story_setting": STORY_SETTING,
        "whole_source_files": [
            {
                "source_file": "source/whole_drama.md",
                "source_kind": "screenplay",
            }
        ],
        "source_remaining": False,
        "episodes": episode_entries,
        "characters": project_characters,
        "scenes": project_scenes,
        "props": project_props,
        "bgm": project_bgm,
        "metadata": {
            "created_at": now_iso,
            "updated_at": now_iso,
            "produced_by": "Arena AI Agent (Full Pipeline without built-in AI)",
        },
    }
    (PROJECT_DIR / "project.json").write_text(json.dumps(project_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # 4. 生成可读剧本合集 Markdown 与完整分镜表 CSV
    out_dir = PROJECT_DIR / "output"
    md_lines = [
        f"# 《{PROJECT_TITLE}》20集漫剧完整剧本与制作手册",
        "",
        f"> **题材类型**：{STORY_SETTING['genre']}  ",
        f"> **画幅规格**：竖屏 {ASPECT_RATIO}  ",
        f"> **画面风格**：{STYLE_PROMPT}  ",
        f"> **故事梗概**：{STORY_SETTING['synopsis']}",
        "",
        "---",
        "",
        "## 一、人物与资产设定",
        "",
        "| 类型 | 名称 | 设定说明 |",
        "|---|---|---|",
    ]
    for cname, cinfo in CHARACTERS.items():
        md_lines.append(f"| 角色 | {cname} | {cinfo['description']} |")
        for dname, dinfo in cinfo.get("derivatives", {}).items():
            md_lines.append(f"| 角色造型 | {cname}/{dname} | {dinfo['description']} |")
    for sname, sinfo in SCENES.items():
        md_lines.append(f"| 场景 | {sname} | {sinfo['description']} |")
    for pname, pinfo in PROPS.items():
        md_lines.append(f"| 道具 | {pname} | {pinfo['description']} |")

    md_lines.extend(["", "---", "", "## 二、全 20 集分集剧情与分镜脚本", ""])
    for ep in ALL_EPISODES:
        ep_num = ep["episode"]
        md_lines.append(f"### 第{ep_num}集：{ep['title']}")
        md_lines.append("")
        md_lines.append(f"**本集简介**：{ep['summary']}")
        md_lines.append("")
        md_lines.append("| 镜号 | 时长 | 场景 | 出场 | 台词 / 画外音 | 画面与运镜 |")
        md_lines.append("|---|---|---|---|---|---|")
        for idx, shot in enumerate(ep["shots"], 1):
            sid = f"E{ep_num}S{idx}"
            dur = estimate_shot_duration(shot)
            scn = "、".join(shot["scenes"])
            ch = "、".join(shot["characters"])
            ut = "<br>".join(f"**{u['speaker'] or '旁白'}**：{u['text']}" for u in shot["utterances"])
            desc = f"{shot['scene_description']}（{shot['shot_type']}/{shot['camera_motion']}/{shot['fx']}）"
            md_lines.append(f"| {sid} | {dur}s | {scn} | {ch} | {ut} | {desc} |")
        md_lines.append("")
        md_lines.append(f"- **集尾钩子**：{ep['hook']}")
        md_lines.append(f"- **下集预告**：{ep['next_episode_teaser']}")
        md_lines.append("")

    (out_dir / "scripts_full.md").write_text("\n".join(md_lines), encoding="utf-8")
    (out_dir / "whole_drama_screenplay.md").write_text("\n".join(whole_lines), encoding="utf-8")

    csv_path = out_dir / "storyboard_table.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(script_summary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(script_summary_rows)

    print(f"OK: Created ArcReel v23 project at {PROJECT_DIR}")
    print(f"Episodes: {len(episode_entries)}, Total shots: {len(script_summary_rows)}")


if __name__ == "__main__":
    main()
