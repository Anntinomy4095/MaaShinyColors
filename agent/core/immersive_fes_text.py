"""Read-only localization for recognized Fes and Match Live layouts."""

import re

import numpy as np

from agent.core.immersive_ui_labels import Label, in_region, joined_label, labels


HEADER = (44, 12, 368, 67)
DATE_END = r"(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])([01]\d:[0-5]\d|2[0-3]:[0-5]\d)まで"
RIGHTS_USE = r"フェス参加権を(\d{1,2})消費します"
COUNTDOWN = r"あと(-?\d{1,2}:\d{2})"
AREA = r"エリア(\d{1,2})"
STAGE = r"ステージ(\d{1,3})"
REGION_STAGE = AREA + STAGE
FORMATIONS = {
    "Vocal担当": "歌唱担当", "Dance担当": "舞蹈担当", "Visual担当": "形象担当",
    "メロディライン": "旋律线", "Leader": "队长", "Center": "中心位",
}
STAGE_FIELDS = {
    "達成率": "完成率", "ステージ情報": "关卡信息", "ステージ情報▶": "关卡信息▶",
    "ステージ情報ル": "关卡信息", "詳細": "详情", "獲得報酬": "获得奖励",
    "快晴": "晴朗", "雨": "雨天", "曇り": "多云", "ミドルペース": "中速",
    "スローペース": "慢速", "ハイペース": "快速", "キュート": "可爱", "クール": "冷静",
    "リラックス": "放松", "優勢適性": "优势适性", "特殊行動なし。": "无特殊行动",
    "ステージ効果": "关卡效果", "楽曲情報": "歌曲信息", "ライバル情報": "对手信息",
    "ポジティブ": "积极", "エモーショナル": "感性", "晴れ": "晴天", "くもり": "多云",
    "楽曲適性": "歌曲适性", "環境適性": "环境适性", "パフォーマンス適性": "表演适性",
}


# Fixed lettering inside the help illustrations is often too small for full-frame
# OCR. Bind each group to its verified panel's 64-bit horizontal difference hash.
# No layout below applies to the playable screen or a replaced illustration.
APTITUDE_EFFECTS = 0x5B5B531353531304
HELP_INSETS = {
    0x296D4D19189F8F0F: (  # Introduction
        (116, 296, 44, 12, "匹配演出"), (680, 300, 73, 15, "关卡任务"),
        (697, 399, 42, 12, "获得奖励"), (868, 295, 34, 13, "设施一览"),
        (661, 450, 33, 13, "分数详情"),
    ),
    0x666D6D6565C54670: (  # Stage selection
        (164, 380, 61, 19, "关卡1"), (413, 406, 43, 14, "可爱"), (276, 437, 49, 17, "获得奖励"),
        (1063, 327, 108, 37, "表演适性"), (563, 259, 55, 14, "匹配演出"),
        (664, 260, 52, 14, "关卡信息"), (831, 277, 24, 14, "详情"),
    ),
    0x4331313139395959: ((312, 260, 41, 12, "关卡详情"),),
    0x494B4D4F4F4F4D49: (
        (1043, 310, 69, 14, "关卡任务"), (1058, 403, 40, 11, "获得奖励"),
        (1024, 452, 33, 12, "分数详情"),
    ),
    0x3773333F2F7F7737: ((652, 425, 105, 22, "连携表现"),),
    0x494D595159014149: ((279, 393, 132, 19, "发动被动技能！"),),
    0x2527212165676121: ((320, 331, 32, 11, "换技能"), (410, 331, 32, 11, "换技能")),
    0x51525B4B6E5B7372: (
        (192, 402, 38, 13, "换技能"), (300, 402, 38, 13, "换技能"), (408, 402, 38, 13, "换技能"),
        (483, 355, 62, 17, "积分修正"), (573, 400, 62, 17, "积分修正"), (483, 455, 62, 17, "表现值"),
    ),
    0x28682C0C1CCC6C6C: ((150, 280, 55, 14, "演出编队"), (407, 316, 36, 12, "自动编队")),
    APTITUDE_EFFECTS: (  # Narrow rows and separate effect arrows
        (161, 341, 221, 39, "精神伤害"), (432, 341, 156, 39, "表现值修正"),
        (195, 382, 136, 39, "获得积分"), (432, 382, 156, 39, "情绪修正"),
        (989, 350, 60, 17, "歌曲适性"), (973, 370, 47, 12, "可爱"),
        (973, 383, 36, 12, "冷静"), (973, 396, 58, 12, "积极"),
        (973, 409, 58, 12, "放松"), (973, 422, 80, 13, "感性"),
    ),
    0x31F9C6CBC1F0E4EE: (  # Facilities
        (297, 266, 102, 18, "关卡任务"), (296, 304, 60, 12, "赢得关卡"),
        (295, 340, 86, 12, "达成完美胜利"), (295, 373, 88, 22, "总分达到4,000"),
        (322, 405, 51, 14, "获得奖励"), (629, 281, 34, 13, "设施一览"),
        (893, 437, 29, 13, "道具"), (970, 302, 190, 29, "歌唱基础值提升"),
        (947, 353, 234, 28, "减少精神伤害"), (1020, 405, 89, 28, "积分+"),
    ),
    0x389B3352D3D3D88E: (
        (126, 280, 34, 12, "排行榜"), (319, 303, 42, 13, "当前排名"),
        (1013, 294, 163, 22, "累计积分排行"),
    ),
    0x656CBC995342939A: (
        (766, 259, 50, 13, "解锁服装数"), (831, 259, 51, 13, "加成等级"),
        (965, 259, 31, 13, "下一级"), (1062, 294, 66, 18, "前往办公桌"),
    ),
    0x3B2C2B6B6B939C21: ((538, 289, 160, 33, "名次高低"), (507, 348, 222, 33, "获得星数多少")),
    0x923333717373331A: ((221, 248, 42, 13, "奖杯"), (375, 258, 31, 10, "切换"), (524, 257, 43, 11, "仅看已有")),
    0x1898311B5B1DB5B5: ((123, 313, 42, 12, "匹配演出"), (116, 389, 30, 11, "区域1")),
    0x11151555D7171731: ((744, 258, 45, 12, "匹配演出"), (732, 343, 26, 11, "区域1"), (827, 421, 28, 12, "关闭")),
}


