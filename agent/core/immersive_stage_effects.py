"""Stage 283 insight and hand text, called only on a confirmed Stage layout."""

import re

from agent.core.immersive_dictionary import ALL_IDOL_NAMES
from agent.core.immersive_ui_labels import Label, in_region


# assets/stage283/effects.json uses full-width punctuation. The worker supplies NFKC
# text without spaces. English titles and names already in Chinese stay intact.
INSIGHTS = {
    "センスの芽生え": "感性萌芽", "センスの急成長": "感性飞跃", "日課のトレーニング": "日常训练",
    "フィルムに焼き付く一瞬": "定格在胶片上的瞬间", "登壇前の一呼吸": "登台前的深呼吸",
    "ミニマリスト": "极简主义者", "控えめポテンシャル": "潜力初显", "ファーストテイク": "首次录制",
    "好奇心旺盛": "好奇心旺盛", "一対一": "一对一", "二重のアンサンブル": "二重合奏",
    "三重奏のシンクロ": "同步三重奏", "四位一体パフォーマンス": "四位一体的表演",
    "流れるようなモーション": "行云流水的动作", "輝くワントーン": "闪耀的单色调",
    "響き合う星々": "群星共鸣", "交錯するファンサービス": "交织的粉丝互动",
    "ポジション:ステラ": "位置：Stella", "ポジション:ルーナ": "位置：Luna",
    "ポジション:ソール": "位置：Sol", "ポジション:ノヴァ": "位置：Nova",
    "ポジション:星と月": "位置：星与月", "ポジション:太陽と新星": "位置：太阳与新星",
    "アピールテクニック": "表现技巧", "秘蔵写真": "珍藏照片", "思い出の数々": "点滴回忆",
    "輝きはシャイニー": "闪耀的光芒", "頑張りの報酬": "努力的回报", "くじけない気持ち": "不屈之心",
    "自慢の引き出し": "拿手好戏", "ブレないテクニック": "稳定的技巧", "ステップの魅せ方": "舞步的魅力",
    "GrowtoGlow": "GrowtoGlow", "天性のセンス": "天生的感性", "居残りもう一回!": "留下来再练一次！",
    "アンコール": "安可", "フルポジション": "全位置", "重要な一歩目": "关键的第一步",
    "クイックアピール": "快速表现", "カーテンコールの奇跡": "谢幕的奇迹", "弱点の克服": "克服弱点",
    "経験の証": "经验的证明", "頑張りの賜物": "努力的成果", "シンメトリー": "对称之美",
    "ひらめきの為の熟考": "为灵感而深思", "ひらめきの引き出し": "灵感宝库",
    "猛烈なアピール": "全力表现", "慎重な選択": "慎重选择", "心を重ねて": "心意相合",
    "流れるような熱視線": "流转的热切目光", "ちょっと一息": "小憩片刻", "撮影OK!": "拍摄OK！",
    "主役はみんな!": "人人都是主角！", "283の絆": "283的羁绊", "リズムカウント": "数拍子",
    "繋がる心": "心心相连", "溢れるアイディア": "创意泉涌", "複雑なテクニック": "复杂技巧",
    "描くベストプラン": "拟定最佳方案", "ゆとりと調和": "从容与和谐", "間を埋めるアドリブ": "即兴补位",
    "Heavy,HeavyRain": "Heavy,HeavyRain", "SOL!LOQUY": "SOL!LOQUY", "残光": "残光",
    "ボーナスシナジー": "加成协同", "溢れる星と月": "满溢的星与月", "眩い新星と太陽": "耀眼的新星与太阳",
    "ストイックスタート": "自律开局", "ふたつの共鳴": "双重共鸣", "過去からのエール": "来自过去的声援",
    "流麗メロディ": "流畅的旋律", "完璧な統一感": "完美的统一感", "背水の陣": "背水一战",
    "憧れの背中": "憧憬的背影", "スーパーテクニシャン": "技巧大师", "シナジー共鳴": "协同共鸣",
    "もっとリトライ!": "再试一次！", "ダブルアピール": "双重表现", "分景": "分景",
}
HANDS = {
    "ハイカード": "高牌", "ワンペア": "一对", "ツーペア": "两对", "スリーカード": "三条",
    "ストレート": "顺子", "フラッシュ": "同花", "フルハウス": "葫芦", "フォーカード": "四条",
    "ストレートフラッシュ": "同花顺", "ロングストレート": "六连顺", "シックスストレート": "六连顺",
    "ファイブカード": "五条",
    "フラッシュハウス": "同花葫芦", "フラッシュファイブ": "同花五条",
}
ACHIEVEMENTS: dict[str, str] = {
    # Gold (14)
    "スピードスター": "极速之星", "トップアイドル": "顶级偶像", "スーパーアイドル": "超级偶像",
    "クアドラプル・ロック": "四重锁定", "ひと色の音階": "纯色音阶", "六連のメロディ": "六连旋律",
    "究極のユニゾン": "究极齐奏", "彩りのシンフォニー": "缤纷交响",
    "奇跡のプリズム・ハーモニー": "奇迹棱镜和声", "アイドルの神髄": "偶像真髓",
    "心得の探求者": "心得探求者", "表現豊か": "表现力丰富",
    "スタンディングオベーション": "全场起立鼓掌", "無敵": "无敌",
    # Silver (10)
    "アップテンポ": "快节奏", "メジャーアイドル": "一线偶像", "一人前のアイドル": "独当一面的偶像",
    "駆け上がる音階": "飞升的音阶", "ワンカラー・セッション": "单色合奏",
    "満員のコール&レスポンス": "满场应援互动", "満員のコール＆レスポンス": "满场应援互动",
    "勉強熱心": "勤学好问", "応用自在": "运用自如", "拍手喝采": "掌声雷动", "健康体": "健康体魄",
    # Bronze (12)
    "マイペース": "我行我素", "のんびりやさん": "悠然自得", "駆け出しアイドル": "初出茅庐的偶像",
    "新人アイドル": "新人偶像", "ソロ・パフォーマー": "独奏表演者", "ふたりのメロディ": "双人旋律",
    "ダブル・デュエット": "双重二重唱", "トリオ・アンサンブル": "三重奏",
    "アイドル入門": "偶像入门", "基本に忠実": "忠于基础", "大歓声": "热烈欢呼", "満身創痍": "遍体鳞伤",
}
_ACHIEVEMENT_IDOL_NAMES = {
    "真乃": "真乃", "灯織": "灯织", "めぐる": "巡",
    "恋鐘": "恋钟", "摩美々": "摩美美", "咲耶": "咲耶", "結華": "结华", "霧子": "雾子",
    "果穂": "果穗", "智代子": "智代子", "樹里": "树里", "凛世": "凛世", "夏葉": "夏叶",
    "甘奈": "甘奈", "甜花": "甜花", "千雪": "千雪",
    "あさひ": "朝日", "冬優子": "冬优子", "愛依": "爱依",
    "透": "透", "円香": "圆香", "小糸": "小糸", "雛菜": "雏菜",
    "にちか": "日花", "美琴": "美琴",
    "ルカ": "路加", "羽那": "羽那", "はるき": "春树",
    "はづき": "叶月",
}


