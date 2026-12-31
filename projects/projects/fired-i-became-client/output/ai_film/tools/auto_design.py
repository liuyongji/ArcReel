"""Derive a per-episode edit design (camera moves, accents, transitions) from the script.

Heuristics:
  * wide / establishing text  -> pull-out, dialogue close-up -> push-in
  * lines with '！' or villains shouting -> hard push-in + white flash + impact
  * rainy scenes -> vertical drift, fade-to-black on scene change
  * final hook line -> hero push-in with riser + impact + fade-to-white
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent.parent.parent  # projects/<project>

CLOSE_WORDS = ("皱眉", "眼神", "脸", "瞳孔", "特写", "嘴角", "抬手", "屏幕")
WIDE_WORDS = ("背影", "全景", "大厦", "全景", "大厅", "会议室全景", "站在", "走进", "步入")


def design_for(ep_no: int) -> dict:
    script = json.loads((PROJECT / f"scripts/episode_{ep_no}.json").read_text(encoding="utf-8"))
    scenes = script["scenes"]
    motion, flash, transitions = {}, [], {}

    for i, sc in enumerate(scenes, start=1):
        sid = sc["scene_id"]
        desc = sc.get("scene_description", "")
        text = sc["utterances"][0]["text"]
        speaker = sc["utterances"][0].get("speaker") or ""
        rainy = "雨" in (sc["scenes"][0] if sc["scenes"] else "")

        if i == len(scenes):
            m = "in"
            flash.append(sid)
        elif any(w in desc for w in WIDE_WORDS):
            m = "out"
        elif any(w in desc for w in CLOSE_WORDS):
            m = "in_strong" if "！" in text else "in"
        elif rainy:
            m = "down" if i % 2 else "up"
        else:
            m = ["in", "left", "in", "right"][i % 4]

        if "！" in text and speaker in ("赵凯", "苏曼", "周鸿远"):
            m = "in_strong"
        motion[sid] = m

        if i > 1:
            prev_rain = "雨" in (scenes[i - 2]["scenes"][0] if scenes[i - 2]["scenes"] else "")
            if rainy != prev_rain:
                transitions[str(i)] = "fadeblack"
            elif rainy:
                transitions[str(i)] = "fade"
    # avoid three identical camera moves in a row (keeps the cut alive)
    seen = ["", ""]
    for sc in scenes:
        sid = sc["scene_id"]
        if motion[sid] == seen[-1] == seen[-2]:
            motion[sid] = {"in_strong": "in", "in": "left", "left": "right",
                           "right": "out", "out": "in"}.get(motion[sid], "in")
        seen.append(motion[sid])

    # at most two dramatic accents: the strongest villain beat + the hero shot
    shouty = [sc["scene_id"] for sc in scenes
              if "！" in sc["utterances"][0]["text"] and sc["utterances"][0].get("speaker")]
    if shouty:
        flash.append(shouty[len(shouty) // 2])
    flash = list(dict.fromkeys(flash))
    transitions[str(len(scenes) + 1)] = "fadeblack"   # into the end card
    if len(scenes) >= 1:
        transitions[str(len(scenes))] = "fadewhite"    # into the hero shot

    return {
        "bgm": 0.30,
        "turn": 0.78,
        "seed": 100 + ep_no,
        "rain_gain": 0.15,
        "motion": motion,
        "flash": flash,
        "transitions": transitions,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", type=int, required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    d = design_for(a.episode)
    out = Path(a.out) if a.out else Path(__file__).with_name(f"design_{a.episode:02d}.json")
    out.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
