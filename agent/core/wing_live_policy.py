"""W.I.N.G. Live card play: the user's trend-#1 focus habit and a secured-1st estimate (pure, no input).

User habit (2026-10-05, confirmed by every own-play turn of the second demo): attack the
trend-#1 judge (★2倍) to take its Top Appeal and secure 1st place when the stats suffice; when that judge has left, the
next best trend. The numeric expected-star scorer (``wing_audition.decide``) needs each card's multiplier and every
judge's interest, which the Live screen does not show before a card is selected, so it reports low confidence on
almost every turn. This module decides from what the screen does show:

* judges present / left and their trend rank (★2倍 / ★1.5倍 badges);
* the hand's attribute labels; a card's multiplier and appeal value come from the tooltip shown after selecting it
  (「Vocal3.5倍アピール…」, 「1315+80%」). Multipliers are cached per card picture (``card_signature``), so a turn
  needs at most ``MAX_SWITCHES`` extra selections and usually none once the deck is known;
* the pre-audition estimate (``wing_audition.audition_win_estimate`` via the week decision): its ``plan`` says
  whether the trend-#1 focus or the own-attribute plan is the better bet ("stats suffice").

Card value = multiplier × appeal (or our stat of the card's attribute) × (2 when the card attribute matches the
target judge, the Excellent bonus; an 「Excellent」 card, attribute "All", always gets it and uses the target judge's
stat like ``wing_audition``). Memory appeal (思い出) is never chosen: its 「Good/Bad」 strip flow is not sampled.

``secured_first``: 1st place is certain when our stars exceed every visible rival's stars plus everything that rival
could still win (each judge still present: Top + Last Appeal + all three bonus thresholds). Only then may the game's
Auto finish the Live (and only with the user's ``game_auto`` opt-in, enforced by the caller).

Limited auditions (``special_rule`` = ``wing_special.Special.live``): "trend2" (S3 めざせアイドルNo.1, judges +100 %
every 2 turns; guide: attack trend 1 only when it is the primary's own trend, else spear trend 2 for its Top
Appeal). The caller hands "game_auto" rules to the game's Auto before any turn is planned here.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from agent.core import live_skill_value

ATTRIBUTES = ("Vo", "Da", "Vi")
OTHER = "Other"                     # green-sparkle starter card (メンタル 5% 回復): read, never played
UNREAD = "Unread"                   # a card at its place whose icon is not recognised: tap it and read its skill
ALL = "All"                         # 「Excellent」 appeal card (wing_screen.live_hand): Excellent on any judge
CARD_ATTRIBUTES = ATTRIBUTES + (ALL,)
STARS = {1: {"ta": 20, "la": 8, "bonus": 4}, 2: {"ta": 15, "la": 6, "bonus": 3}, 3: {"ta": 10, "la": 4, "bonus": 2}}
EXCELLENT = 2.0
SPREAD = 0.75                       # worth of the appeal a 「全観客に」 card gives the judges beside the target
LIVE_TURNS = 5                      # turns an audition usually lasts: a buff of a later turn is worth nothing
BUFF_USED = 0.6                     # part of a buff that still counts (the Live may end earlier)
MAX_SWITCHES = 2                    # extra card selections per turn to read unknown tooltips
OPTIMISTIC_MULTIPLIER = 5.0         # an unread card might be this strong (observed maximum in the demos)
# Fallback (a misread hand must not stop the task): after the bounded re-reads, an unread card is
# valued with the weakest team skill of its attribute (catalog), else this; the turn is played instead of stopped.
FALLBACK_MULTIPLIER = 1.0
SIGNATURE_TOLERANCE = 9.0           # mean |Δgrey| between two pictures of the same card
SECURED_MIN_MENTAL = 0.5            # our mental / max must stay above this before Auto takes over

HAND_X = ((310, 220), (540, 220), (770, 220))
CARD_ART = (12, 618, 104, 72)       # portrait part of a lowered hand card relative to its slot x (y absolute)


def card_signature(image, slot: int, lift: int = 0) -> list[int] | None:
    """Coarse picture of hand card ``slot`` (1..3): 12x6 mean grey cells of the portrait (``lift`` px higher for
    the raised selected card). None without pixels."""
    if image is None or not 1 <= slot <= 3:
        return None
    import numpy as np
    x0 = HAND_X[slot - 1][0] + CARD_ART[0]
    y0 = CARD_ART[1] - lift
    w, h = CARD_ART[2], CARD_ART[3]
    a = np.asarray(image)[y0:y0 + h, x0:x0 + w, :3].astype(float).mean(axis=2)
    if a.shape != (h, w):
        return None
    cells = a[: h - h % 6, : w - w % 12].reshape(6, h // 6, 12, w // 12).mean(axis=(1, 3))
    return [int(v) for v in cells.flatten()]


def same_card(a: Sequence[int] | None, b: Sequence[int] | None) -> bool:
    if not a or not b or len(a) != len(b):
        return False
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a) <= SIGNATURE_TOLERANCE


def lookup(cards: Mapping[str, Mapping], signature) -> Mapping | None:
    """Known card info for a picture (``cards`` = RunMemory.live_cards: key -> {"sig", "multiplier", ...}); a picture
    read under two names (``shared``) is not a card identity and is inspected again."""
    for info in cards.values():
        if same_card(info.get("sig"), signature):
            return None if info.get("shared") else info
    return None


def remember(cards: dict, signature, info: Mapping, shared: bool = False) -> None:
    """Cache a read tooltip by picture. 2026-10-29 wing6: the P idol's portrait carries most skills (GAP+, かわいいひと,
    HoPPoPらびっつ…), so a picture seen with another name, or on two cards of one hand (``shared``), is marked shared."""
    if signature is None or info.get("multiplier") is None:
        return
    static = {k: info[k] for k in ("name", "attribute", "multiplier", "all_judges", "appeals", "buffs", "plus")
              if info.get(k) is not None}
    for key, known in cards.items():
        if same_card(known.get("sig"), signature):
            known.pop("appeal", None)
            known.pop("buff", None)
            if shared or (known.get("name") and static.get("name") and known["name"] != static["name"]):
                known["shared"] = True
            known.update(static)
            return
    cards[f"card{len(cards) + 1}"] = {"sig": list(signature), **static, **({"shared": True} if shared else {})}


def parse_tooltip(texts) -> dict | None:
    """Selected card tooltip (x 485–800, y 400–610): name, attribute, multiplier, appeal value and buff %."""
    from agent.core.wing_skill_panel import classify_skill, normalise
    texts = [(t, tuple(b)) for t, b in texts]
    # Two layouts. One box in the middle, or (LINK 2026-10-14, PLUS 2026-12-31 live; 「チェンジ」 and growth skills have a
    # second effect too) the skill box on the left (x 310–636: name x 325, 「Vo.」 x 416) beside a box for the second
    # effect at x 642–968. Text on the left of the middle box's edge tells them apart, whatever the second box is called.
    link = any((300 <= b[0] <= 470 and 420 <= b[1] <= 570) or (820 <= b[0] <= 980 and 400 <= b[1] <= 570)
               or (640 <= b[0] <= 980 and 400 <= b[1] <= 570 and re.search(r"(リンク|プラス)アピ", normalise(t)))
               for t, b in texts)
    x_lo, x_hi, name_max_x, attr_min_x = (300, 640, 345, 380) if link else (480, 800, 500, 560)
    rows = sorted(((t, b) for t, b in texts if x_lo <= b[0] <= x_hi and 400 <= b[1] <= 610),
                  key=lambda tb: (tb[1][1], tb[1][0]))
    if not rows:
        return None
    appeal = buff = attr = None
    desc = []
    name = None
    for text, box in rows:
        t = normalise(text)
        m = re.fullmatch(r"(\d{2,5})\+(\d{1,3})%", t)
        if m:
            appeal, buff = int(m.group(1)), int(m.group(2))
            continue
        m = re.fullmatch(r"(Vo|Da|Vi)\.?", t)
        if m and box[0] >= attr_min_x:
            attr = m.group(1)
            continue
        if re.fullmatch(r"(LINK|PLUS)\+?", t):
            continue
        if name is None and box[0] <= name_max_x and not re.search(r"倍アピール|^全観客|\d%UP", t):
            name = t
            continue
        desc.append(t)
    info = classify_skill(name, "".join(desc))
    if info["kind"] != "live_skill" or info["multiplier"] is None:
        return {"name": name, "multiplier": None, "attribute": attr, "appeal": appeal, "buff": buff}
    parts = live_skill_value.parse("".join(desc))
    if re.search(r"Excellent\d", "".join(desc)):
        card_attr = ALL
    else:
        card_attr = info["attributes"][0] if len(info["attributes"]) == 1 else attr
    return {"name": name, "multiplier": info["multiplier"], "attribute": card_attr, "appeal": appeal, "buff": buff,
            **{k: v for k, v in parts.items() if v}, **({"all_judges": True} if info.get("all_judges") else {})}


def target_judge(judges: Sequence[Mapping], *, primary: str | None, estimate: Mapping | None,
                 special_rule: str | None = None, fallback: bool = False) -> dict:
    """The judge to attack: trend #1 while present (user habit), unless the pre-audition estimate says the
    own-attribute plan is clearly better; when trend #1 has left, the best remaining trend. ``reason`` explains.
    ``special_rule`` "trend2" (S3 limited audition): trend 1 only when it is the primary's trend, else trend 2."""
    present = [j for j in judges if j.get("present", not j.get("left")) and j.get("attribute") in ATTRIBUTES]
    if not present:
        return {"attribute": None, "reason": "no_judge_present"}
    ranks = {j["attribute"]: j.get("trend_rank") for j in judges if j.get("attribute") in ATTRIBUTES}
    if any(not isinstance(ranks.get(j["attribute"]), int) for j in present):
        if not fallback:
            return {"attribute": None, "reason": "trend_unread"}
        # fallback: the primary attribute's judge, else the best read trend, else the first present judge
        own = next((j for j in present if j["attribute"] == primary), None)
        read = [j for j in present if isinstance(ranks.get(j["attribute"]), int)]
        pick = own or (min(read, key=lambda j: ranks[j["attribute"]]) if read else present[0])
        return {"attribute": pick["attribute"], "reason": "fallback_trend_unread"}
    best = min(present, key=lambda j: ranks[j["attribute"]])
    if special_rule == "trend2" and ranks.get(primary) != 1:
        second = next((j for j in present if ranks[j["attribute"]] == 2), None)
        if second is not None:
            return {"attribute": second["attribute"], "reason": "special_spear_trend2"}
    plan = (estimate or {}).get("plan") if isinstance(estimate, Mapping) else None
    own = next((j for j in present if j["attribute"] == primary), None)
    if ranks[best["attribute"]] == 1 and plan == "own_attribute" and own is not None and own is not best:
        return {"attribute": own["attribute"], "reason": "estimate_prefers_own_attribute"}
    if ranks[best["attribute"]] == 1:
        return {"attribute": best["attribute"], "reason": "focus_trend1"}
    return {"attribute": best["attribute"], "reason": f"trend1_left_focus_trend{ranks[best['attribute']]}"}


