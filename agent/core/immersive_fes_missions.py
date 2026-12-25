"""Closed vocabulary for Fes and Match Live objectives on any mission tab."""

import re


_MODES = {
    "グレードフェス": "Fes排位", "フェスリハーサル": "Fes彩排", "フェス": "Fes",
    "マッチライブ": "匹配演出", "コラボフェス": "合作Fes", "フェスツアーズ": "Fes巡演",
}
_AWARDS = {
    "完全掌握": "完全掌握", "伝説の一瞬": "传说的一瞬", "パーフェクトライブ": "完美演出",
    "フェスマスター": "Fes大师", "プロ根性": "职业精神", "完全勝利": "完全胜利",
    "リンクアピール": "Link表现", "思い出アピール": "回忆表现",
    "トップアピール": "最佳表现", "ラストアピール": "最终表现", "がっちりアピール": "最佳及最终表现",
}
_NUM = r"[1-9][0-9]{0,7}"
_MODE = "|".join(_MODES)
_CONTEST = re.compile(
    r"(?:(ランク[SABCDEF]|[SABCDEF]ランク|グレード(?:Lv\.?)?[1-9][0-9]?)(以上)?の)?"
    rf"({_MODE})(?:または({_MODE}))?(.+)"
)
_PLACE = re.compile(rf"({_NUM})位(以上)?に(?:({_NUM})回)?なろう")
_AWARD = re.compile(rf"(「?)([^「」]{{2,18}})(」?)を(?:({_NUM})回)?(達成|発動|獲得)しよう")
_SPECIAL = (
    (re.compile(rf"グレード(?:Lv\.?)?({_NUM})に昇格しよう"), "晋升至段位{}"),
    (re.compile(rf"最高到達グレードが({_NUM})以上"), "最高段位至少为{}"),
    (re.compile(rf"最高到達グレードが({_NUM})"), "最高段位达到{}"),
    (re.compile(rf"エリア({_NUM})のステージすべてに勝利しよう"), "赢得区域{}的所有舞台"),
    (re.compile(rf"ステージ({_NUM})で勝利(?:しよう|する)"), "在舞台{}获胜"),
    (re.compile(rf"ステージ勝利数が({_NUM})以上"), "舞台获胜至少{}次"),
    (re.compile(rf"完全勝利回数が({_NUM})以上"), "完全胜利至少{}次"),
)


def fes_mission(word: str) -> str | None:
    """Parse only complete objectives. Unknown qualifiers must never disappear."""
    if len(word) > 100:
        return None
    for pattern, template in _SPECIAL:
        if m := pattern.fullmatch(word):
            return template.format(m[1])
    contest = _CONTEST.fullmatch(word)
    if not contest:
        return None
    rank, minimum, first, second, tail = contest.groups()
    mode = _MODES[first]
    if second:
        if rank:
            return None
        mode += "或" + _MODES[second]
    if rank:
        tier = rank.replace("ランク", "") + "级" if "ランク" in rank else "段位" + re.search("[0-9]+", rank)[0]
        mode = tier + ("以上" if minimum else "") + "的" + mode
    if m := re.fullmatch(rf"に(?:({_NUM})回)?参加しよう", tail):
        return "参加" + (m[1] + "次" if m[1] else "") + mode
    action = re.fullmatch(r"(?:に参加して[、,]?|で|[、,])(.+)", tail)
    if not action:
        return None
    goal = action[1]
    if m := _PLACE.fullmatch(goal):
        place = f"前{m[1]}名" if m[2] else f"第{m[1]}名"
        return f"{mode}取得{place}" + (f"达{m[3]}次" if m[3] else "")
    if m := _AWARD.fullmatch(goal):
        if bool(m[1]) != bool(m[3]) or m[2] not in _AWARDS:
            return None
        verb = {"達成": "达成", "発動": "发动", "獲得": "获得"}[m[5]]
        return f"{mode}{verb}「{_AWARDS[m[2]]}」" + (f"{m[4]}次" if m[4] else "")
    if m := re.fullmatch(rf"(?:({_NUM})回)?勝利しよう", goal):
        return mode + "获胜" + (f"{m[1]}次" if m[1] else "")
    if m := re.fullmatch(rf"スターを累計({_NUM})個獲得しよう", goal):
        return f"{mode}累计获得{m[1]}颗星"
    return None
