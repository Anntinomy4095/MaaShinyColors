"""Produce end summary / recommendation / notifications / navigation gate (agent/core/produce_end.py) and the UI
helpers in ui/components/produce-end.js. Offline; no game, no host, no input."""
from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from agent.core import produce_end as pe
from tools import run_tasks, ui_schema

ROOT = Path(__file__).resolve().parents[1]


def full_flow(**reward):
    obs = pe.demo_observations()
    obs.insert(2, ("FesBirthConfirm", {"sp_lost": 248}))
    obs.insert(5, ("Reward", reward or {"ex_skills": [{"name": "A", "tier": "虹", "target": "produce"},
                                                      {"name": "B", "tier": "金"}, {"name": "C", "tier": "silver"}],
                                         "knowhow_books": [{"level": 4}]}))
    return obs


class ParserTests(unittest.TestCase):
    def test_rank(self):
        self.assertEqual(pe.parse_rank("総合評価 B+ RANK"), "B+")
        self.assertEqual(pe.parse_rank("Ｂ＋"), "B+")
        self.assertEqual(pe.parse_rank("SS"), "SS")
        for bad in ("", None, "G", "B++", "RANK", "8+"):
            self.assertIsNone(pe.parse_rank(bad), bad)

    def test_ex_tier(self):
        cases = {"虹": "rainbow", "金": "gold", "銀": "silver", "銅": "bronze", "gold": "gold", "rainbow": "rainbow",
                 "レインボー": "rainbow", "": None, None: None, "紫": None, "UR": None}
        for raw, tier in cases.items():
            self.assertEqual(pe.parse_ex_tier(raw), tier, raw)

    def test_numbers(self):
        self.assertEqual(pe.parse_int("529,253"), 529253)
        self.assertEqual(pe.parse_int("+10,000人"), 10000)
        self.assertIsNone(pe.parse_int("abc"))
        self.assertIsNone(pe.parse_int(True))
        self.assertEqual(pe.parse_pair("6/35"), (6, 35))
        self.assertIsNone(pe.parse_pair("6/"))

    def test_ex_skill_name_never_sets_tier(self):
        # A bare name (even one containing 金) has an unknown tier: the tier is its own reading.
        self.assertIsNone(pe.ExSkill.from_reading("金色のステージ").tier)


class SummaryTests(unittest.TestCase):
    def test_demo_flow_summary(self):
        s = pe.build_summary(pe.demo_observations())
        self.assertEqual(s.rank, "B+")
        self.assertEqual(s.stats, {"vo": 1492, "da": 400, "vi": 339, "me": 656})
        self.assertEqual(s.final_fans, 529253)
        self.assertEqual(s.sp_lost, 248)          # FesBirthConfirm not captured: SP shown at birth is lost
        self.assertTrue(s.true_end)
        self.assertEqual(s.communication_level, (6, 35))
        self.assertIn("ex_skills", s.unknowns)
        self.assertIn("knowhow_books", s.unknowns)
        self.assertIsNone(s.best_ex_tier)

    def test_unknowns_stay_unknown(self):
        s = pe.build_summary([("TotalEval", {"rank": "???"}), ("Reward", {"ex_skills": [{"name": "X"}]})])
        self.assertIsNone(s.rank)
        self.assertEqual(s.stats, {})
        self.assertIsNone(s.true_end)               # flow not finished: neither seen nor ruled out
        for key in ("rank", "final_fans", "stats", "sp_lost", "knowhow_books", "trust_level", "ex_tier"):
            self.assertIn(key, s.unknowns)
        # 2026-10-10: a missing TE commu is not an unread field (the game skips it for a P card that already reached
        # True End); it is an info notification instead.
        self.assertNotIn("true_end", s.unknowns)
        note = next(n for n in pe.notifications(s) if n["key"] == "true_end_unseen")
        self.assertEqual(note["tone"], "info")
        self.assertEqual(s.ex_skills[0].tier, None)

    def test_finished_without_te_is_false(self):
        s = pe.build_summary([("TotalEval", {"rank": "C"}), ("MissionPopup", {"mission_text": "ログインしよう"})])
        self.assertIs(s.true_end, False)

    def test_garbage_readings_do_not_raise(self):
        s = pe.build_summary([("FesBirth", {"stats": "x", "live_skills": [1, None, " ok "]}),
                              ("Reward", {"ex_skills": [None, 3, "名前"], "knowhow_books": [{"level": 99}, "本"]}),
                              ("Unknown", {"rank": "S"}), ("ClearReward", {"communication_level": [1]})])
        self.assertEqual(s.live_skills, ("ok",))
        self.assertEqual([e.name for e in s.ex_skills], ["名前"])
        self.assertEqual([b.level for b in s.knowhow_books], [None, None])
        self.assertIsNone(s.communication_level)
        self.assertNotIn("Unknown", s.screens_seen)

    def test_conflicting_reads_are_reported(self):
        s = pe.build_summary([("TotalEval", {"rank": "B"}), ("TotalEval", {"rank": "A"})])
        self.assertEqual(s.rank, "B")
        self.assertIn("conflict:rank", s.unknowns)

    def test_full_flow_payload_round_trips_json(self):
        c = pe.EndCollector(wing_won=True)
        for screen, r in full_flow():
            pe.observe_end_screen(c, screen, r)
        payload = pe.summary_payload(c, stop_reason="produce_end_review")
        doc = json.loads(json.dumps(payload, ensure_ascii=False))
        self.assertEqual(doc["summary"]["best_ex_tier"], "rainbow")
        self.assertEqual([e["tier"] for e in doc["summary"]["ex_skills"]], ["rainbow", "gold", "silver"])
        self.assertEqual(doc["summary"]["knowhow_books"], [{"name": None, "level": 4, "count": 1}])
        self.assertTrue(pe.payload_is_safe(doc))