def matches(attribute: str | None, target: str | None) -> bool:
    """The card gets the Excellent bonus on the target judge (same attribute, or an 「Excellent」/All card)."""
    return attribute is not None and (attribute == target or attribute == ALL)


def _appeals(card: Mapping) -> list:
    """The card's appeals; one of the read multiplier when its text is not known. A guessed or panel multiplier that the
    text does not give wins over the text."""
    parts = card.get("appeals")
    if parts:
        main = live_skill_value.main_appeal(parts)
        if main and (card.get("multiplier") is None or abs(main[1] - card["multiplier"]) < 0.051):
            return parts
    return [[card.get("attribute"), card["multiplier"], bool(card.get("all_judges")), None]]


def _appeal_value(card: Mapping, appeal: Sequence, judge: str, stats: Mapping | None, state: Mapping | None) -> float:
    attr, most, _, condition = appeal
    own = card.get("attribute")
    power, buff = None, 0
    if attr == own or own not in ATTRIBUTES or attr not in ATTRIBUTES:
        power, buff = card.get("appeal"), card.get("buff") or 0
    stat = (stats or {}).get(judge if attr == ALL else attr)
    if power is None:
        base, mine = card.get("appeal"), (stats or {}).get(own)
        both = all(isinstance(v, (int, float)) and v > 0 for v in (base, mine, stat))
        power = base * stat / mine if both else stat
    power = float(power) if isinstance(power, (int, float)) and power > 0 else 1.0
    return (most * live_skill_value.share(condition, state) * power * (1.0 + buff / 100.0)
            * (EXCELLENT if matches(attr, judge) else 1.0))