def _inset_labels(image):
    reduced = np.asarray(image.crop((76, 239, 1204, 485)).convert("L").resize((9, 8)))
    fingerprint = int.from_bytes(np.packbits(reduced[:, 1:] > reduced[:, :-1]).tobytes(), "big")
    for expected, captions in HELP_INSETS.items():
        if (fingerprint ^ expected).bit_count() <= 2:
            result = []
            for x, y, w, h, text in captions:
                align, control = "center", "action"
                if expected == APTITUDE_EFFECTS:
                    if x < 900:
                        control = "fine_print"
                    else:
                        align, control = "left", "item_title"
                result.append(Label((x, y, w, h), text, align, control))
            return result
    return []


def _match_help(readings, image):
    close = labels(readings, (569, 558, 719, 633), {"閉じる": "关闭"}, control="action")
    if not close or not labels(readings, HEADER, {"マッチライブ": "", "ステージ選択": ""}):
        return "", []
    heading = labels(readings, (173, 65, 905, 137), {
        "MATCHLIVEとは?": "什么是匹配演出？", "エリアとステージ選択について": "选择区域与关卡",
        "MATCHLIVEIにOWT1": "匹配演出①", "MATCHLIVEIにつWT2": "匹配演出②",
        "MATCHLIVEIにつWT3": "匹配演出③", "MATCHLIVEについT4": "匹配演出④",
        "MATCHLIVEについT5": "匹配演出⑤", "ファイトスキルについて": "对战技能",
        **{f"MATCHLIVEについて{i}": f"匹配演出{i}" for i in range(1, 6)},
        "適性について1": "适性①", "適性について2": "适性②", "施設について": "设施",
        "ランキングについて": "排行榜", "ボーナスについて": "属性加成", "スキル効果について": "技能效果",
        "トロフィーについて": "奖杯", "イベントショップについて": "活动商店", "スキップについて": "跳过关卡",
    }, "left", control="help_title")
    if not heading:
        return "", []
    body = labels(readings, (71, 141, 1216, 554), {
        **STAGE_FIELDS, **FORMATIONS,
        "育てたフェスアイドルとー緒に": "带上你培养的演出偶像",
        "ライバルユニットと、1対1で競い合うライブが開催!": "与对手队伍展开一对一演出对决！",
        "ステージを選択してマツチライプに挑戦!": "选择关卡，挑战匹配演出！",
        "ライブに勝利して報酬GET!!": "赢得演出即可领取奖励！",
        "施設強化や、ボーナスで": "强化设施、提升加成",
        "有利にステージを進めよう!": "让通关更轻松！",
        "マッチライブは毎日挑戦可能ですが、ー定期間ごとにリセットされ、ランキングの報酬やショップ報酬などが受け取れます":
            "匹配演出每天都能挑战，定期重置。可获得排名奖励、商店奖励等。",
        "エリアを選択し、各ステージに挑戦しましょう": "选择区域，挑战各个关卡",
        "ステージには様々な特徴が存在します": "每个关卡都有不同的特点",
        "アイドルとステージの適性を考えながら編成すると勝率アップ!": "根据关卡特点选择适性相符的偶像，提升胜率！",
        "マッチライブはオートで進行し、メロディラインに合わせてアピールが行われます": "匹配演出会自动进行，偶像按旋律线依次表现",
        "メロディラインでどのアイドルがアピールするか確認しよう!": "从旋律线确认每回合由谁表现！",
        "各タームごとに担当がオートでアピール": "每回合由对应担当自动表现",
        "PerfectGoodNormalBadは自動で決定": "系统自动判定完美、良好、普通或失误",
        "マッチライブは全11ターム存在し、タームごとの勝敗を決めながら": "匹配演出共11回合，每回合都会分出胜负",
        "最終合計ポイントが高いユニットが勝利となります": "最终总积分较高的队伍获胜",
        "アピールからポイントが": "根据表现得分", "決まり勝敗が確定": "决定本回合胜负",
        "合計ポイントが貯まっていく!": "积分不断累加！", "11ターム全てのポイントの合計で": "根据11回合的总积分",
        "勝敗が決定!": "决出胜负！", "すべてのタームで勝利すればPerfectLive!": "所有回合全胜即可达成完美演出！",
        "マッチライブではフェスでいうターンを「ターム」とし": "匹配演出的每个乐段相当于普通演出的一个回合",
        "ターム毎にアピールや効果が発動します": "每回合都会发动表现或效果",
        "ターム毎の発動内容": "各回合的发动内容", "パッシブスキル": "被动技能", "ファイトスキル": "对战技能",
        "ライブアピール": "现场表现", "思い出アピール": "回忆表现", "テンションのアップ": "提升情绪",
        "思い出ゲージの増加": "增加回忆量表", "メロディラインは全11ターム": "旋律线共11回合",
        "ターム以前のアイドルのアピール次第で": "根据偶像先前的表现", "リンクアピールも発動": "还可发动连携表现",
        "全11タームで、各担当アイドルを活躍させ勝利を掴みましょう": "让各担当偶像在11回合中发挥实力，赢得胜利",
        "マッチライブでは各タームでの、アピール担当以外のアイドルのパッシブスキルが発動します":
            "匹配演出中，每回合负责表现以外的偶像可以发动被动技能",
        "パッシブスキルはアピールの担当以外のアイドルから、各1つずつ(累計4つ)発動する可能性があります":
            "其余偶像每人最多发动1个被动技能，合计最多4个",
        "パッシブスキルの発動数には限りがあるので": "被动技能的发动次数有限", "有利なパッシブスキルを": "让有利的被动技能",
        "どのタイミングで発動できるようにするかが、": "在合适的时机发动", "編成の鍵になります": "是编队的关键",
        "パッシプスキルは発動条件を満たした物が発動しますが、いくつかのスキルは発動条件を満たすことができません。":
            "被动技能满足条件后才会发动，部分技能在此模式下无法满足条件。",
        "詳細はへルプをご確認ください": "详情请查看帮助",
        "マッチライブでの思い出アピールはCenterアイドルが確定でアピールします": "匹配演出中，回忆表现一定由中心位偶像发动",
        "ゲージ量によっで思い出アピール値が変化!": "回忆表现值随量表蓄积量变化！",
        "思い出アピールまでに": "发动回忆表现前", "どれだけゲージが貯められるかが重要です!": "尽量积满回忆量表！",
        "マッチライブで活躍する新スキル「ファイトスキル」が登場!": "匹配演出新增「对战技能」！",
        "ファイトスキルはサポートアイドルが持つスキルです": "对战技能由支援偶像持有",
        "フェスアイドルと同じサポートアイドルのみ設定可能です": "只能选择与演出偶像同一人的支援偶像",
        "ファイトスキルはライブ中に確定で発動します": "对战技能在演出中必定发动",
        "またファイトスキルについてもPERFECT等の成功度合いが存在します": "对战技能也有完美等不同的成功判定",
        "マッチライブで活躍する新要素「適性」が登場!": "匹配演出新增「适性」！",
        "プロデュースアイドルに新たに適性が追加!": "育成偶像新增适性！", "適性には様々なものが存在します": "适性分为以下几类",
        "プロデュースアイドルの適性は、育成時にフェスアイドルに引き継がれます": "育成结束后，演出偶像会继承育成偶像的适性",
        "「適性」には様々な効果があり、特訓で効果を強化できる場合があります": "适性有多种效果，部分效果可通过特训强化",
        "適性には様々な効果があります": "不同适性的效果", "メンタルダメージ減少↓アピール値補正": "减少精神伤害　调整表现值",
        "獲得ポイント": "获得积分", "テンション補正": "情绪调整", "適性はアイドルの特訓を進めることで": "对偶像进行特训",
        "上昇する場合があります": "有机会提升适性", "適性を強化しつつ、効果に注意しながらユニットを編成しましょう": "强化适性，结合各项效果编队",
        "マッチライブではステージで獲得したアイテムを使用して施設を強化できます": "可用匹配演出关卡中获得的道具强化设施",
        "ステージクリアで、アイテムをGET!": "通关即可获得道具！", "アイテムを使用して施設を強化!": "使用道具强化设施！",
        "ライブを有利に進める効果を発揮!": "获得演出加成！", "施設のレベルや効果はリセットされません。永続的に効果を発揮します": "设施等级和效果永久保留，持续生效。",
        "マッチライブでランキング上位を目指して、報酬をGET!": "在匹配演出中争取高排名，获得奖励！",
        "ハイスコアや累計ポイントなどの": "可按最高分、累计积分等", "ランキングが存在!": "查看排名！",
        "一部ランキングでは入賞報酬として称号も獲得可能!": "部分排行榜还能获得称号奖励！", "総合ランキング": "综合排名",
        "ランキング称号はマッチライブの切り替わり毎に獲得できます": "匹配演出每期更换时均可获得排名称号",
        "衣装数・特訓数・ファン数・MVアイドル数によって基礎ステータスを強化するボーナスが登場!": "服装、特训、粉丝及MV偶像的数量可为基础属性提供加成！",
        "衣装数・特訓数・ファン数・MVアイドル数に応じてボーナスレベルがアップ!": "服装、特训、粉丝及MV偶像越多，加成等级越高！",
        "衣装": "服装", "特訓": "特训", "累計ファン数": "累计粉丝数", "MVアイドル数": "MV偶像数",
        "ボーナスレベルが上がると...": "加成等级提升后…", "基礎ステータスがアップ!": "基础属性随之提高！",
        "マッチライブ中ではー部発揮されない効果や変更された効果があります": "匹配演出中，部分技能效果会失效或改变",
        "発揮されない、効果・条件の一例": "无效的效果和条件举例", "変更される効果の一例": "效果变化举例",
        "デュエット": "二重唱", "必ず最初/最後にアピール": "必定最先或最后表现", "一気に満足させる": "立即满足评审",
        "注目度UP/DOWN": "关注度升降", "Excellentアピール": "卓越表现",
        "また「ターン条件」はマッチライブ中、タームとして扱われます": "匹配演出中的「回合条件」按乐段计算",
        "様々な条件をクリアすることで「トロフィー」が獲得できます": "满足相应条件即可获得奖杯",
        "トロフィーのー覧から獲得条件をチェック!": "在奖杯列表查看获得条件！",
        "獲得したトロフィーはリセットされず、永続的に確認可能です": "已获得的奖杯永久保留，可随时查看",
        "マッチライブでステージに挑戦すると「マッチライブポイント」が獲得できます": "挑战关卡即可获得匹配演出积分",
        "マッチライブポイントを集めて": "收集匹配演出积分", "特別のアイテムやマッチライブで必要な強化アイテムと交換しよう!": "兑换特殊道具和匹配演出所需的强化道具！",
        "各ステージのミッションを全てクリアするとスキップが可能になります": "完成关卡内的全部任务后，即可跳过该关卡",
        "スキップを活用して効率的にアイテムを獲得しよう!": "使用跳过功能快速获取道具！",
        "スキップ": "跳过", "キャンセル": "取消", "スキッブ結果": "跳过结果",
    }, control="action")
    if not body:
        return "", []
    insets = _inset_labels(image)
    # A single OCR rectangle can include two different fields and their
    # directional icons. Prefer the verified boxes where both sources exist.
    def covered(label):
        x, y, w, h = label.box
        return any(bx < x + w and x < bx + bw and by < y + h and y < by + bh
                   for bx, by, bw, bh in (item.box for item in insets))

    return "match_help", heading + [label for label in body if not covered(label)] + insets + close