class RecommendationTests(unittest.TestCase):
    def summary(self, rank=None, tier=None, te=None):
        ex = (pe.ExSkill("x", tier),) if tier else ()
        return pe.ProduceEndSummary(rank=rank, ex_skills=ex, true_end=te)

    def test_default_rules_keep(self):
        self.assertEqual(pe.recommend(self.summary("D"))["suggestion"], "keep")
        self.assertEqual(pe.recommend(self.summary("D"))["reasons"], ["no_release_rule"])
        self.assertIn("ex_tier_rainbow", pe.recommend(self.summary("D", "rainbow"))["reasons"])
        self.assertIn("ex_tier_gold", pe.recommend(self.summary(None, "gold"))["reasons"])
        self.assertIn("rank_B+", pe.recommend(self.summary("B+"))["reasons"])
        self.assertIn("true_end", pe.recommend(self.summary("F", te=True))["reasons"])

    def test_release_rule_is_opt_in_and_overridden_by_keep_rules(self):
        rules = {"release_below_rank": "C", "keep_if_true_end": False}
        self.assertEqual(pe.recommend(self.summary("D"), rules)["suggestion"], "release_candidate")
        self.assertEqual(pe.recommend(self.summary("C"), rules)["suggestion"], "keep")
        self.assertEqual(pe.recommend(self.summary(None), rules)["suggestion"], "undecided")
        self.assertEqual(pe.recommend(self.summary("D", "rainbow"), rules)["suggestion"], "keep")
        self.assertEqual(pe.recommend(self.summary("D", "silver"), rules)["suggestion"], "release_candidate")
        self.assertEqual(pe.recommend(self.summary("D", te=True), {"release_below_rank": "C"})["suggestion"], "keep")
        no_tier_rule = {"release_below_rank": "C", "keep_if_ex_tier_at_least": None, "keep_if_true_end": False}
        self.assertEqual(pe.recommend(self.summary("D", "rainbow"), no_tier_rule)["suggestion"], "release_candidate")

    def test_rules_validation(self):
        for bad in ({"nope": 1}, {"keep_if_ex_tier_at_least": "platinum"}, {"release_below_rank": "Z"},
                    {"keep_if_true_end": "yes"}):
            with self.assertRaises(ValueError):
                pe.EndRules.from_mapping(bad)

    def test_never_auto_delete(self):
        ranks = (None,) + pe.RANKS
        tiers = (None,) + pe.EX_TIERS
        rule_sets = [None, {"release_below_rank": "S"}, {"release_below_rank": "SS+", "keep_if_ex_tier_at_least": None,
                                                         "keep_if_rank_at_least": None, "keep_if_true_end": False}]
        for rank, tier, te, rules in itertools.product(ranks, tiers, (None, True, False), rule_sets):
            rec = pe.recommend(self.summary(rank, tier, te), rules)
            self.assertEqual(rec["default_choice"], "keep")
            self.assertIs(rec["requires_user_confirmation"], True)
            self.assertIsNone(rec["auto_action"])
            self.assertIsNone(rec["knowhow_book"]["auto_action"])
            self.assertNotIn("release", rec["choices"])
            self.assertNotIn("delete", rec["choices"])

    def test_payload_is_safe_rejects_tampering(self):
        c = pe.EndCollector()
        payload = pe.summary_payload(c)
        self.assertTrue(pe.payload_is_safe(payload))
        for mutate in (lambda p: p.update(auto_delete=True),
                       lambda p: p["recommendation"].update(auto_action="release"),
                       lambda p: p["recommendation"].update(default_choice="later_in_game"),
                       lambda p: p["recommendation"]["knowhow_book"].update(auto_action="sell")):
            bad = json.loads(json.dumps(payload))
            mutate(bad)
            self.assertFalse(pe.payload_is_safe(bad))