def card_value(card: Mapping, target: str, stats: Mapping | None, state: Mapping | None = None) -> float | None:
    """What the card gives one judge this turn: all its appeals, each with its own attribute's stat."""
    if card.get("multiplier") is None:
        return None
    return sum(_appeal_value(card, a, target, stats, state) for a in _appeals(card))


def turn_value(card: Mapping, target: str, stats: Mapping | None, judges: Sequence[Mapping] = (),
               state: Mapping | None = None, usual: float | None = None) -> float | None:
    """:func:`card_value` on the target, plus what the card does beside it (2026-12-31 user: the 4x all-judge card was
    left for a single-judge one): the 「全観客に」 appeals on every other judge present, each weighted by its stars
    against the target's (at most 1) and ``SPREAD``; and its buffs on the turns still to come, for a card of the
    ``usual`` multiplier (「Vocal50%UP[3ターン]」 = two later turns); a 「プラスアピール」 the team meets counts the same."""
    value = card_value(card, target, stats, state)
    if value is None:
        return None
    worth = {j["attribute"]: STARS[j["trend_rank"]]["ta"] for j in judges
             if not j.get("left") and j.get("attribute") in ATTRIBUTES and j.get("trend_rank") in STARS}
    main = worth.get(target, STARS[1]["ta"])
    turn = (state or {}).get("turn")
    plus = card.get("plus") or {}
    if plus and not (isinstance(turn, int) and plus["from"] <= turn <= plus["until"]):
        plus = {}
    value += sum(_appeal_value(card, a, target, stats, state) for a in plus.get("appeals") or ())
    wide = [a for a in [*_appeals(card), *(plus.get("appeals") or ())] if a[2]]
    value += SPREAD * sum(_appeal_value(card, a, judge, stats, state) * min(1.0, stars / main)
                          for a in wide for judge, stars in worth.items() if judge != target)
    if usual and isinstance(turn, int):
        for attr, percent, turns in [*(card.get("buffs") or ()), *(plus.get("buffs") or ())]:
            later = min(turns - 1, LIVE_TURNS - turn)
            if later > 0:
                next_card = {"attribute": attr, "multiplier": usual,
                             "appeal": card.get("appeal") if attr == card.get("attribute") else None}
                value += BUFF_USED * percent / 100.0 * later * card_value(next_card, target, stats)
    return value