def achievement_name(word: str) -> str | None:
    """Translate any of the 65 283 Stage achievements (36 fixed + 29 idol-specific)."""
    clean = word.replace("＆", "&")
    if clean in ACHIEVEMENTS:
        return ACHIEVEMENTS[clean]
    if m := re.fullmatch(r"(.+?)とのステージ", clean):
        if zh := _ACHIEVEMENT_IDOL_NAMES.get(m[1]):
            return f"与{zh}同台"
    return None


TAGS = {
    "経験": "经验", "特殊": "特殊",
    "+センス": "+感性", "十センス": "+感性", "ナセンス": "+感性",
    "+テクニック": "+技巧", "ナテクニック": "+技巧", "十テクニック": "+技巧",
    "×センス": "×感性", "×テクニック": "×技巧", "手札数": "手牌数", "メンタル": "精神",
    "再発動": "再发动", "再発勤": "再发动", "再発劲": "再发动", "再究勤": "再发动",
}
STATS = {"テクニック": "技巧", "センス": "感性"}
EFFECTS = {
    "確定した全てのフォトカードで得点できる": "确定的所有照片卡都能得分",
    "全てのフォトカードはアルファベットカードとしても扱われる": "所有照片卡也视为字母牌",
}


# ステージ効果 (week board, stage content dialog, help). Wording from the game and the wikiwiki list, see
# Numbers stay captured so a changed value still reads.
POSITIONS = {"ステラ": "Stella", "ルーナ": "Luna", "ソール": "Sol", "ノヴァ": "Nova"}
CARD_KINDS = {"アルファベット": "字母牌", "ナンバー": "数字牌"}
_MINUS = "[-ー一−‐]"
_ALL = "(?:すべて|全て)"