def _numbers(readings, region, pattern, replacement, *, align="left", control=""):
    found = []
    for box, word in readings:
        match = re.fullmatch(pattern, word)
        if match and in_region(box, region):
            found.append(Label(box, match.expand(replacement), align, control))
    return found


def _button(readings, region, separated, direct, target):
    direct_label = labels(readings, region, {direct: target}, control="action")
    if direct_label:
        return direct_label
    parts = [[box for box, word in readings if word == text and in_region(box, region)]
             for text in separated]
    if parts and all(len(part) == 1 for part in parts):
        return [joined_label([part[0] for part in parts], target)]
    return []


def _stage_numbers(readings, region, control="action", align="left"):
    return (
        _numbers(readings, region, REGION_STAGE, r"区域\1 关卡\2", control=control, align=align)
        + _numbers(readings, region, AREA, r"区域\1", control=control, align=align)
        + _numbers(readings, region, STAGE, r"关卡\1", control=control, align=align)
    )


def _match_skip(readings, image):
    title = labels(readings, (85, 42, 249, 92), {"スキップ": "跳过"}, "left")
    other_controls = labels(readings, (66, 122, 1185, 171), {
        "参加権回復": "恢复参加权", "強化アイテム一覧": "强化道具",
        "強化アイテムー覧": "强化道具", "絞り込み": "筛选", "交り込み": "筛选",
    }, control="action")
    if not title or not other_controls:
        return "", []

    start_title = labels(readings, (403, 40, 802, 92), {"スキップ確認": "确认跳过"}, "left")
    start = labels(readings, (647, 587, 837, 660), {"スキップ開始": "开始跳过"}, control="action")
    if start_title and start:
        copy = labels(readings, (370, 105, 918, 171), {
            "フェス参加権を消費して、以下のステージをスキップします": "将消耗参加权以跳过以下关卡",
            "よろしいですか?": "确认继续吗？",
        })
        count = labels(readings, (719, 214, 875, 273), {"スキップ回数": "跳过次数"}, "left")
        reward = labels(readings, (387, 238, 588, 286), {"獲得報酬": "获得奖励"}, "left")
        cancel = labels(readings, (450, 587, 646, 661), {"キャンセル": "取消"}, control="action")
        return "match_skip_confirm", (start_title + start + copy + count + reward + cancel
                                      + _stage_numbers(readings, (381, 180, 710, 233), control=""))

    result_title = labels(readings, (252, 55, 588, 111), {"スキップ結果": "跳过结果"}, "left")
    close = labels(readings, (575, 563, 715, 641), {"閉じる": "关闭"}, control="action")
    if result_title and close:
        fields = labels(readings, (250, 128, 1002, 549), {
            "獲得報酬": "获得奖励", "スキップ回数": "跳过次数", "獲得マニー": "获得金币",
        }, "left")
        return "match_skip_result", result_title + close + fields

    spend = labels(readings, (1039, 574, 1225, 625), {"参加権消費数": "消耗参加权"}, "left")
    skip = labels(readings, (725, 579, 924, 633), {"スキップする": "跳过关卡"}, control="action")
    if not spend or not skip or min(image.getpixel((306, 40))) < 220:
        return "", []
    rows = _stage_numbers(readings, (61, 177, 1144, 570))
    reward = labels(readings, (67, 178, 797, 568), {
        "獲得報酬": "获得奖励", "獲得叛酬": "获得奖励", "搜得致酬": "获得奖励",
    }, "left")
    footer = labels(readings, (379, 584, 716, 662), {
        "キャンセル": "取消", "クリア": "清空",
    }, control="action")
    timer = _numbers(readings, (737, 635, 876, 682), COUNTDOWN, r"剩\1", control="pill")
    return "match_skip", title + other_controls + spend + skip + rows + reward + footer + timer