def balanced_target(judges: Sequence[Mapping], hand: Sequence[Mapping], stats: Mapping | None) -> dict | None:
    """「按属性」 (audition_style "attribute"): the judge whose stars this hand wins fastest = the strongest card's value
    on that judge x the judge's stars (Top + Last Appeal + three bonus steps). Judge HP is not shown, so equal HP is
    assumed. A card with an unread multiplier counts as the hand's average. Ties keep the better trend; None = a
    trend rank is unread (``target_judge`` handles it)."""
    present = [j for j in judges if j.get("present", not j.get("left")) and j.get("attribute") in ATTRIBUTES]
    if not present or not hand or any(j.get("trend_rank") not in STARS for j in present):
        return None
    read = [c["multiplier"] for c in hand if c.get("multiplier") is not None]
    usual = sum(read) / len(read) if read else 1.0
    # One appeal base for every card: only the raised card shows its appeal, and mixing it with panel stats skews.
    cards = [{"attribute": c.get("attribute"), "multiplier": usual if c.get("multiplier") is None else c["multiplier"]}
             for c in hand]

    def worth(judge):
        stars = STARS[judge["trend_rank"]]
        return (max(card_value(c, judge["attribute"], stats) for c in cards)
                * (stars["ta"] + stars["la"] + 3 * stars["bonus"]))
    best = max(present, key=lambda j: (round(worth(j), 6), -j["trend_rank"]))
    return {"attribute": best["attribute"], "reason": f"balanced_trend{best['trend_rank']}"}


