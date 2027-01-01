"""283 Stage 自动编队 selector (agent/core/stage283_team.py): synthetic cards only, no private data, no input."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.core import stage283_team as st
from agent.core import wing_team_edit as wte
from tools import stage283_team_advisor as advisor
from agent.core import stage283_card_power as power


def card(card_id, rarity="SSR", lb4=80, method="GeneralGasha", date="2022-01-01"):
    kind = "P" if card_id.startswith("1") else "S"
    return {"scdb": {"get_method": method}, "implementation_date": date,
            "card_id": card_id, "kind": kind, "idol": f"idol{card_id[3:6]}", "rarity": f"{kind}_{rarity}",
            "max_levels": {"4": lb4, "0": lb4 - 20}}


# 10-digit ids: [type][0][rarity: 4 SSR, 3 SR][idol 3 digits][serial]; idol numbers 001.. are regular idols.
P = {"1040010010": "Vocal", "1040020010": "Dance & Vocal", "1030030010": "Visual"}
S = {"2040040010": "Vocal", "2040050010": "Vocal", "2040060010": "Vocal", "2040070010": "Vocal",
     "2040080010": "Dance", "2040090010": "Dance", "2030100010": "Vocal", "2040010020": "Vocal",
     "2040910010": "Vocal",     # 七草はづき: a normal support card in 283
     "2048010010": "Vocal"}     # external collaboration idol (801): not a verified 283 scenario


def library(extra=()):
    cards = {i: card(i, "SR" if i[2] == "3" else "SSR") for i in [*P, *S]}
    for i in extra:
        cards[i] = card(i)
    return cards


def specs(extra=None):
    table = {i: st.specialty_attrs(t) for i, t in {**P, **S, **(extra or {})}.items()}
    return table


def owned(p=tuple(P), s=tuple(S), details=None):
    return {"p": list(p), "s": list(s), "details": details or {}}


class SpecialtyTests(unittest.TestCase):
    def test_specialty_attrs(self):
        self.assertEqual(st.specialty_attrs("Vocal"), ("Vo",))
        self.assertEqual(st.specialty_attrs("Dance & Vocal"), ("Da", "Vo"))
        self.assertEqual(st.specialty_attrs("Dance (Vocal)"), ("Da", "Vo"))
        self.assertEqual(st.specialty_attrs("Balanced"), ())
        self.assertEqual(st.specialty_attrs(None), ())
        manifest = {"p_cards": [{"id": "1040010010", "specialty": "Visual & Vocal"}], "cards": [{"id": 2040040010}]}
        self.assertEqual(st.specialties_from_manifest(manifest), {"1040010010": ("Vi", "Vo"), "2040040010": ()})


class ChooseTests(unittest.TestCase):
    def test_ur_limit_on_main_team_alternatives_locks_and_reused_picks(self):
        ur = ["2050110010", "2050120010"]
        lib = {**library(), **{k: card(k, "UR", lb4=90) for k in ur}}
        own, kwargs = owned(s=[*S, *ur]), dict(specialties=specs(dict.fromkeys(ur, "Vocal")), main_attr="Vo")
        pick = st.choose(own, lib, **kwargs)
        self.assertEqual(len(set(ur) & set(pick["s_cards"])), 1)
        self.assertEqual(st.choose(own, lib, lock=ur, **kwargs)["status"], "rejected")
        self.assertEqual(st.choose(own, lib, pick=["1040010010", *ur, "2040040010", "2040050010"],
                                   **kwargs)["status"], "rejected")
        for alt in st.compare(own, lib, **kwargs)["alternatives"]:
            self.assertLessEqual(len(set(ur) & set(alt["s_cards"])), 1)

    def test_auto_attribute_follows_s_cards_and_rules(self):
        team = st.choose(owned(), library(), specialties=specs())
        self.assertEqual(team["status"], "ok")
        self.assertEqual((team["main_attr"], team["attr_source"]), ("Vo", "s_cards"))
        # P: Vocal specialty first; the 001 idol then cannot be an S card (no idol twice)
        self.assertEqual(team["p_card"], "1040010010")
        self.assertEqual(team["s_cards"], ["2040040010", "2040050010", "2040060010", "2040070010"])
        self.assertEqual(len(set(team["idols"])), 5)
        self.assertNotIn("2040910010", team["s_cards"])
        self.assertNotIn("2040910010", team["excluded"])       # 七草はづき: Guest-only in Produce, a support card in 283
        self.assertEqual(team["excluded"]["2048010010"], "not_eligible")       # external collaboration idol
        self.assertEqual(team["excluded"]["2030100010"], "rarity_below_min")   # SR S card
        self.assertIn("stage_skills_unknown", team["notes"])

    def test_fixed_attribute_fills_with_other_cards(self):
        team = st.choose(owned(), library(), specialties=specs(), main_attr="Da")
        self.assertEqual((team["main_attr"], team["attr_source"]), ("Da", "fixed"))
        self.assertEqual(team["p_card"], "1040020010")                         # "Dance & Vocal" can be a Da card
        self.assertEqual(set(team["s_cards"][:2]), {"2040080010", "2040090010"})
        self.assertIn("s_off_attr:2", team["notes"])
        self.assertEqual(len(set(team["idols"])), 5)

    def test_best_p_keeps_the_best_s_idols(self):
        # the only Vo P is idol 004, whose S card is one of the four Vo S cards: an off-attribute P with a full Vo
        # S line is not better (P match counts one, S matches count four)
        lib = library(["1040040010"])
        sp = specs({"1040040010": "Vocal"})
        team = st.choose(owned(p=["1040040010", "1030030010"]), lib, specialties=sp)
        self.assertEqual(team["p_card"], "1040040010")
        self.assertNotIn("2040040010", team["s_cards"])
        self.assertEqual(len(set(team["idols"])), 5)

    def test_skill_tags_and_level_order(self):
        tags = dict.fromkeys(S, "変更")
        tags.update({"2040070010": "メンタル", "2040060010": "経験"})
        team = st.choose(owned(), library(), specialties=specs(), skill_tags=tags)
        self.assertEqual(team["s_cards"][:2], ["2040070010", "2040060010"])
        self.assertNotIn("stage_skills_unknown", team["notes"])
        # Only a known limit break can supply a cap. Unknown levels do not become fictitious Lv.60 cards.
        details = {"2040050010": {"level": 30}, "2040060010": {"limit_break": 4}}
        team = st.choose(owned(details=details), library(), specialties=specs())
        self.assertEqual(team["s_cards"][0], "2040060010")
        self.assertEqual(set(team["s_cards"]), {"2040060010", "2040050010", "2040040010", "2040070010"})

    def test_fixed_p_and_rejections(self):
        team = st.choose(owned(), library(), specialties=specs(), p_card="1030030010")
        self.assertEqual(team["p_card"], "1030030010")
        self.assertEqual(team["status"], "ok")
        bad = st.choose(owned(), library(), specialties=specs(), p_card="1999999999")
        self.assertEqual((bad["status"], bad["notes"][:2]), ("rejected", ["p_card_unusable", "no_p_card"]))
        few = st.choose(owned(s=["2040040010", "2040050010", "2040060010"]), library(), specialties=specs())
        self.assertEqual((few["status"], few["notes"]), ("rejected", ["not_enough_s_cards"]))
        unknown = st.choose(owned(), library(), specialties={})
        self.assertEqual((unknown["status"], unknown["main_attr"], unknown["attr_source"]), ("ok", None, "unknown"))
        self.assertIn("attr_unknown", unknown["notes"])
        missing = st.choose({"p": ["1040010010"], "s": ["2049990010"]}, library(), specialties=specs())
        self.assertEqual(missing["excluded"], {"2049990010": "no_card_data"})
        with self.assertRaises(ValueError):
            st.choose(owned(), library(), main_attr="Me")

    def test_joint_attribute_search_respects_fixed_p_and_actual_corrections(self):
        extra = {"2040100010": "Dance", "2040110010": "Dance"}
        pool = owned(p=["1040010010"], s=["2040010020", "2040040010", "2040050010", "2040060010",
                                         "2040080010", "2040090010", *extra])
        lib, sp = library(extra), specs(extra)
        team = st.choose(pool, lib, specialties=sp)
        self.assertEqual(team["main_attr"], "Da")  # only three legal Vo supports after excluding P
        self.assertEqual(team["s_cards"], pool["s"][4:])
        measured = {k: {"Vo": 15, "Da": 4, "Vi": 3} for k in pool["p"] + pool["s"]}
        measured["2040110010"]["Vo"] = 16
        measured["2040040010"]["Vo"] = 4
        tags = dict.fromkeys(pool["s"], "変更")
        tags.update({"2040090010": "メンタル", "2040080010": "経験"})
        team = st.choose(pool, lib, specialties=sp, bonuses=measured, skill_tags=tags)
        self.assertEqual((team["main_attr"], team["attr_source"], team["total_bonus"]["Vo"]), ("Vo", "bonus", 76))
        self.assertEqual(team["s_cards"][:3], ["2040090010", "2040080010", "2040110010"])
        self.assertEqual((team["mental_supports"], team["exp_supports"]), (1, 1))
        del measured["2040040010"]      # one unread card does not discard the readings of the others
        self.assertEqual(st.choose(pool, lib, specialties=sp, bonuses=measured, skill_tags=tags)["s_cards"],
                         team["s_cards"])

    def test_series_beats_card_number(self):
        """Early standard cards were picked over limited ones of the same rarity and level."""
        lib = library()
        better = {"2040040090": ("TwilightCollection", "2022-01-01"), "2040050080": ("LimitedGasha", "2021-01-01"),
                  "2040060080": ("LimitedGasha", "2025-03-01")}
        for i, (method, date) in better.items():
            lib[i] = card(i, method=method, date=date)
        details = {i: {"level": 80, "limit_break": 4} for i in [*P, *S, *better]}
        sp = specs(dict.fromkeys(better, "Vocal"))
        team = st.choose(owned(s=[*S, *better], details=details), lib, specialties=sp)
        self.assertEqual(team["s_cards"], ["2040040090", "2040060080", "2040050080", "2040070010"])
        self.assertEqual(team["bonus_sum"], {"Vo": 62, "Da": 17, "Vi": 17})
        self.assertEqual(team["ability_cap"], 500 + 250 + 150 + 125 + 125 + 100)
        # an untrained limited card does not replace a finished standard one
        details["2040050080"] = {"level": 1, "limit_break": 0}
        team = st.choose(owned(s=[*S, *better], details=details), lib, specialties=sp)
        self.assertIn("2040050010", team["s_cards"])

    def test_why_names_only_what_decided(self):
        base = {"status": "ok", "p_card": "p", "s_cards": ["a", "b", "c", "d"], "main_attr": "Vo", "notes": [], "total_bonus": None,
                "mental_supports": 2, "exp_supports": 0, "charge_matches": ["a"],
                "levels": {k: {"value": 80, "source": "observed"} for k in "pabcd"}}
        spec = {"p": ("Vo",), "a": ("Vo",), "b": ("Vo",), "c": ("Vo", "Da"), "d": ("Da",)}
        self.assertEqual(st.why(base, spec, "flush"), ["Vo 特长 S 卡 3 张", "P 卡特长含 Vo", "精神回复 2 张", "同花充能 1 张"])
        self.assertEqual(st.why({**base, "total_bonus": {"Vo": 52, "Da": 9, "Vi": 8}}, spec)[0], "Vo 补正合计 +52%")
        unread = st.why({**base, "notes": ["stage_skills_unknown"], "charge_matches": []}, spec)
        self.assertEqual(unread, ["Vo 特长 S 卡 3 张", "P 卡特长含 Vo", "平均 Lv.80"])
        self.assertEqual(st.why({"status": "rejected"}, spec), [])

    def test_unusable_same_idol_does_not_discard_measured_bonuses(self):
        supports = ["2040010020", "2040040010", "2040050010", "2040060010", "2040070010"]
        pool = owned(p=["1040010010"], s=supports)
        measured = {key: {"Vo": 1, "Da": 12, "Vi": 2} for key in pool["p"] + supports[1:]}
        team = st.choose(pool, library(), specialties=specs(), bonuses=measured)
        self.assertEqual((team["main_attr"], team["attr_source"]), ("Da", "bonus"))
        self.assertEqual(team["total_bonus"], {"Vo": 5, "Da": 60, "Vi": 10})
        self.assertNotIn("2040010020", team["s_cards"])
        del measured["2040040010"]
        fallback = st.choose(pool, library(), specialties=specs(), bonuses=measured)
        self.assertEqual(fallback["main_attr"], "Da")
        self.assertIsNone(fallback["total_bonus"])
        self.assertFalse(fallback["power"]["2040040010"]["measured"])
        self.assertIn("bonuses_incomplete", fallback["notes"])

    def test_level_caps_are_labelled_as_estimates(self):
        team = st.choose(owned(details={"2040040010": {"level": 30}, "2040050010": {"limit_break": 0}}),
                         library(), specialties=specs())
        self.assertEqual(team["levels"]["2040040010"], {"value": 30, "source": "observed"})
        self.assertEqual(team["levels"]["2040050010"], {"value": 60, "source": "cap"})
        self.assertEqual(team["levels"]["2040060010"], {"value": 0, "source": "unknown"})
        self.assertIn("level_estimated:2040050010", team["notes"])
        self.assertNotIn("level_estimated:2040040010", team["notes"])

    def test_edit_slots_fit_wing_team_edit(self):
        team = st.choose(owned(), library(), specialties=specs())
        expected = st.expected_slots(team)
        self.assertEqual(list(expected), ["P", "S1", "S2", "S3", "S4"])
        self.assertEqual(wte.team_rule_problems(expected), [])
        self.assertEqual(st.expected_slots({"status": "rejected"}), {})
        # the W.I.N.G. edit planner takes the 283 slots as they are (no guest): S first, done when all match
        read = lambda card: {"card_id": card, "status": "accepted", "candidates": [[card, 0.99, 0.98]]}  # noqa: E731
        cards = {slot: read(card) for slot, card in expected.items()}
        self.assertEqual(wte.next_slot(cards, expected, {})["action"], "done")
        cards["S4"] = read("2040090010")
        step = wte.next_slot(cards, expected, {})
        self.assertEqual((step["action"], step["slot"], step["card"]), ("edit", "S4", expected["S4"]))
        cards["S2"], cards["S3"] = read(expected["S3"]), read(expected["S2"])     # S order is free (assign_s)
        self.assertEqual(wte.next_slot(cards, expected, {})["slot"], "S4")


class CompareTests(unittest.TestCase):
    """The other teams and trainable S cards of the shared recommendation display."""

    def test_chosen_team_is_rated_as_it_is(self):
        pick = ["1040020010", "2040040010", "2040050010", "2040080010", "2040090010"]
        team = st.choose(owned(), library(), specialties=specs(), pick=pick)
        best = st.choose(owned(), library(), specialties=specs())
        self.assertEqual((team["p_card"], set(team["s_cards"])), (pick[0], set(pick[1:])))
        self.assertLess(team["score"], best["score"])
        gone = st.prepare(owned(s=[c for c in S if c != pick[4]]), cards=library(), specialties=specs(), pick=pick)
        self.assertEqual((gone["status"], gone["reason"]), ("rejected", "所选编队有卡不可用"))
        twice = st.prepare(owned(), cards=library(), specialties=specs(), pick=["1040010010", "2040010020", *pick[1:4]])
        self.assertEqual((twice["status"], twice["reason"]), ("rejected", "所选编队有卡不可用"))   # idol 001 twice

    def test_lock_and_exclude(self):
        base = dict(specialties=specs())
        team = st.choose(owned(), library(), lock=["2040090010"], exclude=["2040040010"], **base)
        self.assertIn("2040090010", team["s_cards"])
        self.assertNotIn("2040040010", team["s_cards"])
        self.assertEqual(st.choose(owned(), library(), lock=["1030030010"], **base)["p_card"], "1030030010")
        self.assertNotEqual(st.choose(owned(), library(), exclude=["1040010010"], **base)["p_card"], "1040010010")
        none = st.prepare(owned(), cards=library(), specialties=specs(), lock=["1040010010", "2040010020"])
        self.assertEqual((none["status"], none["reason"]), ("rejected", "没有符合锁定和排除的编队"))

    def test_alternatives_are_legal_and_ordered(self):
        lib, sp = library(), specs()
        more = st.compare(owned(), lib, specialties=sp)
        best = st.choose(owned(), lib, specialties=sp)
        self.assertEqual((more["best"]["p_card"], more["best"]["s_cards"], more["best"]["score"]),
                         (best["p_card"], best["s_cards"], best["score"]))
        self.assertTrue(more["alternatives"])
        self.assertIn("p", {a["kind"] for a in more["alternatives"]})
        self.assertEqual([a["score_delta"] for a in more["alternatives"]],
                         sorted((a["score_delta"] for a in more["alternatives"]), reverse=True))
        for alt in more["alternatives"]:
            pick = [alt["p_card"], *alt["s_cards"]]
            shown = st.choose(owned(), lib, specialties=sp, pick=pick, main_attr=alt["main_attr"])
            self.assertEqual((shown["status"], shown["score"]), ("ok", alt["score"]))    # 应用 shows the same score
            self.assertNotEqual(set(pick), {best["p_card"], *best["s_cards"]})
        fixed = st.compare(owned(), lib, specialties=sp, main_attr="Vo", p_card="1040010010")
        self.assertEqual({a["kind"] for a in fixed["alternatives"]} - {"swap"}, set())

    def test_training_hint_names_the_card_and_its_place(self):
        details = {c: {"level": 80, "limit_break": 4} for c in S}
        details["2040050010"] = {"level": 1, "limit_break": 4}
        few = ["2040040010", "2040050010", "2040060010", "2040070010", "2040080010"]
        more = st.compare(owned(s=few, details=details), library(), specialties=specs(), p_card="1040010010", main_attr="Vo")
        hint, = [h for h in more["training_hints"] if h["card_id"] == "2040050010"]
        self.assertEqual((hint["level"], hint["target_level"], hint["limit_break"]), (1, 80, 4))
        self.assertGreaterEqual(hint["gain"], st.HINT_MIN)
        details["2040050010"]["level"] = 80
        more = st.compare(owned(s=few, details=details), library(), specialties=specs(), p_card="1040010010", main_attr="Vo")
        self.assertEqual(more["training_hints"], [])

    def test_choice_changes_the_version_only_when_present(self):
        args = dict(cards=library(), specialties=specs())
        plain = st.prepare(owned(), **args)
        pick = [plain["p_card"], *plain["s_cards"]]
        same = st.prepare(owned(), pick=pick, extras=True, **args)
        self.assertEqual((same["p_card"], same["s_cards"]), (plain["p_card"], plain["s_cards"]))
        self.assertNotEqual(same["version"], plain["version"])
        self.assertIsNone(plain["more"])
        self.assertEqual(same["more"]["best"]["score"], plain["score"])


class PrepareTests(unittest.TestCase):
    def setUp(self):
        unlisted = patch("agent.core.stage283_team_observations.unlisted", return_value=set())   # not this machine's own list
        unlisted.start()
        self.addCleanup(unlisted.stop)
        self.ps = ["1040010010"]
        self.ss = list(S)[:5]
        self.pool = owned(self.ps, self.ss)
        self.measured = {cid: {"Vo": 10, "Da": 2, "Vi": 1} for cid in self.ps + self.ss}
        self.measured[self.ss[-1]]["Vo"] = 20

    def test_complete_vs_incomplete_measurements_and_fixed_attr(self):
        def prepare():
            return st.prepare(self.pool, cards=library(), specialties=specs(), main_attr="Vo", bonuses=self.measured)
        full = prepare()
        self.assertEqual((full["attr_source"], full["ranking_basis"]), ("fixed", "measured_bonus"))
        self.assertEqual(full["total_bonus"]["Vo"], 60)
        self.assertIn(self.ss[-1], full["s_cards"])
        for cid in self.ss[:2]:
            del self.measured[cid]["Vi"]
        partial = prepare()
        self.assertEqual(partial["ranking_basis"], "card_power")
        self.assertIsNone(partial["total_bonus"])
        self.assertIn(self.ss[-1], partial["s_cards"])        # its own reading still counts
        self.assertIsNone(partial["evidence"][self.ss[-1]]["bonus_estimate"])
        unread = next(c for c in self.ss[:2] if c in partial["s_cards"])
        self.assertEqual(partial["evidence"][unread]["bonus_estimate"], {"Vo": 6, "Da": 1, "Vi": 1})
        self.assertNotEqual(full["version"], partial["version"])

    def test_hazuki_on_stage_passes_the_final_check(self):
        pool = owned(self.ps, list(S)[:4] + ["2040910010"])
        for attr in ("auto", "Vo", "Da", "Vi"):
            with self.subTest(attr=attr):
                team = st.prepare(pool, cards=library(), specialties=specs(), main_attr=attr, lock=["2040910010"])
                self.assertEqual((team["status"], team["rule_problems"], team["reason"]), ("ok", [], None))
                self.assertIn("2040910010", team["s_cards"])

    def test_rule_problems_are_shown_in_words(self):
        for code in ("team_S3_guest_only", "team_duplicate_idol:idol#1:P/S1", "team_too_many_s_ur", "team_s_requires_four"):
            text = st._reason_text("rejected", [], [code])
            self.assertNotRegex(text, "team_|idol#")

    def test_skill_tags_only_order_equal_cards(self):
        # A newly observed Lv.1 support must not jump ahead of four Lv.80s on incomplete evidence.
        low = self.ss[-1]
        pool = owned(self.ps, self.ss + ["2040010020"], {cid: {"level": 1 if cid == low else 80} for cid in self.ss})
        tags = {low: "メンタル"}
        def prepare():
            return st.prepare(pool, cards=library(), specialties=dict.fromkeys(pool["s"], ("Vo",)), skill_tags=tags)
        partial = prepare()
        self.assertNotIn(low, partial["s_cards"])
        self.assertIn("stage_skills_partial", partial["notes"])
        tags.update(dict.fromkeys(self.ss[:-1], "変更"))
        complete = prepare()
        self.assertNotIn(low, complete["s_cards"])            # Lv.1: the tag does not make up for the 補正値
        self.assertNotIn("stage_skills_partial", complete["notes"])
        self.assertNotEqual(complete["version"], partial["version"])
        pool["details"][low]["level"] = 80
        self.assertIn(low, prepare()["s_cards"])

    def test_version_uses_data_and_ignores_iteration_order(self):
        lib, spec = library(), specs()
        first = st.prepare(self.pool, cards=lib, specialties=spec, bonuses=self.measured)
        reverse = lambda d: dict(reversed(list(d.items())))
        reordered = st.prepare(owned(self.ps, self.ss[::-1]), cards=reverse(lib), specialties=reverse(spec),
                               bonuses=reverse(self.measured))
        self.assertEqual(first["version"], reordered["version"])
        self.assertEqual(first["s_cards"], reordered["s_cards"])
        lib[self.ss[0]]["rarity"] = "S_SR"
        changed = st.prepare(self.pool, cards=lib, specialties=spec, bonuses=self.measured)
        self.assertNotEqual(first["version"], changed["version"])
        spec[self.ss[1]] = ("Da",)
        self.assertNotEqual(changed["version"], st.prepare(self.pool, cards=lib, specialties=spec,
                                                          bonuses=self.measured)["version"])

    def test_cache_tracks_all_library_sources(self):
        from agent.core import team_recommend as tr
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            snap = base / "snapshot-test"
            snap.mkdir()
            (snap / "manifest.json").write_text("{}", encoding="utf8")
            legacy, mapping = base / "legacy.json", base / "mapping.json"
            with (patch.object(tr, "SCDB_ROOT", base), patch.object(tr, "DEFAULT_DATABASES", (legacy,)),
                  patch.object(tr, "DEFAULT_MAP", mapping), patch.object(tr, "load_library", return_value={"cards": library()}) as load,
                  patch.object(st, "_LIB_CACHE", {"sig": None})):
                _, before = st._default_library()
                self.assertEqual(st._default_library()[1], before)
                self.assertEqual(load.call_count, 1)
                for path in (snap / "merged-test.json", snap / "converted-cards.json", legacy, mapping):
                    path.write_text("{}", encoding="utf8")
                    _, after = st._default_library()
                    self.assertNotEqual(before, after, path.name)
                    before = after

    def test_preview_stdin_and_legacy_cli_agree_on_observations(self):
        with (patch.object(st, "_default_library", return_value=(library(), "library")),
              patch.object(st, "_manifest_specialties", return_value=(specs(), "manifest"))):
            for complete in (True, False):
                if not complete:
                    del self.measured[self.ss[-1]]
                observed = {"bonuses": self.measured}
                with (patch("sys.stdin", io.StringIO(json.dumps(self.pool))), patch("sys.stdout", new_callable=io.StringIO) as out,
                      patch.object(Path, "read_text", return_value=json.dumps(observed))):
                    code = advisor.main(["--preview", "--owned-stdin", "--stat", "Vo", "--slot", "2",
                                         "--role-target", "auto", "--req-id", "9", "--observed", "evidence.json"])
                payload = json.loads(out.getvalue())
                self.assertEqual((code, payload["status"], payload["unit_slot"], payload["req_id"]), (0, "ok", 2, 9))
                self.assertEqual(self.ss[-1] in payload["s_cards"], complete)
                legacy = advisor.recommendations(self.pool, observed=observed)["Vo"]
                self.assertEqual(payload["s_cards"], legacy["s_cards"])

    def test_default_preview_and_prepare_share_local_evidence(self):
        with (patch.object(st, "_default_library", return_value=(library(), "library")),
              patch.object(st, "_manifest_specialties", return_value=(specs(), "manifest")),
              patch("agent.core.stage283_team_observations.observed_for", return_value=({}, self.measured, {})) as observe):
            actual = st.prepare(self.pool)
            preview = advisor.preview_payload(self.pool)
            self.assertTrue(preview["more"]["best"])          # the other teams are for the panel only
            self.assertEqual(actual, {**preview, "more": None})
            self.assertEqual(actual["ranking_basis"], "measured_bonus")
            self.assertEqual(observe.call_count, 2)
            fallback = st.prepare(self.pool, bonuses={})
            self.assertNotEqual(actual["version"], fallback["version"])
            self.assertNotIn(self.ss[-1], fallback["s_cards"])
            self.assertEqual(observe.call_count, 2)


# 283 Stage card value (agent/core/stage283_card_power.py) against numbers read in the game
def card_stage283_card_power(kind, method="GeneralGasha", rarity="SSR", date="2022-01-01"):
    return {"kind": kind, "rarity": f"{kind}_{rarity}", "scdb": {"get_method": method}, "implementation_date": date}


class CardPowerTests(unittest.TestCase):
    def test_bonus_matches_the_readings(self):
        for row, level, lb, expected in (
                (card_stage283_card_power("S"), 80, 4, (10, 2, 2)), (card_stage283_card_power("S", "LimitedGasha"), 80, 4, (12, 3, 3)),
                (card_stage283_card_power("S", "PaidGasha", date="2024-08-30"), 80, 4, (12, 3, 3)),
                (card_stage283_card_power("S", "TwilightCollection"), 80, 4, (16, 4, 4)),
                (card_stage283_card_power("S", rarity="UR"), 21, 0, (10, 2, 2)), (card_stage283_card_power("S", rarity="UR"), 70, 0, (10, 2, 2)),
                (card_stage283_card_power("P", rarity="UR"), 0, 0, (10, 5, 5)), (card_stage283_card_power("P", "LimitedGasha"), 0, 4, (12, 6, 6)),
                (card_stage283_card_power("P"), 0, 4, (10, 5, 5)), (card_stage283_card_power("P", "IdolRoad"), 0, 2, (4, 4, 4))):
            got = power.estimated_bonus(row, ("Vo",), level, lb)
            self.assertEqual(tuple(round(got[a]) for a in ("Vo", "Da", "Vi")), expected, row)

    def test_ability_cap_matches_the_units(self):
        lim, std, col = card_stage283_card_power("S", "LimitedGasha"), card_stage283_card_power("S"), card_stage283_card_power("S", "TwilightCollection")
        for team, expected in (([(card_stage283_card_power("P", "LimitedGasha"), 4), (col, 4), (col, 4), (lim, 4), (lim, 4)], 1350),
                               ([(card_stage283_card_power("P", "LimitedGasha"), 4), (std, 4), (std, 4), (lim, 4), (std, 4)], 1225),
                               ([(card_stage283_card_power("P", "IdolRoad"), 2), (lim, 4), (lim, 4), (std, 4), (std, 4)], 965)):
            self.assertEqual(power.BASE_CAP + sum(power.cap(c, lb) for c, lb in team), expected)

    def test_two_listed_attributes_share_the_bonus(self):
        self.assertEqual(power.estimated_bonus(card_stage283_card_power("P", "LimitedGasha"), ("Da", "Vo"), 0, 4), {"Vo": 9, "Da": 9, "Vi": 6})

    def test_series_order_and_unknown_source(self):
        rows = [card_stage283_card_power("S", "AXE8"), card_stage283_card_power("S", rarity="UR"), card_stage283_card_power("S", "PreludeCollection"),
                card_stage283_card_power("S", "LimitedGasha", date="2025-01-10"), card_stage283_card_power("S", "LimitedGasha"), card_stage283_card_power("S")]
        self.assertEqual([power.series(r).main for r in rows], [20, 18, 16, 14, 12, 10])
        self.assertEqual(power.series(card_stage283_card_power("S", "NewThing")), power.series(card_stage283_card_power("S")))
        self.assertGreater(power.leader(card_stage283_card_power("P", rarity="UR")), power.leader(card_stage283_card_power("P", "LimitedGasha")))

    def test_team_value_concentrates_and_respects_the_cap(self):
        vo, da = {"Vo": 12, "Da": 3, "Vi": 3}, {"Vo": 3, "Da": 12, "Vi": 3}
        self.assertGreater(power.team_value([vo] * 5, [200] * 5, "Vo"), power.team_value([vo, vo, vo, da, da], [200] * 5, "Vo"))
        self.assertGreater(power.team_value([vo] * 5, [200] * 5, "Vo"), power.team_value([vo] * 5, [20] * 5, "Vo"))
        flush = {"condition": "flush", "tag": "+テクニック", "amount": 90}
        self.assertGreater(power.leader(card_stage283_card_power("P"), flush), power.leader(card_stage283_card_power("P"), {**flush, "condition": "four_kind"}))

    def test_active_skills_count_by_charge_and_effect(self):
        old, new = card_stage283_card_power("S", "LimitedGasha"), card_stage283_card_power("S", "TwilightCollection")
        flush = {"condition": "flush", "threshold": 10, "timing": "確定時", "tag": "+テクニック", "amount": 90}
        self.assertGreater(power.skill_gain(new, flush), power.skill_gain(new, {**flush, "condition": "three_kind"}))
        self.assertGreater(power.skill_gain(new, flush), power.skill_gain(new, {**flush, "threshold": 14}))
        # At most one boost a stage is used on its strongest play.
        self.assertEqual(power.skill_gain(new, {**flush, "threshold": 1}), power.skill_gain(new, {**flush, "threshold": 4}))
        self.assertGreater(power.skill_gain(new), power.skill_gain(old))
        self.assertGreater(power.skill_gain(old), power.skill_gain(card_stage283_card_power("S")))
        self.assertGreater(power.skill_gain(old, tag="メンタル"), power.skill_gain(old, tag="変更"))
        # A standing card_stage283_card_power with the best tag stays below an unread limited one of the same attribute.
        rate = lambda c, main, **kw: main + power.bonus_points(power.skill_gain(c, **kw))  # noqa: E731
        self.assertLess(rate(card_stage283_card_power("S"), 10, tag="メンタル"), rate(old, 12))