def _match_main(readings, image):
    title = labels(readings, HEADER, {"マッチライブ": "匹配演出"}, "left")
    prompt = labels(readings, (95, 145, 365, 199), {"タッチしてステージを選択": "点击选择关卡"}, "left")
    skip = labels(readings, (1112, 509, 1256, 562), {"スキップ": "跳过"}, control="action")
    if not title or not prompt or not skip or min(image.getpixel((306, 40))) < 220:
        return "", []
    top = labels(readings, (486, 10, 1272, 78), {
        "遊び方": "玩法", "ランキング": "排行榜", "ランキング集計期間": "排名统计时间",
        "ランキング集計期問": "排名统计时间", "グループ": "分组", "グルーブ": "分组",
        "順位": "名次",
    }, control="action")
    area = labels(readings, (195, 211, 355, 683), {"達成率": "完成率"}, control="action")
    footer = labels(readings, (517, 609, 1264, 709), {
        "ショップ": "商店", "マッチライブ": "匹配演出", "ユニット編成": "编队",
        "施設一覧": "设施一览", "ボーナス": "加成", "トロフィー": "奖杯", "ミッション": "任务",
    }, control="action")
    date = _numbers(readings, (623, 27, 841, 78), DATE_END, r"截至\1/\2 \3")
    timer = _numbers(readings, (1112, 557, 1259, 602), COUNTDOWN, r"剩\1", control="pill")
    locked = _numbers(readings, (98, 340, 403, 455),
                      AREA + r"のステージをす[べベ]てクリア", r"通关区域\1的全部关卡")
    return "match_main", (title + prompt + skip + top + area + footer + date + timer
                           + locked + _stage_numbers(readings, (24, 205, 204, 651)))