def _target(name):
    """A debuff target: a position, or an idol whose cards carry that position."""
    return POSITIONS.get(name) or ALL_IDOL_NAMES.get(name)


_STAGE_RULES = (
    (rf"確定回数{_MINUS}(\d+)", lambda m: f"确定次数-{m[1]}"),
    (r"変更回数が(\d+)でスタートする", lambda m: f"换牌次数从{m[1]}开始"),
    (rf"{_ALL}の(.+?)(?:を含む|の)フォトカードにデバフ(?:がかかる)?",
     lambda m: (t := _target(m[1])) and f"所有包含{t}的照片卡受到减益"),
    (rf"{_ALL}の(アルファベット|ナンバー)カードにデバフ(?:がかかる)?", lambda m: f"所有{CARD_KINDS[m[1]]}受到减益"),
    (r"(?:引くフォトカードが)?可能な限り別々のポジション(?:になる|のカードが配られる)|可能な限り別ポジションで補充される",
     lambda m: "抽到的照片卡尽量分属不同位置"),
    (r"(?:引くフォトカードが)?可能な限り別々のランク(?:になる|のカードが配られる)",
     lambda m: "抽到的照片卡尽量点数各不相同"),
    (r"最初の手札が、?裏向きで配られる", lambda m: "初始手牌背面朝上发放"),
    (r"毎ターン引くフォトカードは(\d+)枚になる", lambda m: f"每回合只抽{m[1]}张照片卡"),
    (r"(手札や心得|手札|心得)の順番(?:を?入れ替え禁止|を入れ替えることが(?:でき|出来)ない)",
     lambda m: {"手札や心得": "手牌和心得", "手札": "手牌", "心得": "心得"}[m[1]] + "无法调整顺序"),
    (r"(?:この(?:レッスン・)?ステージでは、?)?(\d+)種類の役しか(?:得点|適用)されない",
     lambda m: f"本场只有{m[1]}种牌型能得分"),
    (r"(\d+)枚の(?:フォト)?カードを手札にし、?それ以降(?:フォトカードを)?フォトライブラリーから引くことはできない",
     lambda m: f"开局手牌为{m[1]}张照片卡，之后不能再从照片库抽牌"),
    (rf"{_ALL}の(アルファベット|ナンバー)カードが裏向きで配られる", lambda m: f"所有{CARD_KINDS[m[1]]}背面朝上发放"),
    (rf"確定できる枚数{_MINUS}(\d+)", lambda m: f"可确定的张数-{m[1]}"),
    (r"選んだフォトカードの合計ランクが(\d+)以下でないと確定できない|合計ランク(\d+)以下でしか確定できない",
     lambda m: f"所选照片卡点数合计须在{m[1] or m[2]}以下才能确定"),
    (r"手札からランダムに(?:フォトカードが)?(\d+)枚、?強制的に選ばれる", lambda m: f"随机强制选中{m[1]}张手牌"),
    (r"(確定した時|確定時|ターン終了時)、?手札からランダムなフォトカードを(\d+)枚使用済みにする",
     lambda m: f"{'回合结束' if m[1] == 'ターン終了時' else '确定'}时，随机{m[2]}张手牌变为已使用"),
    (r"毎ターンメンタルダメージが(\d+)発生する", lambda m: f"每回合受到{m[1]}点精神伤害"),
    (rf"(?:(?:ターン毎に|毎ターン)、?)?(?:{_ALL}の)?(.+?)(?:を含むフォトカード)?から得られるテクニックが減少していく",
     lambda m: (t := _target(m[1])) and f"包含{t}的照片卡提供的技巧逐回合减少"),
    (r"毎ターン(.+?)のテクニックが減少", lambda m: (t := _target(m[1])) and f"包含{t}的照片卡提供的技巧逐回合减少"),
    (r"(\d+)枚のフォトカードを確定しなければ、?パフォーマンス[pP][tT]には反映されません",
     lambda m: f"必须确定{m[1]}张照片卡才能计入表现分"),
    (rf"{_ALL}の心得を裏返して、?シャッフルする", lambda m: "所有心得翻面并打乱顺序"),
    (r"選んだフォトカードと同ランクのフォトカードが強制的に選択される", lambda m: "同点数的照片卡会被一并强制选中"),
    (r"確定時、?フォトライブラリーからランダムで(\d+)枚使用済みにされる", lambda m: f"确定时，照片库中随机{m[1]}张变为已使用"),
    (rf"初期手札数(\+|{_MINUS})(\d+)", lambda m: f"初始手牌数{'+' if m[1] == '+' else '-'}{m[2]}"),
    (r"パフォーマンス[pP][tT]の計算に使用される基礎能力はVo\.?、?Da\.?、?Vi\.?の平均値になる",
     lambda m: "表现分改按Vo、Da、Vi的平均值计算基础能力"),
    (r"アクティブステージスキルが(\d+)回までしか使用できない", lambda m: f"主动舞台技能最多只能使用{m[1]}次"),
    (r"(\d+)ターン目以降の各ターン、?(\d+)枚の心得の効果が無効になる",
     lambda m: f"第{m[1]}回合起，每回合有{m[2]}个心得的效果失效"),
    (r"フォトカードの補充時、?裏向きで配られる(\(変更、?スキルによる追加は対象外\))?",
     lambda m: "补充的照片卡背面朝上发放" + ("（换牌和技能追加的除外）" if m[1] else "")),
    (r"新たに引くフォトカードは、?すべて裏向きになる", lambda m: "新抽到的照片卡全部背面朝上"),
    (r"毎ターンランダムに(\d+)枚の(フォトカード|手札)が選択できなくなる",
     lambda m: f"每回合随机{m[1]}张{'手牌' if m[2] == '手札' else '照片卡'}无法选择"),
)
_STAGE_RULES = tuple((re.compile(pattern), fmt) for pattern, fmt in _STAGE_RULES)