def fallback_multiplier(attribute: str | None, catalog: Mapping[str, dict] | None) -> float:
    """Conservative multiplier of an unreadable card: the weakest team Live skill of its attribute."""
    values = [e["multiplier"] for e in (catalog or {}).values()
              if attribute == ALL or attribute in (e.get("attributes") or ())]
    return float(min(values)) if values else FALLBACK_MULTIPLIER


def choose_card(hand: Sequence[Mapping], target: str, stats: Mapping | None, *, selected: int | None = None,
                inspected: Sequence[int] = (), switches: int = 0, judges: Sequence[Mapping] = (),
                state: Mapping | None = None) -> dict:
    """Next card action for the turn. ``hand``: [{"slot", "attribute", "multiplier"?, "appeal"?, "buff"?}].
    -> {"action": "select"|"play"|None, "slot", "reason"}: ``select`` taps a card (inspect an unread card that could
    still be the best, or switch to the best known one), ``play`` = the selected card is the one to use."""
    def optimistic(card):
        # An unread card of the same attribute shares the known cards' appeal base and buff this turn.
        peers = [c for c in hand if c.get("attribute") == card.get("attribute") and c.get("multiplier") is not None]
        if card.get("attribute") == UNREAD:      # may be any card, also one of the target's attribute
            card, peers = dict(card, attribute=target), [c for c in hand if c.get("multiplier") is not None]
        guess = dict(card, multiplier=OPTIMISTIC_MULTIPLIER,
                     appeal=max((p.get("appeal") or 0 for p in peers), default=0) or None,
                     buff=max((p.get("buff") or 0 for p in peers), default=0))
        return card_value(guess, target, stats)

    read = [c["multiplier"] for c in hand if c.get("multiplier")]
    usual = sum(read) / len(read) if read else None
    known = sorted(((turn_value(c, target, stats, judges, state, usual), -c["slot"], c["slot"]) for c in hand
                    if card_value(c, target, stats) is not None), reverse=True)
    best_value, best_slot = (known[0][0], known[0][2]) if known else (None, None)
    unknown = [c for c in hand if card_value(c, target, stats) is None and c["slot"] not in inspected
               and c["slot"] != selected]
    hopeful = [c for c in unknown if best_value is None or optimistic(c) > best_value * 1.0001]
    hopeful.sort(key=lambda c: (not matches(c.get("attribute"), target), c["slot"]))
    if selected is None:
        if hopeful:
            return {"action": "select", "slot": hopeful[0]["slot"], "reason": "inspect_unknown_card"}
        if best_slot is None:
            return {"action": None, "slot": None, "reason": "no_card"}
        return {"action": "select", "slot": best_slot, "reason": "best_known_card"}
    current = next((v for v, _, s in known if s == selected), None)
    if current is None:
        return {"action": None, "slot": selected, "reason": "selected_card_unread"}
    if switches < MAX_SWITCHES and hopeful:
        return {"action": "select", "slot": hopeful[0]["slot"], "reason": "inspect_unknown_card"}
    # The switch back to the best read card is always allowed once inspections are spent (live 2026-10-10: three
    # unread cards used both switches and the last inspected, weaker card was played).
    if switches <= MAX_SWITCHES and best_slot != selected and best_value > current * 1.0001:
        return {"action": "select", "slot": best_slot, "reason": "switch_to_best_card"}
    return {"action": "play", "slot": selected, "reason": "selected_is_best"}