def _match_stages(readings, image):
    title = labels(readings, HEADER, {"ステージ選択": "关卡选择"}, "left")
    choose = labels(readings, (1093, 610, 1247, 676), {"決定": "确定"}, control="action")
    if not title or not choose or min(image.getpixel((306, 40))) < 220:
        return "", []
    copy = labels(readings, (24, 88, 1230, 576), STAGE_FIELDS, control="action")
    guide = labels(readings, (206, 615, 1005, 702), {
        "ステージをクリアして施設強化アイテムやイベントポイントを": "通关即可获得设施强化道具",
        "獲得しましょう♪": "与活动积分♪",
    }, "left")
    timer = _numbers(readings, (1107, 674, 1257, 720), COUNTDOWN, r"剩\1", control="pill")
    return "match_stages", (title + choose + copy + guide + timer
                             + _stage_numbers(readings, (22, 88, 1221, 590)))


def _stage_criteria(readings, region):
    words = [(box, word) for box, word in readings if in_region(box, region)]
    found = labels(words, region, {"ステージに勝利する": "赢得关卡"}, "left")
    found += _numbers(words, region, r"(\d{1,2})タ[ー一][ンム]以上勝利してクリアする",
                      r"赢下至少\1回合并通关")
    found += _numbers(words, region, r"最終累計スコア([\d,]+)以上で勝利する",
                      r"累计分数达到\1并获胜")
    for first, word in words:
        match = re.fullmatch(r"(?:最終累計スコア([\d,]+)以上で勝|(\d{1,2})タ[ー一][ンム]以上勝利してクリアす)", word)
        if not match:
            continue
        score, terms = match.groups()
        suffix = "利する" if score else "る"
        trailing = [box for box, tail in words if tail == suffix and
                    abs(box[0] - first[0]) <= 12 and 9 <= box[1] - first[1] <= 34]
        if len(trailing) == 1:
            translation = f"累计分数达到{score}并获胜" if score else f"赢下至少{terms}回合并通关"
            found.append(joined_label([first, trailing[0]], translation, control="item_title"))
    return found