class NotificationTests(unittest.TestCase):
    def notes(self, prefs=None, **reward):
        s = pe.build_summary(full_flow(**reward))
        return pe.notifications(s, prefs)

    def test_triggers(self):
        keys = [n["key"] for n in self.notes()]
        for key in ("ex_rainbow", "ex_gold", "knowhow_book", "true_end", "sp_lost"):
            self.assertIn(key, keys)
        rainbow = next(n for n in self.notes() if n["key"] == "ex_rainbow")
        self.assertEqual(rainbow["message"], "获得虹色 EX 技能：A")
        self.assertNotIn("ex_tier_unread", keys)

    def test_prefs_turn_off_ex_reminders_only(self):
        prefs = {"notify": {"produce_end_ex_rainbow": False, "produce_end_ex_gold": False}}
        keys = [n["key"] for n in self.notes(prefs, ex_skills=[{"name": "A", "tier": "rainbow"}, {"name": "B"}])]
        self.assertNotIn("ex_rainbow", keys)
        self.assertIn("ex_tier_unread", keys)       # safety-ish notes are not switchable
        self.assertIn("unknowns", keys)              # knowhow_books unread in this flow

    def test_silver_and_bronze_do_not_remind(self):
        keys = [n["key"] for n in self.notes(ex_skills=[{"tier": "銀"}, {"tier": "銅"}], knowhow_books=[])]
        self.assertFalse({"ex_rainbow", "ex_gold"} & set(keys))

    def test_release_candidate_note(self):
        s = pe.ProduceEndSummary(rank="D", true_end=False)
        rec = pe.recommend(s, {"release_below_rank": "C"})
        msgs = [n["message"] for n in pe.notifications(s, None, rec)]
        self.assertTrue(any("Maa 不会执行" in m and "默认保留" in m for m in msgs))

    def test_notify_keys_fit_host_sanitizer(self):
        # UiProfileStore: notify keys ^[a-z][a-z0-9_]{0,31}$, at most 16 in total (settings already uses 6).
        for key in pe.NOTIFY_PREFS.values():
            self.assertRegex(key, r"^[a-z][a-z0-9_]{0,31}$")
        self.assertLessEqual(6 + len(pe.NOTIFY_PREFS), 16)


class ThirdDemoTests(unittest.TestCase):
    """Third demo: 諦める -> 評価, the 獲得報酬 page notice, a level-up animation and a scrolled Ex list."""

    def test_evaluation_is_not_a_win(self):
        c = pe.EndCollector()
        c.observe("Evaluation", {"final_fans": 408})
        self.assertIsNone(c.summary().wing_won)          # 社長からの評価 also follows an abandoned Produce

    def test_reward_page_notice_is_not_a_dialog(self):
        texts = ["獲得報酬", "スタミナが無い場合や、保議・売却を行う場合", "再抽選できません", "保護", "売却",
                 "ノウハウブックを選択してください", "再抽選1/1", "OK"]
        self.assertEqual(pe.end_screen_gate("Reward", texts)["action"], "handover")
        dialog = texts + ["以下のノウハウブックを売却します", "キャンセル"]
        self.assertEqual(pe.end_screen_gate("Reward", dialog)["action"], "hard_stop")

    def test_animated_and_scrolled_fields(self):
        c = pe.EndCollector()
        c.observe("ClearReward", {"trust_level": 9, "communication_level": "3/35"})
        c.observe("ClearReward", {"trust_level": 9, "communication_level": "4/35"})   # LEVEL UP animation
        c.observe("Reward", {"ex_skills": [{"name": "Visual+10", "idol": "x", "target": "support"},
                                           {"name": "メンタル上限+5", "idol": "y", "tier": "bronze"}]})
        c.observe("Reward", {"ex_skills": [{"name": "Visual+10", "idol": "x", "target": "support", "tier": "銅"},
                                           {"name": "Vocal初期値+10", "idol": "y", "tier": None}]})
        summary = c.summary()
        self.assertEqual(summary.communication_level, (4, 35))
        self.assertNotIn("conflict:communication_level", summary.unknowns)
        self.assertEqual([(e.name, e.tier) for e in summary.ex_skills],
                         [("Visual+10", "bronze"), ("メンタル上限+5", "bronze"), ("Vocal初期値+10", None)])
        self.assertIn("ex_tier", summary.unknowns)


