#!/usr/bin/env python3
"""Generate the 283 Stage executor Pipeline (``assets/resource/base/pipeline/stage283.json``) and its action-table
entries (families ``stage283`` / ``stage283-start`` in ``assets/input/pipeline_actions.json``) from the slot and guard
specs in ``agent/core/stage283_exec.py``. Offline only; nothing here sends input.

Default: write both files plus ``DIFF.md`` to ``dev_assets/private/pending-stage283-exec/`` (a running host keeps the
current table). ``--apply`` writes them into the repository; a running host then refuses Pipeline input until
设置→开发者「重新载入动作表」 (no run active) or a restart. ``--check`` exits 1 when the repository differs.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.core import stage283_exec as ex  # noqa: E402
from agent.core.pipeline_actions import parse_table  # noqa: E402

TABLE = ROOT / "assets" / "input" / "pipeline_actions.json"
PIPELINE = ROOT / "assets" / "resource" / "base" / "pipeline" / "stage283.json"
PENDING = ROOT / "dev_assets" / "private" / "pending-stage283-exec"
FAMILY_AFTER = "wing-halo"
P = ex.NODE_PREFIX

SOURCE = {
    "tap_card": "hand card column slot (12-18 audit: lowered cards y 449-529, raised 416-496, widths down to 23 px)",
    "select_offer": "心得 offer slot (12-18 audit: offer box [left+10, row-20, 50, 45], rows 200/345/490)",
    "learn": "習得 pill slot (12-18 audit: pill [left-25, row+30, 130, 34])",
    "select_owned": "所持心得 card (12-18 recording 956 s, live 2026-12-20 full 5/5; centres 95 + 112.4 i)",
    "forget": "忘れる pill under the selected 所持心得 (in-run EXP refund, no confirm; 12-18 recording 956 s)",
    "open_support": "charged S-card portrait in battle, opens サポートアイドル詳細 (captures-20261202-105152Z frames 897-911)",
    "fire_skill": "サポートアイドル詳細 スキル発動; spends only the skill's own charge (captures-20261202-105152Z frames 902-909)",
    "close_popup": "dialog 閉じる (12-18 audit: 習得 band top 202-211; 営業 result untitled)",
    "error_reload": "in-run エラー dialog 再読み込み (live 2026-12-20; non-spending reload only)",
    "confirm_rest": "休憩確認 OK (live 2026-12-19; band top 211 like 自主練)",
    "end_birth": "総合評価 ステージアイドル誕生 (live 2026-12-19)",
    "reroll_effect": "ステージ効果変更 (in-run EXP only, 100 +50 per reroll; no dialog; live 2026-12-19)",
    "end_ok": "ステージアイドル誕生 OK, back to 283ステージ (live 2026-12-19)",
    "resume_produce": "プロデュース再開 再開 on the 283ステージ page (live 2026-12-19; 終了 never tapped)",
    "extra_eigyo": "追加営業が発生！ 追加営業へ (live 2026-12-19; in-run メンタル only)",
    "confirm_quit": "自主練 end dialog OK (12-18 audit: band top 211)",
    "start_produce": "使用確認 プロデュース開始 (12-18 audit: band top 134; consumes 30 natural stamina)",
    "pick_card": "card_pick 2x5 photo card grid (captures-20261202-105152Z/frame-000261/290/295)",
    "confirm_card_pick": "card_pick 追加する/削除する button (pink enabled when >=1 card selected)",
    "cancel_card_pick": "card_pick キャンセル button (leaves card_pick without changes)",
    "confirm_card_plan": "フォトカード追加/削除確認 OK (live 2026-12-21 S3 W3; band top 168, OK 659-834 x 455-526)",
    "nav_home_stage283": "home bar 283ステージ (captures-20261202-115012Z tap (926,640); label 864-953 x 635-673 on five homes)",
    "stage_page": "ステージ選択 page arrow, shown while there is an event stage (live 2027-01-01; no spend)",
    "choose_route": "ステージ内容選択 SELECT 1-3 tabs (12-18 recording t=10-18 s; the default SELECT 1 is the pink one)",
    "route_cell": "ステージ内容選択 effect cell, shows its 効果詳細 (12-18 recording t=7-27 s)",
    "drag_insight": "battle bar 心得 「スライドで順番を変更」 (12-18 recording t=1036-1038 s: a drag inserts)",
    "toggle_group": "ステージアイドル誕生 グループ1-3 checkboxes (live 2026-12-19, auto-runs end_ok frame)",
    "team_open_slot": "283 ユニット編成 P/S1-S4 card entry (captures-20261221-111312Z S01/S02)",
    "team_pick_card": "283 idol_list tile phase rect (captures-20261221-111312Z S03/S04)",
    "team_scroll_down": "283 picker wheel scroll down rect (captures-20261221-111312Z S06)",
    "team_scroll_up": "283 picker wheel scroll up rect (captures-20261221-111312Z S06)",
    "team_back": "283 picker back arrow (captures-20261221-111312Z S01/S02)",
    **{f"team_filter_{key}": "283 picker 絞り込み popup (captures-20261221-111312Z frames 105-148; training-filter-* rects)"
       for key in ("open", "tick", "down", "up", "apply", "reset", "cancel")},
    "team_confirm_replace": "同一アイドル 確認 OK (captures-20261221-111312Z frame 139; planned same-idol replacement only)",
}


def _node_list(names):
    return list(names)


def click_node(slot: ex.Slot) -> dict:
    # The consuming start checks its native guard BEFORE its Pick: the Pick writes the ledger intent and takes the
    # one-shot SpendGate grant, so both happen only on a frame whose 使用確認 dialog the Pipeline itself has verified.
    parts = [slot.pick, ex.GUARD_PREFIX + slot.guard]
    dynamic = slot.action == ex.DYNAMIC
    if slot.drag_to is not None:
        return {"recognition": "And", "all_of": parts, "box_index": 0, "action": "Swipe", "begin": True,
                "end": list(slot.drag_to), "duration": 700, "pre_delay": 0, "post_delay": 600, "rate_limit": 250,
                "max_hit": 2000, "timeout": 20000, "next": [P + "After"],
                "on_error": [P + "Nav.Loop"],      # optional: a refused drag is given up, the run goes on
                "enabled": False}
    return {"recognition": "And", "all_of": parts[::-1] if slot.consuming else parts, **({"box_index": 0} if dynamic else {}),
            "target": True if dynamic else list(slot.rect),
            "action": "Click", "pre_delay": 0, "post_delay": 100 if slot.name.startswith("Battle.Card.") else 300, "rate_limit": 250, "max_hit": 2000,
            "timeout": 20000, "next": [P + "After"], "on_error": [P + "Stop.ClickUnconfirmed"], "enabled": False}


def pick_node(slot: ex.Slot) -> dict:
    return {"recognition": "Custom", "custom_recognition": "SC.Stage283.Decide",
            "custom_recognition_param": {"slot": slot.id}, "enabled": False}


def stop_node(reason: str) -> dict:
    return {"recognition": "DirectHit", "action": "Custom", "custom_action": "SC.Stage283.Stop",
            "custom_action_param": {"reason": reason}, "pre_delay": 0, "post_delay": 0, "enabled": False}


def state(want: str) -> dict:
    return {"recognition": "Custom", "custom_recognition": "SC.Stage283.State", "custom_recognition_param": {"want": want}}


def pipeline() -> dict:
    nodes = {}
    nodes[P + "Nav.Start"] = {
        "doc": "283 Stage 自动（受监督入口 tools/run_tasks.py Stage283Auto）：Begin 读取选项后先确认在 283 Stage 或首页，"
               "其余已知页面经共享 SC.Common.GoHome 回首页（每次最多一次），未知画面停止。",
        "recognition": "DirectHit", "action": "Custom", "custom_action": "SC.Stage283.Begin", "custom_action_param": {},
        "pre_delay": 0, "post_delay": 0, "next": [P + "Nav.Entry"], "on_error": [P + "Stop.Begin"], "enabled": False}
    nodes[P + "Nav.Entry"] = {
        "recognition": "DirectHit", "pre_delay": 0, "post_delay": 0, "timeout": 30000,
        "next": [P + "Nav.In283", P + "Nav.AtHome", "[JumpBack]SC.Popup.CloseKnown", "[JumpBack]SC.Loading.Wait",
                 "[JumpBack]" + P + "Nav.Away"],
        "on_error": [P + "Stop.NotHome"], "enabled": False}
    nodes[P + "Nav.In283"] = {**state("in_stage283"), "pre_delay": 0, "post_delay": 0, "next": [P + "Nav.Loop"],
                              "enabled": False}
    nodes[P + "Nav.AtHome"] = {"recognition": "And", "all_of": ["SC.Common.Home.Guard"], "pre_delay": 0,
                               "post_delay": 0, "next": [P + "Nav.Loop"], "enabled": False}
    nodes[P + "Nav.Away"] = {**state("away"), "pre_delay": 0, "post_delay": 0, "next": ["SC.Common.GoHome"],
                             "enabled": False}
    nodes[P + "Nav.Loop"] = {
        "doc": "每次截图：Python 读屏+规划一次，只有规划目标所在的槽位 Pick 命中，同帧原生守卫通过才点击。",
        "recognition": "DirectHit", "pre_delay": 0, "post_delay": 0, "timeout": 30000,
        "next": ex.loop_order(), "on_error": [P + "Stop.Lost"], "enabled": False}
    nodes[P + "Hold"] = {**state("wait"), "pre_delay": 0, "post_delay": 100, "timeout": 30000, "next": ex.loop_order(),
                         "on_error": [P + "Stop.Lost"], "enabled": False}
    nodes[P + "Halted"] = {**state("halted"), "pre_delay": 0, "post_delay": 0, "action": "Custom",
                           "custom_action": "SC.Stage283.Stop", "custom_action_param": {"reason": "halted"},
                           "enabled": False}
    nodes[P + "After"] = {**state("after"), "pre_delay": 0, "post_delay": 0, "timeout": 30000,
                          "next": ex.loop_order(), "on_error": [P + "Stop.Uncertain"], "enabled": False}
    for name, reason in (("Begin", "begin"), ("Lost", "lost"), ("Uncertain", "uncertain"),
                         ("ClickUnconfirmed", "clickUnconfirmed"), ("NotHome", "not_home")):
        nodes[P + "Stop." + name] = stop_node(reason)
    for slot in ex.SLOTS:
        nodes[slot.pick] = pick_node(slot)
    for name, node in ex.guard_nodes().items():
        nodes[name] = {**node, "enabled": False}
    for slot in ex.SLOTS:
        nodes[slot.node] = click_node(slot)
    return nodes


def table_entries() -> list[dict]:
    out = []
    for slot in ex.SLOTS:
        source = SOURCE.get(slot.action) or f"stage283_auto_read box for {slot.action} (12-18 audit / 12-02 recordings)"
        entry = {"id": slot.id, "family": slot.family, "consuming": slot.consuming, "enabled": slot.enabled,
                 "rect": list(slot.rect)}
        if slot.wheel is not None:
            entry["wheel"] = slot.wheel
        if slot.drag_to is not None:
            entry["drag_rect"] = list(slot.drag_to)
        entry["source"] = source
        entry["nodes"] = [slot.node]
        out.append(entry)
    return out


def render_table(data: dict) -> str:
    """The committed layout of pipeline_actions.json (one line per action field), as tools/knowhow_scan_build.py."""
    dump = lambda value: json.dumps(value, ensure_ascii=False)  # noqa: E731
    head = [f'    "{key}": {dump(value)}' for key, value in data.items() if key != "actions"]
    actions = ["        {\n" + ",\n".join(f'            "{key}": {dump(value)}' for key, value in action.items())
               + "\n        }" for action in data["actions"]]
    return "{\n" + ",\n".join(head + ['    "actions": [\n' + ",\n".join(actions) + "\n    ]"]) + "\n}\n"


def sync_table(text: str) -> str:
    newline = "\r\n" if "\r\n" in text else "\n"
    data = json.loads(text)
    ours = (ex.FAMILY, ex.START_FAMILY, ex.TEAM_FAMILY)
    families = [f for f in data["families"] if f not in ours]
    at = families.index(FAMILY_AFTER) + 1 if FAMILY_AFTER in families else len(families)
    data["families"] = families[:at] + list(ours) + families[at:]
    data["actions"] = [a for a in data["actions"] if a["family"] not in ours] + table_entries()
    rendered = render_table(data)
    parse_table(rendered.encode("utf-8"))          # same validation as the host
    return rendered.replace("\n", newline) if newline != "\n" else rendered


def render_pipeline(nodes: dict) -> str:
    return json.dumps(nodes, ensure_ascii=False, indent=4) + "\n"


def build(table_text: str):
    return sync_table(table_text), render_pipeline(pipeline())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="283 Stage 自动：动作表/Pipeline 生成（离线，不发送输入）")
    parser.add_argument("--out-dir", type=Path, default=PENDING, help="待切换目录（须在 dev_assets/private 下）")
    parser.add_argument("--apply", action="store_true", help="写入仓库（宿主需重新载入动作表）")
    parser.add_argument("--check", action="store_true", help="仓库与生成结果一致时返回 0")
    args = parser.parse_args(argv)
    table_text = TABLE.read_bytes().decode("utf-8")
    new_table, new_pipeline = build(table_text)
    old_pipeline = PIPELINE.read_text(encoding="utf-8") if PIPELINE.is_file() else ""
    if args.check:
        same = new_table == table_text and new_pipeline == old_pipeline
        print("283 Stage 绑定一致" if same else "283 Stage 尚未生成或与生成结果不一致")
        return 0 if same else 1
    if args.apply:
        TABLE.write_bytes(new_table.encode("utf-8"))
        PIPELINE.write_bytes(new_pipeline.encode("utf-8"))
        print(f"wrote {TABLE.relative_to(ROOT)} and {PIPELINE.relative_to(ROOT)}")
        return 0
    out = (args.out_dir if args.out_dir.is_absolute() else ROOT / args.out_dir).resolve()
    if not out.is_relative_to((ROOT / "dev_assets" / "private").resolve()):
        print("--out-dir 必须位于 dev_assets/private", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    (out / "pipeline_actions.json").write_bytes(new_table.encode("utf-8"))
    (out / "stage283.json").write_bytes(new_pipeline.encode("utf-8"))
    print(f"wrote {out} (pipeline_actions.json, stage283.json)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