def _match_description(readings, image):
    title = labels(readings, (169, 29, 387, 87), {"ステージ詳細": "关卡详情"}, "left")
    close = labels(readings, (572, 614, 716, 680), {"閉じる": "关闭"}, control="action")
    tabs = labels(readings, (380, 103, 953, 163), STAGE_FIELDS, control="action")
    if title and close and len(tabs) >= 2:
        copy = labels(readings, (166, 167, 1096, 565), {
            **STAGE_FIELDS, "ステージミッション": "关卡任务", "全体DanceUP付与": "全体舞蹈提升",
        }, control="action")
        return ("match_stage_description", title + close + tabs + copy
                + _stage_numbers(readings, (167, 178, 396, 232))
                + _stage_criteria(readings, (699, 218, 1045, 454)))
    return "", []


def _match_info(readings, image):
    title = labels(readings, HEADER, {"マッチライブ詳細": "匹配演出详情"}, "left")
    start = labels(readings, (1081, 614, 1262, 705), {"ライブ開始": "开始演出"}, control="action")
    unit = labels(readings, (29, 348, 293, 406), {"マッチライブユニット編成": "匹配演出编队"}, "left")
    if not title or not start or not unit or min(image.getpixel((306, 40))) < 220:
        return "", []
    copy = labels(readings, (475, 26, 1272, 566), {
        **STAGE_FIELDS, **FORMATIONS,
    }, control="action")
    role = labels(readings, (107, 394, 471, 447), FORMATIONS, control="action")
    spend = _numbers(readings, (754, 610, 1092, 663), RIGHTS_USE, r"消耗\1个演出参加权")
    footer = labels(readings, (557, 625, 1089, 704), {
        "まとめて消費": "批量消耗", "消費した数に応じて報酬がUP!!": "消耗越多，获得的奖励越多！",
    }, control="action")
    maximum = _numbers(readings, (582, 625, 699, 660), r"最大(\d{1,2})まで", r"最多\1个", control="action")
    return ("match_info", title + start + unit + copy + role + spend + footer + maximum
            + _stage_numbers(readings, (667, 23, 840, 71)))


def _fes_unit(readings, image):
    title = labels(readings, HEADER, {"フェスユニット編成": "演出编队"}, "left")
    if not title or min(image.getpixel((306, 40))) < 220:
        return "", []
    melody = labels(readings, (25, 151, 193, 202), {"メロディライン": "旋律线"}, "left")
    automatic = labels(readings, (1064, 146, 1263, 207), {"おまかせ編成": "推荐编队"}, control="action")
    quick = labels(readings, (930, 146, 1134, 207), {"おまかせ": "推荐编队"}, control="action")
    swap = labels(readings, (119, 535, 1252, 597), {"スキル入替": "替换技能"}, control="action")
    if not (melody and automatic or quick and swap):
        return "", []
    top = labels(readings, (886, 16, 1202, 72), {
        "コピー": "复制", "ステージ詳細": "关卡详情",
    }, control="action")
    units = _numbers(readings, (15, 72, 1180, 127), r"ユニット(\d{1,2})", r"编队\1",
                     align="center", control="action")
    units += _numbers(readings, (529, 15, 698, 69), r"ユニット(\d{1,2})", r"编队\1")
    if quick:
        units += _numbers(readings, (127, 145, 301, 204), r"ユニット(\d{1,2})", r"编队\1")
        quick += labels(readings, (695, 145, 922, 204), {
            "別ユニットからコピ": "从其他编队复制", "別ユニットからコピー": "从其他编队复制",
        }, control="action")
    cards = labels(readings, (31, 212, 1258, 416), {
        **FORMATIONS, "タッチして編成": "点击编入",
    }, control="action")
    footer = labels(readings, (885, 623, 1249, 720), {
        "情報切替": "切换信息", "デフォルト": "默认",
        "タッチレて設定": "点击设置", "タッチして設定": "点击设置", "コスト": "消耗",
    }, control="action")
    return "fes_unit", title + melody + automatic + top + units + cards + footer + quick + swap