class GateTests(unittest.TestCase):
    def test_wing_nav_end_flow_names_match(self):
        from agent.core import wing_nav
        self.assertTrue(set(pe.END_SCREENS) - {"TrueEndCommu", "MissionPopup"} <= set(wing_nav.END_FLOW))
        for screen in pe.END_SCREENS:
            self.assertIn(screen, wing_nav.RULES)
        self.assertEqual(set(pe.READING_FIELDS), set(pe.END_SCREENS))

    def test_non_destructive_screens_continue(self):
        for screen in ("Evaluation", "FesBirth", "FesBirthConfirm", "TotalEval", "ClearReward", "FesDetail"):
            self.assertEqual(pe.end_screen_gate(screen, ["OK", "次へ"], dialog=screen == "FesBirthConfirm")["action"],
                             "continue", screen)
        self.assertEqual(pe.end_screen_gate("MissionPopup", ["OK", "ミッションへ"])["action"], "finish")

    def test_reward_hands_over_by_default(self):
        texts = [("獲得報酬", (40, 10, 140, 50)), ("保護", (723, 112, 122, 58)), ("売却", (851, 112, 115, 58)),
                 ("再抽選", (909, 624, 166, 77)), ("OK", (1094, 624, 167, 77))]
        self.assertEqual(pe.end_screen_gate("Reward", texts), {"action": "handover", "reason": "produce_end_review"})
        self.assertEqual(pe.end_screen_gate("Reward", texts, config=pe.EndGateConfig(pause_at_reward=False))["action"],
                         "continue")

    def test_destructive_dialogs_hard_stop(self):
        for screen, text in (("Reward", "このノウハウブックを売却しますか？"), ("Reward", "再抽選しますか？体力30"),
                             ("FesDetail", "フェスアイドルを移籍しますか"), ("ClearReward", "所持上限に達しました"),
                             ("FesBirthConfirm", "ジュエルを消費して枠拡張"), ("FesDetail", "削除")):
            gate = pe.end_screen_gate(screen, [text], dialog=True)
            self.assertEqual(gate["action"], "hard_stop", text)
            self.assertEqual(gate["reason"], "destructive_dialog")
        # Even without a detected modal, those words outside the Reward page buttons stop the flow.
        self.assertEqual(pe.end_screen_gate("FesDetail", ["売却"])["action"], "hard_stop")
        self.assertEqual(pe.end_screen_gate("Reward", ["売却しますか"])["action"], "hard_stop")

    def test_unknown_dialog_and_screen_stop(self):
        self.assertEqual(pe.end_screen_gate("ClearReward", ["OK"], dialog=True)["reason"], "unknown_end_dialog")
        self.assertEqual(pe.end_screen_gate("Hub", [])["reason"], "not_an_end_screen")
        self.assertEqual(pe.end_screen_gate(None, [])["action"], "hard_stop")

    def test_sp_loss_threshold_is_opt_in(self):
        cfg = pe.EndGateConfig(max_sp_lost=0)
        self.assertEqual(pe.end_screen_gate("FesBirthConfirm", [], dialog=True, readings={"sp_lost": 248},
                                            config=cfg)["reason"], "sp_would_be_lost")
        self.assertEqual(pe.end_screen_gate("FesBirthConfirm", [], dialog=True, config=cfg)["reason"], "sp_lost_unread")
        self.assertEqual(pe.end_screen_gate("FesBirthConfirm", [], dialog=True, readings={"sp_lost": 0},
                                            config=cfg)["action"], "continue")

    def test_trust_level_max_resumes_settlement_without_losing_reward_or_repeating_click(self):
        import json
        from agent.core import wing_nav as nav

        opts = nav.RunOptions(mode="start", from_home=True, input_enabled=True)
        rt = nav.WingNavRuntime(options=opts, params={"end": {"read": False, "press_ok": True}})
        rt.begin()
        rt.decide("Evaluation", {"final_fans": 256000})
        rt.decide("ClearReward", {"trust_level": 9, "rewards": ["reward"]})
        rt.memory.reward_review = {
            "done": True, "pending": None, "ingested": True, "rerolls": 1,
            "books": {0: {"title": "book", "rows": [{"name": "knowhow", "level": 5}], "protected": True}},
            "ex": [{"name": "skill", "tier": "gold"}],
        }
        reward = rt.decide("Reward")
        self.assertEqual(reward.intent, "reward_ok")
        self.assertEqual(rt.act("Reward", reward), (True, "sent"))
        self.assertIn("TrustLevelMax", rt.expect_screens(nav.RULES["Reward"].expect))

        def resume(prior):
            mem = nav.RunMemory()
            mem.restore(json.loads(json.dumps(prior.memory.snapshot(), ensure_ascii=False)))
            new = nav.WingNavRuntime(mem, options=opts)
            new.begin()
            return new

        restored = resume(rt)
        advance = restored.decide("TrustLevelMax")
        self.assertEqual(advance.intent, "trust_level_max_next")
        self.assertNotIn(advance.intent, nav.CONSUMING_INTENTS)
        self.assertEqual(restored.act("TrustLevelMax", advance), (True, "sent"))
        self.assertEqual(restored.decide("TrustLevelMax").reason, "trust_level_max_unconfirmed")
        expected = restored.expect_screens(nav.RULES["TrustLevelMax"].expect)
        self.assertIn("Home", expected)
        self.assertNotIn("TrustLevelMax", expected)
        self.assertNotIn("Reward", expected)

        after_click = resume(restored)
        self.assertEqual(after_click.decide("TrustLevelMax").reason, "trust_level_max_unconfirmed")
        self.assertEqual(after_click.decide("Home").reason, "produce_end_home_unverified")
        self.assertEqual(after_click.decide("Home", {"home_produce_resume_label": True}).action, "stop")
        finish = after_click.decide("Home", {"home_produce_label": True})
        self.assertEqual((finish.action, finish.reason), ("finish", "produce_finished_home"))
        result = finish.detail["payload"]["summary"]
        self.assertEqual(result["trust_level"], 10)
        self.assertEqual(result["rewards"], ["reward"])
        self.assertEqual(result["knowhow_books"][0]["name"], "book")
        self.assertTrue(result["knowhow_books"][0]["protected"])
        self.assertEqual(result["ex_skills"][0]["name"], "skill")
        self.assertEqual(result["reward_review"]["rerolls"], 1)
        self.assertTrue(after_click.memory.reward_review["ingested"])
        self.assertFalse(after_click.memory.start_attempted)
        self.assertEqual(after_click.acts, 0)

    def test_level_two_can_follow_another_level_only_on_exact_progress(self):
        from agent.core import wing_nav as nav

        rt = nav.WingNavRuntime(options=nav.RunOptions(mode="start", from_home=True, input_enabled=True),
                                params={"end": {"read": False, "press_ok": True}})
        rt.begin()
        for level in (2, 3):
            decision = rt.decide("TrustLevelMax", {"trust_level": level})
            self.assertEqual(decision.intent, "trust_level_max_next")
            self.assertEqual(rt.act("TrustLevelMax", decision), (True, "sent"))
            for stale in (None, level, level + 2):
                self.assertFalse(rt.next_trust_level(stale))
        # The tap did not advance the page (issue 2026-12-28): the same level is tapped once more, then it stops.
        again = rt.decide("TrustLevelMax", {"trust_level": 3})
        self.assertEqual(again.intent, "trust_level_max_next")
        self.assertEqual(rt.act("TrustLevelMax", again), (True, "sent"))
        self.assertEqual(rt.decide("TrustLevelMax", {"trust_level": 3}).reason, "trust_level_max_unconfirmed")

    def test_trust_level_up_records_parsed_level_without_hardcoding_ten(self):
        from agent.core import wing_nav as nav

        opts = nav.RunOptions(mode="start", from_home=True, input_enabled=True)
        rt = nav.WingNavRuntime(options=opts, params={"end": {"read": False, "press_ok": True}})
        rt.begin()
        rt.decide("ClearReward", {"trust_level": 7, "communication_level": "6/35", "rewards": ["reward"]})
        advance = rt.decide("TrustLevelMax", {"trust_level": 8})
        self.assertEqual(advance.intent, "trust_level_max_next")
        self.assertEqual(rt.act("TrustLevelMax", advance), (True, "sent"))
        finish = rt.decide("Home", {"home_produce_label": True})
        self.assertEqual((finish.action, finish.reason), ("finish", "produce_finished_home"))
        self.assertEqual(finish.detail["payload"]["summary"]["trust_level"], 8)