def secured_first(live_state: Mapping) -> dict:
    """Mathematical 1st-place check from the visible stars. -> {"secured", "margin", "rival_max_gain", "reason"}."""
    ours = live_state.get("our_stars")
    rivals = live_state.get("rival_stars")
    judges = live_state.get("judges") or ()
    if not isinstance(ours, int) or not rivals:
        return {"secured": False, "reason": "stars_unread"}
    ranks = [j.get("trend_rank") for j in judges if not j.get("left")]
    if any(not isinstance(r, int) or r not in STARS for r in ranks):
        return {"secured": False, "reason": "trend_unread"}
    gain = sum(STARS[r]["ta"] + STARS[r]["la"] + 3 * STARS[r]["bonus"] for r in ranks)
    margin = ours - max(rivals)
    mental, mental_max = live_state.get("mental"), live_state.get("mental_max")
    if not (isinstance(mental, (int, float)) and isinstance(mental_max, (int, float)) and mental_max > 0):
        return {"secured": False, "margin": margin, "rival_max_gain": gain, "reason": "mental_unread"}
    if mental / mental_max < SECURED_MIN_MENTAL:
        return {"secured": False, "margin": margin, "rival_max_gain": gain, "reason": "mental_low"}
    secured = margin > gain
    return {"secured": secured, "margin": margin, "rival_max_gain": gain,
            "reason": "first_secured" if secured else "first_not_secured"}


def first_place_estimate(live_state: Mapping) -> float | None:
    """A rough P(1st) for reports: 0.5 at a star tie, 1.0 once ``secured_first``; None when stars are unread."""
    info = secured_first(live_state)
    if "margin" not in info:
        return None
    gain = max(info["rival_max_gain"], 1)
    return round(max(0.0, min(1.0, 0.5 + info["margin"] / (2.0 * gain))), 3)


def catalog_tooltip(tip: Mapping[str, Any], catalog: Mapping[str, dict] | None) -> dict:
    """The tooltip with its multiplier from the team's Live-skill catalog (wing_skill_catalog) when its name line is
    known there (2026-10-29 user: no reliance on the small description lines). A description multiplier is kept only
    when it is one of that skill's own versions (「かわいいひと」 2.5 / 「かわいいひと+」 3.5: the plus may be misread)."""
    from agent.core import wing_skill_catalog as wsk
    tip = dict(tip)
    entry = wsk.lookup(catalog, tip.get("name"))
    if entry is None:
        return tip
    base = entry["name"].rstrip("+")
    versions = {e["multiplier"] for name, e in (catalog or {}).items() if name.rstrip("+") == base}
    if tip.get("multiplier") not in versions:
        tip["multiplier"] = entry["multiplier"]
        tip["multiplier_source"] = entry["source"]
    if entry.get("all_judges"):
        tip["all_judges"] = True
    tip.update({k: entry[k] for k in ("appeals", "buffs", "plus") if entry.get(k)})
    if tip.get("attribute") not in CARD_ATTRIBUTES and len(entry["attributes"]) == 1:
        tip["attribute"] = entry["attributes"][0]
    return tip


def portrait_record(readings: Mapping[str, Any], memory: Any, catalog: Mapping[str, dict] | None = None) -> dict | None:
    """select_judge: the selected card's lowered portrait (from the turn's card step), attribute icon and tooltip
    name / multiplier, for wing_hand_cache.record; None when any part is unread."""
    selected = readings.get("selected_card")
    if readings.get("live_phase") != "select_judge" or selected not in (1, 2, 3):
        return None
    step = getattr(memory, "live_step", None) or {}
    sig = (step.get("sigs") or [None] * 3)[selected - 1]
    live = readings.get("live_state") if isinstance(readings.get("live_state"), Mapping) else {}
    attr = {o.get("id"): o.get("attribute") for o in live.get("options") or ()}.get(f"card{selected}")
    tip = catalog_tooltip(readings.get("tooltip") if isinstance(readings.get("tooltip"), Mapping) else {}, catalog)
    if not sig or attr in (None, OTHER, UNREAD) or not tip.get("name") or tip.get("multiplier") is None:
        return None
    card = {"sig": list(sig), "attribute": attr, "name": tip["name"], "multiplier": tip["multiplier"]}
    if selected - 1 in shared_portraits(step.get("sigs")):
        card["shared"] = True        # the P idol's picture on several cards of this hand: not a card identity
    return card


def shared_portraits(sigs) -> set[int]:
    """Indexes of hand pictures that look like another card of the same hand (2026-10-29 wing6: the P idol's
    portrait sits on most skills, so it never identifies one)."""
    sigs = list(sigs or ())
    return {i for i, a in enumerate(sigs) for j, b in enumerate(sigs) if i != j and same_card(a, b)}