def _match_result(readings, image):
    replay = labels(readings, (24, 6, 144, 53), {"リプレイ": "回放"}, control="action")
    return_to_areas = labels(readings, (887, 631, 1090, 706), {"エリア選択へ": "返回区域"}, control="action")
    again = (labels(readings, (703, 628, 881, 702), {"もう1度挑戦": "再挑战1次"}, control="action"))
    if not replay or not return_to_areas or not again:
        return "", []
    notice = labels(readings, (361, 298, 914, 350), {
        "敗北したため使用したフェス参加権を返却しました": "因演出未获胜，已退回消耗的参加权",
    })
    close = labels(readings, (575, 402, 713, 477), {"閉じる": "关闭"}, control="action")
    if notice and close:
        return "match_loss_notice", notice + close
    score = labels(readings, (51, 503, 196, 558), {"スコア詳細": "分数详情"}, control="action")
    outcome = labels(readings, (105, 76, 619, 306), {
        "WIN!": "胜利！", "LOSE": "失败", "LOSE!": "失败！", "PerfectLive!": "完美演出！",
    }, control="action")
    if not score:
        return "", []
    tasks = labels(readings, (776, 26, 1139, 477), {
        "ステージミッション": "关卡任务", "ステージミッションォ": "关卡任务", "獲得報酬": "获得奖励",
    }, control="action")
    next_stage = labels(readings, (1086, 627, 1270, 702), {"次のステージへ": "下一关"}, control="action")
    return ("match_result", replay + return_to_areas + again + score + outcome + tasks + next_stage
            + _stage_criteria(readings, (786, 125, 1117, 418)))


def _match_live(readings, image):
    stage = _stage_numbers(readings, (28, 4, 176, 51), control="")
    skip = labels(readings, (1089, 29, 1184, 79), {"SKIP": "跳过"}, control="action")
    if not stage or not skip:
        return "", []
    start = labels(readings, (511, 484, 768, 587), {"Touch": "点击开始"}, control="action")
    return ("match_touch" if start else "match_live"), stage + skip + start


def _fes_lobby(readings, image):
    title = labels(readings, HEADER, {"フェス": "演出"}, "left")
    ranking = labels(readings, (28, 506, 293, 570), {
        "ランキング": "排行榜", "使用率": "使用率",
    }, control="action")
    unit = _button(readings, (875, 613, 1086, 706), ("フェス", "ユニット編成"),
                   "フェスユニット編成", "演出编队")
    if not title or not ranking or not unit or min(image.getpixel((306, 40))) < 220:
        return "", []
    menu = (
        _button(readings, (900, 428, 1061, 525), ("フェス", "リハーサル"), "フェスリハーサル", "演出彩排")
        + _button(readings, (1082, 428, 1251, 528), ("グレード", "フェス"), "グレードフェス", "排位演出")
    )
    join = _button(readings, (1095, 572, 1261, 662), ("フェスに", "参加する"), "フェスに参加する", "参加演出")
    info = labels(readings, (405, 12, 1277, 218), {
        "流行": "流行趋势", "マニーショップ": "金币商店", "コインショップ": "硬币商店",
        "ユニットボーナス強化中!": "编队加成提升中！",
        "達成度": "进度", "ミッション": "任务", "ミッション達成で報酬GET!": "完成任务领取奖励！",
        "トロフィー": "奖杯", "グレード報酬": "段位奖励",
    }, control="action")
    grade_reward = _button(readings, (1178, 85, 1280, 155), ("グレード", "報酬"), "グレード報酬", "段位奖励")
    promotion = _button(readings, (208, 94, 418, 222), ("昇格", "チャンス"), "昇格チャンス", "晋级机会")
    scores = labels(readings, (24, 263, 354, 474), {
        "現在のスコア": "当前分数", "グレード内順位/": "段位内名次 /",
        "残留ライン": "保级线", "昇格ライン": "晋级线",
    }, control="action")
    date = _numbers(readings, (400, 87, 996, 133),
                    r"グレード判定期[間問]" + DATE_END, r"段位评定截至\1/\2 \3")
    timer = _numbers(readings, (1104, 670, 1265, 718), COUNTDOWN, r"剩\1", control="pill")
    return ("fes_mode" if menu else "fes_lobby",
            title + ranking + unit + menu + join + info + grade_reward + promotion + scores + date + timer)


def _fes_difficulty(readings, image):
    title = labels(readings, (192, 76, 1112, 139), {
        "グレードフェスの難易度を選択してください": "请选择排位演出难度",
        "フェスリハーサルの難易度を選択してください": "请选择演出彩排难度",
    }, control="action")
    if not title:
        # The shadowed banner behind the prompt can merge into its OCR box.
        for box, word in readings:
            if not in_region(box, (192, 76, 1112, 139)):
                continue
            if word == "グレードフェスの難易度を選択してくださいス強化中!":
                title = [Label((228, 84, 824, 52), "请选择排位演出难度", control="action")]
            elif word == "フェスリハーサルの難易度を選択してください化中!":
                title = [Label((211, 84, 858, 52), "请选择演出彩排难度", control="action")]
    use = _numbers(readings, (790, 558, 1262, 640), RIGHTS_USE, r"消耗\1个演出参加权", align="center")
    if not title or not use:
        return "", []
    captions = labels(readings, (65, 391, 1208, 504), {
        "獲得マニー": "金币", "獲得マニ": "金币", "目標スコア": "目标分数", "獲得スコア": "得分",
    })
    captions += _numbers(readings, (69, 391, 1208, 465), r"推奨ランク([A-GS]+)", r"推荐\1")
    fields = labels(readings, (67, 192, 1216, 256), {
        "獲得マニー": "获得金币", "獲得マニ": "获得金币",
    }, control="action")
    fields.extend(Label(caption.box, caption.text, control="action") for caption in captions)
    options = labels(readings, (799, 518, 1266, 706), {
        "まとめて消費した数に応じて獲得マニーUP!!": "批量消耗越多，获得的金币越多！",
        "まとめて消費": "批量消耗",
    }, control="action")
    maximum = _numbers(readings, (913, 632, 1064, 678), r"最大(\d{1,2})まで", r"最多\1个", control="action")
    return "fes_difficulty", title + use + fields + options + maximum