class UiStaticTests(unittest.TestCase):
    def test_dialog_has_no_destructive_button(self):
        js = (ROOT / "ui/components/produce-end.js").read_text(encoding="utf-8")
        self.assertNotIn("bridge.request", js)
        self.assertNotIn("postMessage", js)
        labels = re.findall(r'h\("button"[^)]*\)[^,]*,\s*([^)]+)\)', js)
        self.assertTrue(labels)
        for label in labels:
            for word in ("删除", "移籍", "売却", "解放", "delete", "release"):
                self.assertNotIn(word, label)

@unittest.skipUnless(shutil.which("node"), "node not installed")
class UiHelperTests(unittest.TestCase):
    def test_clean_payload_and_notifications(self):
        c = pe.EndCollector(wing_won=True)
        for screen, r in full_flow(ex_skills=[{"name": "A", "tier": "rainbow"}, {"name": "B", "tier": "gold"}, {"name": "C"}],
                                     knowhow_books=[{"level": 4}]):
            c.observe(screen, r)
        payload = pe.summary_payload(c)
        tampered = json.loads(json.dumps(payload))
        tampered["auto_delete"] = True
        tampered["recommendation"].update(default_choice="release", auto_action="release", suggestion="delete_now")
        script = (
            "import './tests/fixtures/ui/fake_dom.mjs';"
            "import { cleanEndPayload, endView, rewardWaiting } from './ui/components/produce-end.js';"
            "const [payload, tampered] = JSON.parse(process.argv[1]);"
            "const clean = cleanEndPayload(payload), bad = cleanEndPayload(tampered);"
            "const text = (c, o) => endView(c, o).map((n) => n.textContent);"
            "const books = [{ name: 'x', idol: '月岡恋鐘', count: 1, level: 5, protected: true, rows: [{ name: 'Vocal上限++', level: 5 }] }];"
            "const waiting = { ...clean, stopReason: 'produce_end_review' };"
            "const empty = cleanEndPayload({ version: 1, summary: {} });"
            "console.log(JSON.stringify({ clean, bad, view: text(clean), buttons: endView({ ...clean, books }, { onLibrary() {} })[2].childNodes.map((b) => b.textContent),"
            " book: text({ ...clean, books }, { wanted: [{ name: 'Vocal上限++' }] })[1], waits: [rewardWaiting(clean), rewardWaiting(waiting)],"
            " todo: text(waiting)[1], past: text(waiting, { past: true })[1], missing: text({ ...clean, rewardMissing: ['book_2', 'ex_skills'] })[1],"
            " empty: text(empty), none: cleanEndPayload({ version: 2, summary: {} }) }));")
        result = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps([payload, tampered], ensure_ascii=False)],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        clean, bad = out["clean"], out["bad"]
        self.assertEqual(clean["rank"], "B+")
        self.assertEqual([e["tier"] for e in clean["ex"]], ["rainbow", "gold", None])
        self.assertEqual(clean, bad)                         # nothing in the file can add an action to the view
        head, body, foot = out["view"]
        self.assertEqual(head, "B+W.I.N.G. 优胜True End粉丝 52.9万")
        for text in ("虹A", "金B", "其余 EX 技能1", "最高 Lv.4"):
            self.assertIn(text, body)
        self.assertNotIn("未读", body)                       # parts that were not read are left out
        self.assertEqual((foot, out["buttons"]), ("确定", ["查看书库", "确定"]))
        self.assertIn("月岡恋鐘命中目标已锁定Vocal上限++5", out["book"])
        self.assertEqual(out["waits"], [False, True])
        self.assertIn("奖励待领取在游戏里按 OK", out["todo"])
        self.assertNotIn("奖励待领取", out["past"])
        self.assertIn("未读完：第 2 本ノウハウブック、Exスキル 列表", out["missing"])
        self.assertEqual(out["empty"], ["W.I.N.G. 已结束", "", "确定"])
        self.assertIsNone(out["none"])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class StoredIdolNameTests(unittest.TestCase):
    def test_a_stored_misread_name_gets_the_right_name_and_cover(self):
        payload = {"version": 1, "summary": {
            "ex_skills": [{"name": "Vocal初期値+10", "tier": "gold", "target": "support", "idol": "幽谷鼎子"}],
            "knowhow_books": [{"name": "【ギンコ・ビローバ】樋ロ円香", "idol": "樋ロ円香", "level": 1, "count": 1},
                              {"name": "283プロのノウハウブック", "idol": None, "level": 1, "count": 1}]}}
        script = ("import './tests/fixtures/ui/fake_dom.mjs';"
                  "import { cleanEndPayload, endView } from './ui/components/produce-end.js';"
                  "import { bookCover } from './ui/components/idol-art.js';"
                  "const clean = cleanEndPayload(JSON.parse(process.argv[1]));"
                  "console.log(JSON.stringify({ books: clean.books.map((b) => [b.idol, b.name]), ex: clean.ex[0].idol,"
                  " view: endView(clean)[1].textContent, cover: bookCover(clean.books[0].idol).textContent }));")
        result = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps(payload, ensure_ascii=False)],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["books"], [["樋口円香", "【ギンコ・ビローバ】樋口円香"], [None, "283プロのノウハウブック"]])
        self.assertEqual(out["ex"], "幽谷霧子")
        self.assertTrue(out["cover"])                        # a cover without an idol has no name on it
        self.assertIn(out["cover"] + "樋口円香", out["view"])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class UnseenEndTests(unittest.TestCase):
    def test_an_end_result_is_shown_again_until_it_was_closed(self):
        script = ("import { endUnseen } from './ui/components/produce-end.js';"
                  "const now = Date.parse('2026-12-24T12:00:00+11:00'), at = (d) => ({ writtenAt: new Date(now - d * 86400e3).toISOString() });"
                  "const a = at(1), b = at(3), c = at(9);"
                  "console.log(JSON.stringify([endUnseen(a, null, now), endUnseen(a, a.writtenAt, now), endUnseen(b, null, now), endUnseen(b, c.writtenAt, now),"
                  " endUnseen(c, 'x', now), endUnseen(null, null, now)]));")
        result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [True, False, False, True, False, False])