def plan_turn(readings: Mapping[str, Any], memory: Any, *, primary: str | None, estimate: Mapping | None,
              stats: Mapping | None, catalog: Mapping[str, dict] | None = None,
              portraits: Sequence[Mapping] | None = None, special_rule: str | None = None,
              balanced: bool = False) -> dict:
    """One Live step from the readings (phase, live_state, hand signatures, tooltip) and the run memory's card
    cache / current step. -> {"action": "card"|"judge"|"timing"|"stop", "slot"|"attribute", "reason", ...}.
    ``balanced`` = the user's 「按属性」: ``balanced_target`` picks the judge; a limited audition's rule goes first.
    The caller maps it to a click intent and keeps ``memory.live_step``."""
    phase = readings.get("live_phase")
    live = readings.get("live_state") if isinstance(readings.get("live_state"), Mapping) else {}
    step = getattr(memory, "live_step", None) or {}
    cards = getattr(memory, "live_cards", {})
    judges = [{"attribute": j.get("attribute"), "trend_rank": j.get("trend_rank"), "left": j.get("left"),
               "present": not j.get("left")} for j in live.get("judges") or ()]
    if phase == "timing":
        return {"action": "timing", "reason": "appeal_timing"}
    mental, most, gauge = (live.get(k) for k in ("mental", "mental_max", "memory_gauge"))
    state = {"turn": live.get("turn"), "gauge": gauge / 100.0 if isinstance(gauge, (int, float)) else None,
             "mental": mental / most if isinstance(mental, (int, float)) and most else None}
    fallback = bool(getattr(memory, "live_fallback", False))
    target = target_judge(judges, primary=primary, estimate=estimate, special_rule=special_rule, fallback=fallback)
    if target["attribute"] is None:
        return {"action": "stop", "reason": "live_" + target["reason"]}
    sigs = readings.get("hand_sigs") or [None, None, None]
    labels = {o.get("id"): o.get("attribute") for o in live.get("options") or ()}
    shared = shared_portraits(step.get("sigs") if phase == "select_judge" else sigs)
    # This turn's tooltips by slot: a shared picture is not in the card cache, so a card inspected and then switched
    # away from keeps its reading here.
    reads = dict(step.get("reads") or {}) if phase == "select_judge" else {}
    hand = []
    for slot in (1, 2, 3):
        attr = labels.get(f"card{slot}")
        if attr is None:
            continue
        if attr == OTHER:
            hand.append({"slot": slot, "attribute": OTHER, "multiplier": None, "appeal": None, "buff": None})
            continue
        sig = (step.get("sigs") or [None] * 3)[slot - 1] if phase == "select_judge" else sigs[slot - 1]
        info = reads.get(str(slot))
        if not info and slot - 1 not in shared:
            cached = lookup(cards, sig)
            if isinstance(cached, Mapping) and (attr == UNREAD or cached.get("attribute") == attr):
                info = cached
        if not info and portraits and attr != UNREAD and slot - 1 not in shared:
            # 2026-10-29: a card seen in an earlier Produce (portrait + attribute icon, wing_hand_cache): no inspect tap
            from agent.core import wing_hand_cache as whc
            info = whc.match(portraits, sig, attr) or {}
        info = info or {}
        card_attr = attr if attr == ALL else (info.get("attribute") or attr)
        from agent.core import wing_skill_catalog as wsk
        entry = wsk.lookup(catalog, info.get("name")) or {}
        everyone = info.get("all_judges") or entry.get("all_judges")
        parts = {k: info.get(k) or entry.get(k) for k in ("appeals", "buffs", "plus") if info.get(k) or entry.get(k)}
        hand.append({"slot": slot, "attribute": card_attr, "multiplier": info.get("multiplier"),
                     "appeal": None, "buff": None, **parts, **({"all_judges": True} if everyone else {})})
    if len(hand) != 3 and not (fallback and hand):
        return {"action": "stop", "reason": "live_hand_unread", "hand": hand}
    if fallback:
        # still unread after the re-reads: value the card conservatively (weakest team skill of its attribute)
        for card in hand:
            if card["multiplier"] is None and (phase == "select_card" or card["slot"] == readings.get("selected_card")):
                card["multiplier"] = fallback_multiplier(card["attribute"], catalog)
                card["guessed"] = True
    # 2026-10-15 live: the green-sparkle starter card (OTHER: restores 5 % mental, no appeal; user: the first card to
    # be replaced) is read so the phase is known, but never played.
    hand = [c for c in hand if c["attribute"] != OTHER]
    if not hand:
        return {"action": "stop", "reason": "live_no_playable_card"}
    pick_balanced = balanced and special_rule != "trend2"
    if pick_balanced:
        target = balanced_target(judges, hand, stats) or target
    if phase == "select_card":
        choice = choose_card(hand, target["attribute"], stats, judges=judges, state=state)
        if choice["action"] != "select":
            return {"action": "stop", "reason": "live_" + choice["reason"]}
        return {"action": "card", "slot": choice["slot"], "target": target, "reason": choice["reason"],
                "sigs": list(sigs), "switches": 0, "inspected": [choice["slot"]]}
    if phase == "select_judge":
        selected = readings.get("selected_card")
        if selected not in (1, 2, 3):
            return {"action": "stop", "reason": "live_selected_card_unread"}
        card = next((c for c in hand if c["slot"] == selected), None)
        if card is None:
            # An attached turn can already have a recovery card raised. Switch to an attack card through
            # the normal bounded switch path. With an unread icon, wait for the existing re-read instead.
            if labels.get(f"card{selected}") == OTHER and (step.get("switches") or 0) <= MAX_SWITCHES:
                choice = choose_card(hand, target["attribute"], stats, inspected=step.get("inspected") or (),
                                     judges=judges, state=state)
                if choice["action"] == "select":
                    return {"action": "card", "slot": choice["slot"], "target": target, "switch": True,
                            "reads": reads, "reason": "switch_from_recovery_card"}
            return {"action": "stop", "reason": "live_selected_card_unread"}
        tip = readings.get("tooltip") if isinstance(readings.get("tooltip"), Mapping) else {}
        tip = catalog_tooltip(tip, catalog)
        if tip.get("multiplier") is not None:
            card.update({k: tip[k] for k in ("multiplier", "appeal", "buff", "all_judges", "appeals", "buffs", "plus")
                         if tip.get(k) is not None})
            if tip.get("attribute") in CARD_ATTRIBUTES and card["attribute"] != ALL:
                card["attribute"] = tip["attribute"]        # the hand's 「Excellent」 icon outranks a tooltip label
            # All cards of this attribute use the same base and active buff in this frame. Share that fresh reading,
            # not a tooltip cached in an earlier turn or audition.
            for peer in hand:
                if peer["attribute"] == card["attribute"]:
                    peer.update({k: tip[k] for k in ("appeal", "buff") if tip.get(k) is not None})
            if isinstance(cards, dict):
                remember(cards, (step.get("sigs") or [None] * 3)[selected - 1], tip, shared=selected - 1 in shared)
            reads[str(selected)] = {k: tip[k] for k in ("name", "attribute", "multiplier", "all_judges", "appeals",
                                                         "buffs", "plus")
                                    if tip.get(k) is not None}
            if pick_balanced:
                target = balanced_target(judges, hand, stats) or target
        # In a partial hand, finish the proven selected attack instead of inspecting another slot.
        switches = step.get("switches") or 0
        if len(labels) < 3 and tip.get("multiplier") is not None:
            switches = MAX_SWITCHES + 1
        choice = choose_card(hand, target["attribute"], stats, selected=selected,
                             inspected=step.get("inspected") or (), switches=switches, judges=judges, state=state)
        if choice["action"] == "select":
            return {"action": "card", "slot": choice["slot"], "target": target, "reason": choice["reason"],
                    "switch": True, "reads": reads}
        if choice["action"] != "play":
            return {"action": "stop", "reason": "live_" + choice["reason"]}
        index = next((i for i, j in enumerate(live.get("judges") or (), 1)
                      if j.get("attribute") == target["attribute"] and not j.get("left")), None)
        if index is None:
            return {"action": "stop", "reason": "live_target_judge_absent", "target": target}
        return {"action": "judge", "index": index, "target": target, "reason": target["reason"],
                "card": selected}
    return {"action": "stop", "reason": "live_phase_unread"}