def _fes_participation(readings, image):
    title = _numbers(readings, HEADER, r"参加ユニット\((Easy|Normal|Hard)\)", r"参赛编队（\1）")
    start = labels(readings, (1084, 610, 1267, 690), {"ライブ開始": "开始演出"}, control="action")
    summary = labels(readings, (258, 378, 489, 438), {"フェスユニット編成": "演出编队"}, control="action")
    if not title or not start or not summary:
        return "", []
    fields = labels(readings, (508, 22, 1189, 509), {
        "審査員別": "按评审", "審査員詳細": "评审详情", "行動評価": "行动评价", "メンタル低": "精神低",
        "スキル": "技能",
    }, control="action")
    warning = labels(readings, (594, 616, 1094, 699), {
        "テンション決定後は前の画面には戻れません": "确认状态后无法返回上一页",
    }, "left")
    use = _numbers(readings, (596, 648, 1017, 699), RIGHTS_USE, r"消耗\1个演出参加权")
    roles = labels(readings, (100, 426, 552, 480), {
        "Vocal担当": "歌唱担当", "Dance担当": "舞蹈担当", "Visual担当": "形象担当",
    }, control="action")
    return "fes_participation", title + start + summary + fields + warning + use + roles


def _fes_live(readings, image):
    trends = labels(readings, (1, 0, 86, 421), {"流行": "趋势"}, control="action")
    redraw = labels(readings, (990, 28, 1090, 75), {"再抽選": "重抽"}, control="action")
    history = labels(readings, (1, 657, 82, 720), {"履歴": "记录", "履歷": "记录"}, control="action")
    if len(trends) < 2 or not redraw or not history:
        return "", []
    roles = labels(readings, (329, 685, 991, 720), {
        "Vocal担当": "歌唱担当", "Dance担当": "舞蹈担当", "Visual担当": "形象担当",
    }, control="action")
    return "fes_live", trends + redraw + history + roles


def _fes_report(readings, image):
    title = labels(readings, (390, 6, 896, 89), {"LIVEREPORT": "演出报告"}, control="action")
    okay = labels(readings, (1115, 618, 1237, 710), {"OK": "确定"}, control="action")
    if not title:
        return "", []
    overlay = labels(readings, (368, 405, 930, 519), {"グレードランキング": "段位排行"}, control="action")
    if overlay:
        return "fes_report_ranking_notice", overlay + labels(readings, (56, 526, 558, 629), {
            "ランキング範囲外": "未进入排行榜",
        }, control="action")
    if not okay:
        return "", []
    ranking_fields = labels(readings, (884, 192, 1195, 558), {
        "スコア詳細": "分数详情", "ユニット詳細": "编队详情",
    }, control="action")
    if len(ranking_fields) >= 4:
        return "fes_ranking", title + okay + ranking_fields
    placement = labels(readings, (77, 126, 189, 258), {"順位": "名次"}, "left")
    if not placement:
        return "", []
    named = labels(readings, (75, 83, 404, 203), {"フェスリハーサル": "演出彩排"}, "left")
    named += _numbers(readings, (75, 83, 405, 142), r"LV(\d{1,2})グレードフェス", r"Lv.\1 排位演出")
    summary = labels(readings, (78, 162, 283, 697), {
        "獲得スター": "获得星星", "獲得ス夕ー": "获得星星", "行動評価": "行动评价",
        "ボーナス": "加成", "使用率ボーナス": "使用率加成", "難易度": "难度",
        "獲得マニー": "获得金币", "所持マニー": "当前金币", "今期の記録": "本期记录",
        "自己ベスト": "个人最佳", "昇格ライン": "晋级线",
    }, "left")
    buttons = labels(readings, (407, 469, 990, 674), {
        "スコア詳細": "分数详情", "ミッション報酬獲得": "获得任务奖励",
    }, control="action")
    return "fes_report", title + okay + placement + named + summary + buttons


def labelled_fes_scene(readings, image):
    for classify in (_match_help, _match_skip, _match_description, _match_stages, _match_info, _match_main,
                     _match_result, _match_live, _fes_difficulty, _fes_participation, _fes_unit,
                     _fes_lobby, _fes_report, _fes_live):
        scene, translated = classify(readings, image)
        if scene:
            return scene, translated
    return "", []