def stage_rule_text(word: str) -> str | None:
    """Translate one ステージ効果 sentence; the board joins its wrapped lines before calling this."""
    word = word.rstrip("。")
    for pattern, fmt in _STAGE_RULES:
        if (m := pattern.fullmatch(word)) and (target := fmt(m)):
            return target
    return None


def stage_effect_text(word: str) -> str | None:
    """Translate Stage 283 insight/skill effect prose independent of layout."""
    if rule := stage_rule_text(word):
        return rule
    if m := re.fullmatch(r"最初に得点されたフォトカードが(\d+)回再発動する", word):
        return f"首张得分的照片卡额外发动{m[1]}次"
    if word in EFFECTS:
        return EFFECTS[word]
    if m := re.fullmatch(r"確定した時の経験が([0-9]+)以下の場合、(センス|テクニック)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"确定时经验{m[1]}以下时，{STATS[m[2]]}{m[3]}"
    if m := re.fullmatch(r"確定した後、残りの手札にある2/8/3、1枚×([0-9]+)を(センス|テクニック)に加える", word):
        return f"确定后，剩余手牌每张2/8/3使{STATS[m[2]]}+{m[1]}"
    if m := re.fullmatch(r"確定した役がこのレッスン・ステージで既に得点済みの場合、(センス|テクニック)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"确定的牌型在本场已得过分时，{STATS[m[1]]}{m[2]}"
    if m := re.fullmatch(r"得点されたフォトカードのランクの合計が([0-9]+)以上なら(センス|テクニック)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"得分照片卡点数总和达{m[1]}以上时{STATS[m[2]]}{m[3]}"
    if m := re.fullmatch(r"初期手札数([+-][0-9]+)、(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"初始手牌数{m[1]}，{STATS[m[2]]}{m[3]}"
    if m := re.fullmatch(r"レッスン・ステージで受けたメンタルダメージの値だけ、(テクニック|センス)を増加", word):
        return f"按本场受到的精神伤害值提升{STATS[m[1]]}"
    if m := re.fullmatch(r"フォトライブラリーの残りフォトカード1枚×([0-9]+)を(テクニック|センス)に加える", word):
        return f"照片库每张剩余照片卡使{STATS[m[2]]}+{m[1]}"
    if m := re.fullmatch(r"(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)、レッスン・ステージ終了時に経験([0-9]+)獲得", word):
        return f"{STATS[m[1]]}{m[2]}，本场结束时获得{m[3]}经验"
    if m := re.fullmatch(r"(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)、(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"{STATS[m[1]]}{m[2]}，{STATS[m[3]]}{m[4]}"
    if word == "ストレート、ストレートフラッシュ、フラッシュを4枚のフォトカードで作ることができる":
        return "顺子、同花顺、同花只需4张照片卡即可组成"
    if re.fullmatch(r"1ランク開きがあっても、ストレートを作ることができる(?:\(.*\))?", word):
        return "允许间隔1个点数仍可组成顺子"
    if m := re.fullmatch(r"チャージ:([0-9]+)回変更する", word):
        return f"充能：换牌{m[1]}次"
    if m := re.fullmatch(r"確定時、(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"确定时，{STATS[m[1]]}{m[2]}"
    if m := re.fullmatch(r"発動時、メンタル([0-9]+)回復", word):
        return f"发动时，恢复{m[1]}精神"
    if m := re.fullmatch(r"(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return STATS[m[1]] + m[2]
    if m := re.fullmatch(r"習得している心得の数×(\d+)を(センス|テクニック)に加える", word):
        return f"每项已学心得使{STATS[m[2]]}+{m[1]}"
    if m := re.fullmatch(r"レッスン・ステージ終了時、経験(\d+)獲得", word):
        return f"课程或舞台结束时，获得{m[1]}经验"
    m = re.fullmatch(r"確定した役に(.+)を含む場合、(テクニック|センス)([+×][0-9]+(?:\.[0-9]+)?)", word)
    if m and m[1] in HANDS:
        return f"确定的牌型包含{HANDS[m[1]]}时，{STATS[m[2]]}{m[3]}"
    if m := re.fullmatch(r"(?:チャージ:)?(.+)を(\d+)回確定する", word):
        if m[1] in HANDS:
            return f"充能：确定{m[2]}次{HANDS[m[1]]}"
    if m := re.fullmatch(r"(?:チャージ)?:?(\d+)回変更する", word):
        return f"充能：换牌{m[1]}次"
    if m := re.fullmatch(r"残り手札(\d+)枚", word):
        return f"剩余手牌{m[1]}张"
    if m := re.fullmatch(r"発動時、変更回数\+(\d+)", word):
        return f"发动时，换牌次数+{m[1]}"
    if m := re.fullmatch(r"ナンバーカード得点時、(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"数字牌得分时，{STATS[m[1]]}{m[2]}"
    if m := re.fullmatch(r"残り変更回数([0-9]{1,2})(以上|以下)で(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        op = "以上" if m[2] == "以上" else "以下"
        return f"剩余换牌次数{m[1]}次{op}时{STATS[m[3]]}{m[4]}"
    if "得点時、" in word and (m := re.fullmatch(r"(.+?)得点時、(テクニック|センス)([+×-][0-9]+(?:\.[0-9]+)?)", word)):
        if idol := ALL_IDOL_NAMES.get(m[1]):
            return f"{idol}得分时，{STATS[m[2]]}{m[3]}"
    if m := re.fullmatch(r"(.+?)と(.+?)が同じポジションとして扱われる", word):
        if (a := ALL_IDOL_NAMES.get(m[1])) and (b := ALL_IDOL_NAMES.get(m[2])):
            return f"{a}与{b}视为同一位置"
    if m := re.fullmatch(r"確定した役に全てのポジションを含む時、(センス|テクニック)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"确定的牌型包含所有位置时，{STATS[m[1]]}{m[2]}"
    if m := re.fullmatch(r"確定したフォトカードが(\d+)枚以下の場合、(センス|テクニック)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"确定的照片卡不超过{m[1]}张时，{STATS[m[2]]}{m[3]}"
    if m := re.fullmatch(r"([0-9A-Z]+(?:/[0-9A-Z]+)+)得点時、(センス|テクニック)([+×-][0-9]+(?:\.[0-9]+)?)、"
                         r"(センス|テクニック)([+×-][0-9]+(?:\.[0-9]+)?)", word):
        return f"{m[1]}得分时，{STATS[m[2]]}{m[3]}，{STATS[m[4]]}{m[5]}"
    if m := re.fullmatch(r"レッスン・ステージ開始時、☆の心得を(\d+)つ習得する(?:\(空きが必要\)?)?", word):
        return f"课程或舞台开始时，学习{m[1]}个☆心得（需有空位）"
    m = re.fullmatch(r"(.+?)[ー・-]?(テクニック|センス)([+×][0-9]+(?:\.[0-9]+)?)", word)
    if m and m[1] in HANDS:
        return f"{HANDS[m[1]]}　{STATS[m[2]]}{m[3]}"
    return None


_effect = stage_effect_text


def stage_effect_labels(readings, image, full_page=False):
    """Localize only foreground insights, hand previews, insight tags and skill conditions."""
    popup = any(word in ("心得詳細", "サポートアイドル詳細", "プロデュースアイドル詳細")
                and in_region(box, (320, 70, 960, 240)) for box, word in readings)
    result = []
    for box, word in readings:
        x, y, w, h = box
        if popup and not in_region(box, (325, 250, 955, 490)):
            continue
        if full_page and not in_region(box, (40, 80, 1240, 700)):
            continue
        if word in HANDS and (full_page or in_region(box, (940, 413, 1216, 477)) or h >= 18):
            result.append(Label(box, HANDS[word]))
        elif in_region(box, (190, 605, 375, 687)) and (m := re.fullmatch(r"[ゾソ]ーン(\d+(?:[.,]\d+)?)倍", word)):
            result.append(Label(box, f"Zone×{m[1].replace(',', '.')}", control="action"))
        elif in_region(box, (962, 525, 1262, 574)) and (m := re.fullmatch(r"ゾーン×(\d+(?:\.\d+)?)", word)):
            result.append(Label(box, f"Zone×{m[1]}", control="action"))
        elif in_region(box, (440, 625, 920, 690)) and (m := re.fullmatch(r"[残殊孩强](\d{1,2})", word)):
            # 「残 3」 on the 確定する/変更する buttons: only the small 残 is text; the count keeps its own glyphs.
            result.append(Label((x + 8, y + round(h * 0.44), 20, round(h * 0.5)), "剩", control="action"))
        elif word in TAGS and h <= 34 and w <= 90:
            # Small capsules on insight cards (hand bar, practice list, schedule shelf, popups). OCR includes the
            # capsule's bright rim. Sample inside the rim.
            if w >= 42 and h >= 18:
                box = (x + 4, y + 1, w - 8, h - 3)
            result.append(Label(box, TAGS[word], control="action"))
        elif popup or full_page or in_region(box, (95, 556, 1038, 708)):
            name = INSIGHTS.get(word.replace("焼き付くー瞬", "焼き付く一瞬"))
            target = name or _effect(word)
            if target and target != word:
                result.append(Label(box, target, "left"))
    return result