class FinalResultTests(unittest.TestCase):
    """優勝 and True End from how far the run got; fans of the live run of 2026-10-10."""

    SEASON = [("Hub", None), ("RankPyramid", 495363), ("RankPyramid", 520348), ("HubSemiFinal", None), ("LiveConfirm", None), ("Live", None)]
    FINAL = [("HubFinal", None), ("LiveConfirm", None), ("Live", None), ("RankPyramid", 530000)]

    def end(self, steps, final_fans, difficulty="middle"):
        from agent.core import wing_nav as nav

        rt = nav.WingNavRuntime(options=nav.RunOptions())
        for screen, fans in steps:
            rt._note_final_fans(screen, {"fans": fans} if fans else {})
        return nav.wing_result(rt.memory.final_fans, final_fans, difficulty)

    def test_both_lives_passed_with_500000_fans_is_a_true_end(self):
        played = [*self.SEASON, ("RankPyramid", 524884), *self.FINAL]     # read while the number counts up
        self.assertEqual(self.end(played, 535348), (True, True))
        self.assertEqual(self.end(played, None), (True, True))            # 社長からの評価 not read
        self.assertEqual(self.end(played, 53534), (True, True))           # misread: smaller than before
        self.assertEqual(self.end(played, 535348, "beginner"), (True, False))
        self.assertEqual(self.end([("ResumeDialog", 525348), *self.FINAL], 535348), (True, True))

    def test_fewer_fans_is_a_win_without_true_end(self):
        played = [("Hub", 300000), ("HubSemiFinal", None), ("Live", None), ("RankPyramid", 305000), *self.FINAL[:3]]
        self.assertEqual(self.end(played, 315000), (True, False))
        self.assertEqual(self.end(played, None), (True, None))

    def test_a_lost_live_is_no_win(self):
        lost_semi = [*self.SEASON, ("RankPyramid", 520348)]               # live 2026-10-14: same pages as a pass, no 決勝 Hub
        self.assertEqual(self.end(lost_semi, 520348), (False, False))
        self.assertEqual(self.end([*self.SEASON, ("RankPyramid", 524884), *self.FINAL], 525348), (False, False))
        self.assertEqual(self.end([("Hub", 900)], 900), (False, False))   # season not passed

    def test_unknown_without_the_way_there(self):
        self.assertEqual(self.end([], 535348), (None, None))
        self.assertEqual(self.end([("ResumeDialog", 525348)], 535348), (None, None))
        self.assertEqual(self.end([("Hub", 200000)], 535348), (None, None))      # played on by hand

    def test_the_summary_uses_the_result(self):
        c = pe.EndCollector("wing", True)
        c.true_end_met = True
        s = pe.EndCollector.restore(c.snapshot()).summary()
        self.assertEqual((s.wing_won, s.true_end), (True, True))
        self.assertIn("达成 True End", [n["message"] for n in pe.notifications(s)])

    def test_the_note_survives_a_segment_and_true_end_means_won(self):
        from agent.core import wing_nav as nav

        memory = nav.WingNavRuntime(options=nav.RunOptions()).memory
        memory.final_fans = {"stage": "live", "before": 525348}
        other = nav.WingNavRuntime(options=nav.RunOptions()).memory
        other.restore(memory.snapshot())
        self.assertEqual(other.final_fans, {"stage": "live", "before": 525348})
        self.assertIs(pe.EndCollector("wing", None, True).summary().wing_won, True)
        self.assertIsNone(pe.EndCollector("halo", None, True).summary().wing_won)
        self.assertIsNone(pe.EndCollector("wing").summary().wing_won)


# 周常 split out of W.I.N.G. T.E.: saved UI profiles with 「Produce目标」=「周常」 move to the separate


def legacy_profile(enabled=True, removed=()):
    return {"schema_version": 1, "preset": None, "removed_tasks": list(removed), "tasks": [
        {"name": "Shop", "enabled": True, "option": {}},
        {"name": "AutoProduce", "enabled": enabled, "option": {"Produce目标": "周常", "Produce难度": "Middle",
                                                                "Produce休息阈值": "25%", "ProduceP道具": "手帐+羁绊"}},
        {"name": "Business", "enabled": True, "option": {}},
    ]}


class MigrationPythonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = ui_schema.export_schema()

    def test_weekly_goal_moves_to_the_separate_task(self):
        out = ui_schema.migrate_legacy_profile(self.schema, legacy_profile())
        names = [t["name"] for t in out["tasks"]]
        self.assertEqual(names, ["Shop", "AutoProduce", "WeeklyProduce", "Business"])
        auto, weekly = out["tasks"][1], out["tasks"][2]
        self.assertFalse(auto["enabled"])
        self.assertNotIn("Produce目标", auto["option"])                       # -> default True End
        self.assertEqual((auto["option"]["Produce休息阈值"], auto["option"]["ProduceP道具"]), ("20%", "不带"))
        self.assertEqual(weekly, {"name": "WeeklyProduce", "enabled": True, "option": {}})
        self.assertEqual(out["removed_tasks"], [])

    def test_unchecked_or_removed_entries_stay_so(self):
        out = ui_schema.migrate_legacy_profile(self.schema, legacy_profile(enabled=False))
        self.assertFalse(out["tasks"][2]["enabled"])
        out = ui_schema.migrate_legacy_profile(self.schema, legacy_profile(removed=["AutoProduce"]))
        self.assertEqual(out["removed_tasks"], ["AutoProduce", "WeeklyProduce"])

    def test_migrated_profile_runs_and_never_starts_weekly_input(self):
        config = ui_schema.profile_to_run_config(self.schema, legacy_profile())
        by_name = {t["name"]: t for t in config["tasks"]}
        self.assertFalse(by_name["AutoProduce"]["enabled"])
        self.assertTrue(by_name["WeeklyProduce"]["enabled"])
        # Shop's default plus the weekly Auto start: since 2026-11-21 ticking WeeklyProduce is the stamina consent
        self.assertEqual(config.get("allow_spend"), ["shop-exchange-confirm", "weekly-auto-start"])
        plans = run_tasks.plan_tasks(run_tasks.load_interface(), config)
        weekly = next(p for p in plans if p.name == "WeeklyProduce")
        self.assertEqual(weekly.entry, "SC.WeeklyProduce.Entry")              # official Auto; every click disabled

    def test_current_profiles_are_unchanged(self):
        current = {"schema_version": 1, "preset": None, "removed_tasks": [], "tasks": [
            {"name": "AutoProduce", "enabled": True, "option": {"Produce目标": "True End", "Produce休息阈值": "10%"}}]}
        self.assertEqual(ui_schema.migrate_legacy_profile(self.schema, current), current)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class MigrationJsTests(unittest.TestCase):
    def test_js_matches_python_and_sanitize_keeps_the_result(self):
        cases = {"on": legacy_profile(), "off": legacy_profile(enabled=False),
                 "removed": legacy_profile(removed=["AutoProduce"])}
        script = ("import { migrateLegacyProfile, sanitizeProfile } from './ui/components/store.js';"
                  "import { readFileSync } from 'node:fs';"
                  "const schema = JSON.parse(readFileSync('ui/fixtures/schema.json', 'utf8'));"
                  f"const cases = {json.dumps(cases, ensure_ascii=False)};"
                  "const out = {};"
                  "for (const [k, p] of Object.entries(cases)) { const s = sanitizeProfile(schema, p, null);"
                  " out[k] = { migrated: migrateLegacyProfile(schema, p),"
                  "  sanitized: s.tasks.filter((t) => ['AutoProduce', 'WeeklyProduce'].includes(t.name))"
                  "   .map((t) => [t.name, t.enabled, t.option['Produce目标'] ?? null, t.option['Produce休息阈值'] ?? null]),"
                  "  removed: s.removed_tasks }; }"
                  "console.log(JSON.stringify(out));")
        result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        schema = ui_schema.export_schema()
        for key, profile in cases.items():
            with self.subTest(key):
                self.assertEqual(out[key]["migrated"], ui_schema.migrate_legacy_profile(schema, profile))
        self.assertEqual(out["on"]["sanitized"], [["AutoProduce", False, "True End", "20%"],
                                                  ["WeeklyProduce", True, None, None]])
        self.assertEqual(out["off"]["sanitized"][1], ["WeeklyProduce", False, None, None])
        self.assertIn("WeeklyProduce", out["removed"]["removed"])
