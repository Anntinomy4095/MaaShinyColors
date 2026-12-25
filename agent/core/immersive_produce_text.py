"""Fixed labels on Produce, idol management and know-how screens."""

import re

from agent.core.immersive_ui_labels import Label, in_region, joined_label, labels


HEADER = (37, 8, 395, 71)
SORT_LABELS = {
    "情報切替": "切换信息", "デフォルト(W.I.N.G.用)": "默认（W.I.N.G.用）",
    "並び替え": "排序", "デフォルト": "默认", "ノウハウ数順": "技能数顺序",
    "ノウハウ評価値順": "评价值顺序", "Vocal上昇値順": "歌唱增量",
    "Vocal上昇值順": "歌唱增量", "Dance上昇値順": "舞蹈增量", "Dance上昇值順": "舞蹈增量",
    "Visual上昇値順": "表现增量", "Visual上昇值順": "表现增量", "メンタル上昇値順": "精神增量",
    "獲得順": "获得顺序", "加入順": "加入顺序", "Lv順": "等级顺序", "レアリティ順": "稀有度顺序",
    "降順": "降序", "▼降順": "▼降序", "昇順": "升序", "▲昇順": "▲升序",
}
FIND_LABELS = {
    "絞り込み": "筛选", "キャンセル": "取消", "リセット": "重置", "決定": "确定", "確定": "确定",
    "閉じる": "关闭", "すべて": "全部", "詳細検索": "高级搜索", "検索": "搜索",
}
IDOLETTE = {
    "プロデュース": "育成", "アイル": "偶像", "アイドル": "偶像", "フェス": "Fes", "サポート": "支援",
    "プロデュースアイドル": "育成偶像", "サポートアイドル": "支援偶像", "控室": "休息室",
    "ノウハウブック": "技能书",
}
PORTAL_MENU = {
    "ユニット編成": "队伍编成", "トレーニング": "训练", "特訓": "特训", "Xモリ-プス": "记忆解放",
    "メモリー解放": "记忆解放", "Exスキル": "EX技能", "EXスキル": "EX技能",
    "アイドルロード": "偶像之路", "アイドルー覧": "偶像一览", "アイドル一覧": "偶像一览",
}
PORTAL_DESCRIPTIONS = {
    "プロデュースの為の": "为育成准备", "ユニット編成ができます": "可编成队伍",
    "サポートアイドルの": "可提升支援偶像的", "レベルをあげられます": "等级",
    "アイドルの隠れた魅力を": "可发掘偶像", "引き出します": "隐藏的魅力",
    "アイドルの秘めた能力を": "可激发偶像", "発現させます": "隐藏的能力",
    "アイドルごとに": "可为每位偶像", "Exスキルを設定できます": "设置EX技能",
    "アイドルの秘められた": "可解锁偶像", "ポテンシャルを解放します": "隐藏的潜能",
    "所属しているアイドルの": "可查看已拥有的", "一覧が確認できます": "偶像列表",
}
GRID_BUTTONS = {
    "所持枠解放": "扩充持有栏", "所持数": "持有数量", "保護": "保护", "保護解除": "解除保护",
    "保證": "保护", "売却": "出售", "壳却": "出售", "ノウハウ発現": "激发技能", "プリセット": "预设",
    "一括保護": "批量保护", "一括移籍": "批量转籍", "一括解除": "批量解除", "フォイルブック": "闪卡图鉴",
    "売却する": "出售", "ノウハウ数": "技能数", "売却後マニー": "出售后金币",
    "選択ノウハウブック数": "已选技能书数", "退択ノウハウブック数": "已选技能书数", "クリア": "清空",
}
KNOWHOW_GROUPS = {
    "サポートスキル": "支援技能", "スキル1": "技能1", "スキル2": "技能2", "スキル3": "技能3",
    "未習得のサポートスキルも含む": "包含尚未习得的支援技能", "未解放のライブスキルも含む": "包含尚未解锁的演出技能",
    "●サポートスキルとは": "●支援技能说明", "●ライブスキルとは": "●演出技能说明",
    "チェックした条件をすベて満たすライブスキルが絞り込まれます": "仅显示满足全部所选条件的演出技能",
    "条件をひとつでも満たしているサポートスキルが絞り込まれます": "显示满足任一所选条件的支援技能",
    "ノウハウ": "技能", "ノウハウとは": "技能说明", "ノウハウレベル": "技能等级",
    "チェックした条件をすベて満たすノウハウが絞り込まれます": "仅显示满足全部所选条件的技能",
    "チェックしたレペルのノウハウを指定した個数持つノウハウブックが絞り込まれます": "仅显示拥有指定数量和等级技能的技能书",
    "条件を満たしているノウハウを持つノウハウブックが絞り込まれます": "仅显示含有符合条件技能的技能书",
    "ノウハウブックー覧の詳細から好きなマークを設定できます": "可在技能书详情中设置标记",
    "★ノウハウブックマーク": "★技能书标记", "トノウハウブックマーク": "技能书标记",
    "未設定": "未设置", "すべて": "全部", "その他": "其他", "詳細検索": "高级搜索", "+アイドル": "+偶像",
    "ステータス": "属性", "アビリティ": "能力", "パッシブスキル": "被动技能", "ライブスキル": "演出技能",
    "VocalUP": "歌唱提升", "DanceUP": "舞蹈提升", "VisualUP": "表现提升", "メンタルUP": "精神提升",
    "親愛度UP": "亲密度提升", "テンションUP": "情绪提升", "メンタル上限UP": "精神上限提升",
    "メンタルダメージカット": "减少精神伤害", "ポジションボーナス": "位置加成", "全能力ボーナス": "全属性加成",
    "審査員の興味UP": "评委兴趣提升", "注目度DOWN": "关注度下降", "注目度UP": "关注度提升",
    "除去": "移除", "メンタル回復量": "精神恢复量", "体力消費軽減": "降低体力消耗", "メンタル上限": "精神上限",
    "Dance上限": "舞蹈上限", "Visual上限": "表现上限", "Vocal上限": "歌唱上限",
    "育成プロデュースシナリオ": "育成剧本", "特化プロデュース": "特化育成", "アイドル": "偶像",
    "思い出ゲージ上昇": "回忆槽提升", "アピール値UP": "表现力提升", "アピール值UP": "表现力提升",
    "カテゴリー": "分类", "ポジション": "位置", "スキル": "技能", "はずす": "移除",
    "ノウハウ1": "技能1", "ノウハウ2": "技能2", "ノウハウ3": "技能3",
    "該当するノウハウブック": "符合条件的技能书", "Vocalボーナス": "歌唱加成",
    "Danceボーナス": "舞蹈加成", "Visualボーナス": "表现加成", "メンタルボーナス": "精神加成",
    "Vocal上限UP": "歌唱上限提升", "Dance上限UP": "舞蹈上限提升", "Visual上限UP": "表现上限提升",
    "思い出(ノウハウ)+": "回忆（技能）+",
}


def _split_title(readings, full, fragment, zh):
    result = labels(readings, HEADER, {full: zh, full.replace("一覧", "ー覧"): zh, full.replace("一覧", "-覧"): zh}, "left")
    if result:
        return result
    first = [box for box, word in readings if word in fragment and in_region(box, HEADER)]
    suffix = [box for box, word in readings if word == "覧" and in_region(box, HEADER)]
    if len(first) != 1 or len(suffix) != 1:
        return []
    a, b = first[0], suffix[0]
    if abs(a[1] - b[1]) > 12 or not a[0] < b[0] <= a[0] + a[2] + 35:
        return []
    combined = joined_label((a, b), zh, "")
    return [Label(combined.box, zh, "left")]


def _idol_screen(readings):
    detail = labels(readings, HEADER, {"フェスアイドル詳細": "Fes偶像详情"}, "left")
    if detail:
        tabs = labels(readings, (641, 74, 1274, 149), {
            "習得済みスキル": "已学技能", "思い出アピール": "回忆表现", "適性": "适性", "プロデュースデッキ": "育成阵容",
        }, control="action")
        if len(tabs) >= 2:
            skills = labels(readings, (637, 145, 1261, 612), {
                "ライブスキル": "演出技能", "ボーカルアピール": "歌唱表现", "ダンスアピール": "舞蹈表现",
                "ビジュアルアピール": "形象表现", "メンタルキュアI": "精神恢复 I",
            }, "left")
            for attribute, zh in (("Vocal", "歌唱"), ("Dance", "舞蹈"), ("Visua[l|]", "形象")):
                skills += _number_labels(readings, (637, 145, 1261, 612), attribute + r"(\d+(?:\.\d+)?)倍アピール", zh + "{}倍表现")
            fans = _number_labels(readings, (64, 613, 655, 705), r"【([^】]+)】累計ファン人数", "【{}】累计粉丝数")
            actions = labels(readings, (850, 613, 1254, 698), {"キーワード": "关键词", "OK": "确定"}, control="action")
            return "idol_fes_detail", detail + tabs + skills + fans + actions
    title = labels(readings, HEADER, {"アイドル": "偶像"}, "left")
    menu = labels(readings, (96, 258, 1180, 502), PORTAL_MENU, control="action")
    if title and len(menu) >= 3:
        tips = labels(readings, (105, 633, 1034, 705), {
            "はづき": "叶月", "みんながプロデューサーさんを待っていますよ~": "大家都在等你呢，制作人～",
        }, "left")
        bonus = labels(readings, (387, 70, 657, 148), {"超成功発生中": "超成功进行中"}, control="action")
        return "idol_portal", title + menu + tips + bonus + labels(readings, (96, 326, 1200, 596), PORTAL_DESCRIPTIONS)

    grid = _split_title(readings, "アイドル一覧", {"アイドル-", "アイドルー", "アイドル一"}, "偶像一览")
    tools = labels(readings, (255, 83, 1252, 150), {**GRID_BUTTONS, **SORT_LABELS, **FIND_LABELS}, control="action")
    if grid and len(tools) >= 2:
        side = labels(readings, (18, 90, 193, 566), IDOLETTE, control="sidebar")
        top = labels(readings, (814, 11, 1220, 66), GRID_BUTTONS, control="action")
        bottom = labels(readings, (1036, 630, 1257, 707), GRID_BUTTONS, control="action")
        return "idol_list", grid + side + top + tools + bottom
    return "", []


def _knowhow_screen(readings):
    shelf = _split_title(readings, "ノウハウブック一覧", {"ノウハウブックー", "ノウハウブック-"}, "技能书一览")
    grid_tools = labels(readings, (555, 81, 1245, 148), {**GRID_BUTTONS, **SORT_LABELS, **FIND_LABELS}, control="action")
    chooser = labels(readings, (398, 50, 895, 110), {"絞り込みノウハウ選択": "选择用于筛选的技能"}, "left")
    if chooser and labels(readings, (455, 557, 790, 625), {"キャンセル": "取消", "決定": "确定"}):
        body = labels(readings, (167, 130, 1121, 531), {**FIND_LABELS, **KNOWHOW_GROUPS}, control="action")
        return "knowhow_filter_pick", chooser + body + labels(readings, (455, 557, 790, 625), FIND_LABELS, control="action")
    filter_title = labels(readings, (185, 32, 408, 78), {"絞り込み": "筛选"}, "left")
    filter_hint = labels(readings, (803, 35, 1100, 81), {"該当するノウハウブック": "符合条件的技能书", "該当するアイドル": "符合条件的偶像"}, "left")
    filter_buttons = labels(readings, (365, 568, 905, 664), FIND_LABELS, control="action")
    if filter_title and filter_hint and len(filter_buttons) >= 2:
        filter_fields = labels(readings, (158, 94, 1127, 558), KNOWHOW_GROUPS, "left")
        filter_fields += _number_labels(readings, (170, 94, 1100, 558), r"(\d+~\d+)個", "{}个")
        filter_fields += _number_labels(readings, (170, 94, 1100, 558), r"(\d+)個以上", "{}个以上")
        scene = "idol_filter" if filter_hint[0].text == "符合条件的偶像" else "knowhow_filter"
        return scene, filter_title + filter_hint + filter_buttons + filter_fields
    mark = labels(readings, (267, 28, 651, 82), {"ノウハウブックマーク": "技能书标记"}, "left")
    mark_buttons = labels(readings, (460, 598, 817, 685), FIND_LABELS, control="action")
    if mark and len(mark_buttons) >= 2:
        return "knowhow_mark", mark + mark_buttons + labels(readings, (250, 94, 1000, 591), KNOWHOW_GROUPS)
    if shelf and len(grid_tools) >= 2:
        sort_title = labels(readings, (393, 103, 643, 175), {"並び替え": "排序"}, "left")
        sort_ok = labels(readings, (537, 490, 727, 559), {"決定": "确定"}, control="action")
        if sort_title and sort_ok:
            return "knowhow_sort", sort_title + sort_ok + labels(readings, (366, 204, 918, 481), SORT_LABELS, control="action")
        top = labels(readings, (508, 11, 1225, 69), GRID_BUTTONS, control="action")
        body = labels(readings, (20, 210, 514, 601), {"ノウハウブックを選択してください": "请选择技能书", "ノウハウ": "技能", **KNOWHOW_GROUPS, **GRID_BUTTONS}, "left")
        bottom = labels(readings, (132, 585, 1259, 700), GRID_BUTTONS, control="action")
        return "knowhow_shelf", shelf + top + grid_tools + body + _stat_effects(readings, (15, 243, 445, 581)) + bottom
    return "", []


PRODUCE_HEADINGS = {
    "ノゥハウブック選択": "选择技能书",
    "プロデュース選択": "选择育成", "ユニット編成": "队伍编成", "アイテム選択": "选择道具",
    "ノウハウブック選択": "选择技能书", "ノウハウブック選択アイテム選択": "选择技能书　选择道具",
    "プロデュースアイテム準備": "准备育成道具", "ノウハウブック設定履歴": "技能书设置记录",
}
PRODUCE_ACTIONS = {
    "設定履歷": "设置记录",
    **FIND_LABELS, "次へ": "下一步", "設定履歴": "设置记录", "ノウハウ一覧": "技能一览",
    "ノウハウー覧": "技能一览", "おまかせ編成": "自动编成", "情報切替": "切换信息",
    "別ユニットからコピー": "复制其他队伍", "別ユニットからコピ": "复制其他队伍",
    "編集": "编辑", "呼び出し": "载入", "成長詳細": "成长详情", "プロデュース攻略法": "育成攻略",
    "●プロデュース攻略法": "育成攻略", "攻略動画1(外部サイト)": "攻略视频1（外部网站）",
    "設定する": "应用设置", "プロデュース開始": "开始育成", "スキップ": "跳过",
}
PRODUCE_SCENARIOS = {
    "プロデュースの種類": "育成类型", "育成プロデュース": "常规育成", "特化プロデュース": "特化育成",
    "オートプロデュースはミドルのみとなります": "自动育成仅支持中级难度",
    "ビギナー": "初级", "ミドル": "中级", "マミドル": "中级", "マスター": "大师",
    "ファン感謝祭": "粉丝感谢祭", "ファノ感謝祭": "粉丝感谢祭", "W.I.N.G.編": "W.I.N.G.篇",
    "S.T.E.P.編": "S.T.E.P.篇", 'say"Halo"編': 'say "Halo"篇',
    "アビリティ一覧": "能力一览", "楽曲情報": "歌曲信息", "信頼度UP中!": "信赖度提升中！",
    "Exスキル獲得率UP中!": "EX技能获得率提升中！",
}
SCENARIO_HELP = {
    "ユニットを越えて協カしながらアイドルの新たなポテンシャルを引き": "跨队协作，发掘偶像的新潜能。",
    "出しましょう!アドバイスをもらい新たなチームとの合同練習で能力": "听取建议，与新队伍联合训练提升能力，",
    "を高め、目指せファイナルライブ成功!": "争取在最终演出中取得成功！",
    "ユニットを越えて協カしながらアイドルの新たなポテン": "跨队协作，发掘偶像的新潜能。",
    "シャルを引き出しましょう!アドバイスをもらい新たな": "听取建议，与新队伍",
    "チームとの合同練習で能力を高め、目指せファイナルラ": "联合训练提升能力，",
    "イブ成功!": "争取最终演出成功！",
    "レッスンやお仕事、オーディションを通してアイドルを": "通过课程、工作和试镜育成偶像。",
    "プロデュースできます。ファンを集めて各シーズン目標": "积累粉丝以实现各赛季目标，",
    "を達成し、W.I.N.G.優勝を目指しましょう!": "争取赢得 W.I.N.G. 冠军！",
}
BOOK_WIZARD = {
    "ノウハウブックを1つ選択してください": "请选择1本技能书", "ProduceIdol": "育成偶像",
    "記載されたノウハウはシーズン1の終了時にすベて継承されます": "第1季结束时将继承书中所有技能",
    'ノウハウブックの持ち込み、ノウハウの継承はS.T.E.P.編およびsay"Halo"編でのみ可能です': '仅 S.T.E.P. 篇和 say "Halo" 篇可携带技能书并继承技能',
    "プリセット": "预设", "プリセット未設定": "预设未设置", "ノウハウブックを3つ選択してください": "请选择3本技能书",
    "「プロデュースアイドル」および「サポートアイドル」と": "育成偶像和支援偶像",
    "同じアイドルのノウハウブックは選択できません": "不可使用同一偶像的技能书",
    "ノウハウブックを選択すると": "选择技能书后", "詳細が確認できます": "即可查看详情",
    "ノウハウブックについて": "关于技能书", "ノウハウブックを集めよう!": "来收集技能书吧！",
    "すベてのプロデュースシナリオで獲得可能!": "所有育成剧本均可获得！",
    "ノウハウブックは、すベてのプロデュースシナリオで獲得できる": "技能书可从所有育成剧本获得，",
    "アイドルの『ノウハウ』が詰まったアイテムです": "其中记录着偶像的技能经验。",
}
UNIT_FIELDS = {
    "ゲスト": "嘉宾", "変更スキルあり": "有技能变更", "サポートスキル": "支援技能",
    "Exスキル": "EX技能", "スキルパネル": "技能面板", "おまかせ編成": "自动编成", "情報切替": "切换信息",
}
ITEM_WIZARD = {
    "スタミナ消費倍率": "体力消耗倍率", "アイテムを2つまで持っていくことができます": "最多可携带2件道具。",
    "スタミナ消費倍率を上げると獲得できる報酬がアップしますよ~": "提高体力消耗倍率可增加奖励。",
    "お気に入り": "收藏", "アイテムを": "尚未", "選択していません": "选择道具", "アイテムを選択していません": "尚未选择道具",
    "制限中": "受限", "制限": "限制", "283パスで": "使用283通行证", "解放できます": "即可解锁",
    "アイテムを2つまで持っていくことができますよ〜": "最多可携带2件道具。",
    "お気に入りのアイテムには、☆マークをつけておくと便利ですよ": "用☆可标记收藏的道具。",
}
AUTO_SCHEDULE = {
    "未設定": "未设置", "設定": "设置", "編集": "编辑", "クリア": "清空", "育成方針": "育成方针",
    "プロデュース回数": "育成次数", "所要時間": "所需时间", "必要スタミナ": "所需体力", "上限回数": "次数上限",
    "ループする": "循环", "決定": "确定",
}


def _number_labels(readings, region, pattern, text, control=""):
    return [Label(box, text.format(*match.groups()), control=control)
            for box, word in readings if in_region(box, region) and (match := re.fullmatch(pattern, word))]


def _stat_effects(readings, region):
    result = _number_labels(readings, region, r"思い出ゲージの増加量を\+(\d+)%", "回忆槽增长量 +{}%")
    for box, word in readings:
        if not in_region(box, region):
            continue
        match = re.fullmatch(r"(Vocal|Dance|Visual|メンタル)((?:の)?上限[値值]?)?(\+{1,3}\d*)", word)
        if match:
            stat = {"Vocal": "歌唱", "Dance": "舞蹈", "Visual": "表现", "メンタル": "精神"}[match[1]]
            result.append(Label(box, stat + ("上限" if match[2] else "") + match[3], "left"))
    return result


def _produce_progress(readings):
    team = labels(readings, HEADER, {"チーム情報": "队伍信息", "チーム編集": "编辑队伍"}, "left")
    if team:
        leave = labels(readings, (373, 150, 813, 232), {"チーム離脱確認": "确认离队"}, "left")
        if leave:
            prompt = _number_labels(readings, (375, 247, 920, 338), r"([^?]{2,10})をチームから離脱させますか\?", "要让{}离队吗？")
            warning = labels(readings, (370, 325, 928, 434), {
                "離脱させたアイドルは": "离队的偶像", "の離脱させたアイドルは": "离队的偶像",
                "本プロデュース中に再度勧誘することができません": "在本次育成中无法再次招募",
            })
            buttons = labels(readings, (415, 450, 876, 520), {"キャンセル": "取消", "離脱させる": "让其离队"}, control="action")
            return "produce_team_leave", leave + prompt + warning + buttons
        roles = labels(readings, (83, 540, 1260, 624), {
            "Leader": "队长", "Vocal担当": "歌唱担当", "Dance担当": "舞蹈担当", "Visual担当": "表现担当", "Center": "中心位",
        }, control="action")
        if len(roles) >= 3:
            fields = labels(readings, (15, 72, 1260, 698), {
                "チーム名": "队名", "チーム知名度:": "队伍知名度", "チーム完成度:": "队伍完成度", "チーム詳細": "队伍详情",
                "チームメンバーの離脱やポジションの入れ替えができます": "可移除队员或调整站位",
                "つかんで入れ替え": "拖动交换位置", "ProduceIdol": "育成偶像", "離脱させる": "让其离队",
                "衣装変更": "换装", "衣装变更": "换装", "チーム編集": "编辑队伍", "チーム": "队伍", "効果": "效果", "補正": "修正",
            })
            return "produce_team_info" if team[0].text == "队伍信息" else "produce_team_edit", team + roles + fields
    growth = labels(readings, HEADER, {"成長": "成长"}, "left")
    if growth:
        confirm = labels(readings, (370, 200, 603, 288), {"確認": "确认"}, "left")
        if confirm:
            body = labels(readings, (381, 276, 932, 400), {
                "まだ習得は確定していません": "尚未确认学习", "選択状態を解除して移動しますか?": "要取消选择并离开吗？",
            })
            buttons = labels(readings, (416, 402, 859, 465), {"キャンセル": "取消", "OK": "确定"}, control="action")
            return "produce_growth_exit", confirm + body + buttons
        tabs = labels(readings, (60, 81, 1207, 165), {**KNOWHOW_GROUPS, "クリア": "清空"}, control="action")
        if len(tabs) >= 3:
            actions = labels(readings, (875, 608, 1251, 705), {"振り返り": "回顾", "習得する": "学习"}, control="action")
            stats = _stat_effects(readings, (66, 167, 951, 617))
            counts = _number_labels(readings, (395, 170, 1106, 619), r"(\d+)回", "{}次")
            return "produce_growth", growth + tabs + actions + stats + counts
    hub = labels(readings, HEADER, {"プロデュース": "育成"}, "left")
    if hub:
        nav = labels(readings, (1108, 100, 1278, 337), {
            "諦める": "放弃", "ホームに戻る": "返回主页", "オプション": "设置", "オブション": "设置",
        }, control="action")
        if len(nav) >= 2:
            fields = labels(readings, (4, 76, 1114, 696), {
                "プロデュース目標アイドルを育てよう!": "育成目标　培养偶像！",
                "プロデュース目標合宿で能力を鍛えよう!": "育成目标　在集训中提升能力！",
                "合宿中!": "集训中！", "挑戦中": "挑战中", "ユニット確認": "查看队伍", "ユ二ット確認": "查看队伍",
                "衣装变更": "换装", "衣装変更": "换装", "アイテム": "道具", "アイテムT": "道具",
                "プロデュース": "育成", "SCHEDULE": "日程", "休む": "休息", "チーム情報": "队伍信息",
                "振り返り": "回顾", "成長": "成长", "9成長": "成长",
            }, control="action")
            status = labels(readings, (325, 5, 1103, 76), {**WING_SCHEDULE, "合宿": "集训"})
            season = _number_labels(readings, (315, 6, 464, 43), r"シ?ーズン(\d+)", "第{}季")
            return "produce_hub", hub + nav + fields + status + season
    return "", []


def _auto_screen(readings):
    title = labels(readings, HEADER, {"オートスケジュール": "自动育成日程"}, "left")
    menu = labels(readings, (149, 613, 1240, 685), AUTO_SCHEDULE, control="action")
    policy = labels(readings, (348, 58, 716, 126), {"育成方針選択": "选择育成方针"}, "left")
    if title and policy:
        buttons = labels(readings, (414, 511, 862, 642), PRODUCE_ACTIONS, control="action")
        if buttons:
            return "produce_auto_policy", policy + buttons
    if title and len(menu) >= 2:
        body = labels(readings, (260, 85, 1231, 596), AUTO_SCHEDULE, control="action")
        rows = _number_labels(readings, (25, 172, 126, 570), r"[オ才][ー一][ト卜](\d+)", "自动{}")
        duration = _number_labels(readings, (637, 642, 811, 688), r"(\d+)時間", "{}小时")
        return "produce_auto_schedule", title + body + menu + rows + duration
    return "", []


def _produce_setup(readings):
    header = labels(readings, HEADER, PRODUCE_HEADINGS, "left")
    side = labels(readings, (425, 9, 1273, 66), PRODUCE_HEADINGS, control="action")
    next_step = labels(readings, (1086, 609, 1248, 698), PRODUCE_ACTIONS, control="action")
    if header and header[0].text == "准备育成道具":
        confirm = labels(readings, (377, 141, 619, 220), {"使用確認": "确认使用"}, "left")
        if confirm:
            body = labels(readings, (350, 230, 939, 439), {
                "スタミナを消費してプロデュースを開始しますか?": "要消耗体力开始育成吗？",
                "スタミナ": "体力", "消費倍率": "消耗倍率",
            })
            buttons = labels(readings, (426, 448, 872, 538), {
                "キャンセル": "取消", "プロデュース": "育成", "開始": "开始", "プロデュース開始": "开始育成",
            }, control="action")
            return "produce_start_confirm", confirm + body + buttons
    if header and header[0].text == "选择技能书" and not side:
        tools = labels(readings, (524, 79, 1257, 161), {**SORT_LABELS, "選択数": "已选数量", "絞り込み": "筛选"}, control="action")
        if len(tools) >= 3 and next_step:
            actions = labels(readings, (665, 575, 1078, 687), {"プリセット": "预设", "保存": "保存", "クリア": "清空"}, control="action")
            fields = labels(readings, (23, 3, 635, 567), {"初期値": "初始值", "ノウハウブックを選択してください": "请选择技能书"})
            return "produce_book_picker", header + tools + fields + actions + next_step
    book_traits = labels(readings, (172, 19, 411, 87), {"ノウハウー覧": "技能一览", "ノウハウ一覧": "技能一览"}, "left")
    book_number = _number_labels(readings, (508, 82, 841, 152), r"ノウハウブック(\d+)", "技能书{}")
    traits_close = labels(readings, (555, 592, 732, 676), {"閉じる": "关闭"}, control="action")
    if book_traits and book_number and traits_close:
        region = (164, 151, 1160, 566)
        traits = labels(readings, region, {
            "ファンの声援": "粉丝声援", "今がキラキラ!": "闪耀此刻！", "思い出(ノウハウ)+": "回忆（技能）+",
            "オールラウンダー◎": "全能◎", "オールラウンダーO": "全能○", "スロースターター": "慢热型",
            "フェスユニット編成時、基礎ポジションボーナスを+": "编成演出队时，基础位置加成 +",
        }, "left")
        traits += _number_labels(readings, region, r"テンション\+([0-9]+)", "情绪 +{}")
        traits += _number_labels(readings, region, r"思い出ゲージの増加量を\+([0-9]+)%", "回忆槽增长量 +{}%")
        return "produce_book_traits", book_traits + book_number + traits + traits_close
    book_intro = labels(readings, (160, 67, 607, 134), BOOK_WIZARD, "left")
    close = labels(readings, (559, 552, 725, 667), {"閉じる": "关闭"}, control="action")
    if header and book_intro and close:
        text = labels(readings, (75, 141, 1190, 521), BOOK_WIZARD)
        return "produce_book_intro", book_intro + text + close
    if header and side:
        names = {label.text for label in header}
        if "选择技能书" in names:
            options = labels(readings, (513, 614, 1019, 678), PRODUCE_ACTIONS, control="action")
            if options:
                fields = labels(readings, (16, 75, 1198, 525), BOOK_WIZARD)
                slots = _number_labels(readings, (525, 190, 1180, 248), r"ロ?ノウハウブック(\d+)", "技能书{}")
                return "produce_book_setup", header + side + options + fields + slots + next_step
        if "准备育成道具" in names:
            tools = labels(readings, (20, 100, 1249, 162), {**ITEM_WIZARD, **SORT_LABELS, **FIND_LABELS}, control="action")
            if tools and next_step:
                body = labels(readings, (29, 129, 1219, 565), ITEM_WIZARD)
                bottom = labels(readings, (218, 608, 1020, 700), ITEM_WIZARD, "left")
                slots = _number_labels(readings, (460, 106, 598, 246), r"アイテム(\d+)", "道具{}")
                fields = {label.box: label for label in body + tools}
                return "produce_item_setup", header + side + list(fields.values()) + slots + bottom + next_step
        crew = labels(readings, (705, 142, 1250, 194), PRODUCE_ACTIONS, control="action")
        if len(crew) >= 2 and next_step:
            stats = labels(readings, (534, 198, 1228, 689), UNIT_FIELDS, control="action")
            units = _number_labels(readings, (12, 70, 1210, 192), r"ユニット(\d+)", "队伍{}", "action")
            roles = labels(readings, (22, 190, 865, 267), {"ProduceIdol": "育成偶像", "SupportIdol": "支援偶像"})
            return "produce_unit_setup", header + side + crew + stats + units + roles + next_step
        scenarios = labels(readings, (623, 76, 1242, 130), PRODUCE_SCENARIOS, control="action")
        if len(scenarios) >= 2 and next_step:
            fields = labels(readings, (150, 153, 1232, 480), PRODUCE_SCENARIOS, control="action")
            buttons = labels(readings, (142, 389, 1018, 688), PRODUCE_ACTIONS, control="action")
            left_body = labels(readings, (67, 475, 548, 596), SCENARIO_HELP, "left")
            right_body = labels(readings, (598, 315, 1242, 420), SCENARIO_HELP, "left")
            auto = labels(readings, (115, 619, 252, 685), {"オート": "自动", "プロデュース": "育成"}, control="action")
            return "produce_scenarios", header + side + scenarios + fields + buttons + left_body + right_body + auto + next_step
    if {label.text for label in header} == {"技能书设置记录"}:
        rows = labels(readings, (1001, 114, 1177, 682), PRODUCE_ACTIONS, control="action")
        if rows:
            return "produce_book_history", header + rows + labels(readings, (66, 16, 1136, 394), BOOK_WIZARD)
    return "", []


WING_SCHEDULE = {
    "チーム": "队伍", "合同練習": "联合练习", "チーム情報": "队伍信息", "成長": "成长", "オディション": "试镜",
    "オデイション": "试镜", "難易度": "难度", "雕易度": "难度", "成功率": "成功率", "有利ジャンル": "优势类型",
    "推奨能力值": "建议属性", "推奨能力値": "建议属性", "ライブ": "演出", "ビギナーズ!": "新手！",
    "ファン人数あと": "还需粉丝", "体力": "体力", "残り": "剩余", "週": "周", "テンション": "情绪",
    "トラブル率": "事故概率", "・レッスン": "课程", "レッスン": "课程", "お仕事": "工作",
    "オデシン": "试镜", "オーディション": "试镜", "特殊オーディション解放!": "特殊试镜已解锁！",
    "ボーカルレッスン": "歌唱课", "ダンスレッスン": "舞蹈课", "ビジュアルレッスン": "表现课",
    "ラジオの収録": "录制广播", "トークイベント": "谈话活动", "雑誌の撮影": "杂志拍摄",
    "サポート": "支援", "スキル": "技能", "振り返り": "回顾", "休む": "休息", "上限": "上限",
}


def _wing_screen(readings):
    heading = labels(readings, HEADER, {"スケジュール選択": "选择日程", "獲得報酬": "获得奖励"}, "left")
    if not heading:
        turn = labels(readings, (1, 0, 137, 58), {"TURN": "回合"}, control="action")
        trends = labels(readings, (3, 91, 75, 548), {"流行": "趋势"}, control="action")
        history = labels(readings, (3, 653, 84, 717), {"履歴": "记录", "履歷": "记录"}, control="action")
        speed = _number_labels(readings, (1083, 27, 1215, 80), r"(\d)倍速", "{}倍速", "action")
        if turn and trends and history and speed:
            mode = labels(readings, (998, 9, 1084, 77), {"Auto": "自动", "OFF": "关闭", "ON": "开启"}, control="action")
            rivals = _number_labels(readings, (1055, 76, 1219, 339), r"アイドル([A-C])", "偶像{}", "action")
            return "wing_live", turn + trends + history + speed + mode + rivals
        speaker = labels(readings, (257, 510, 398, 572), {"はづき": "叶月"}, control="action")
        notice = labels(readings, (239, 571, 980, 658), {
            "それから今週は......": "还有，这一周……",
            "もうひとつ、大事なお知らせがあるんです": "我还有一件重要的事要告诉你。",
        }, "left")
        following = labels(readings, (1099, 622, 1236, 701), {"次へ": "下一步"}, control="action")
        if speaker and notice and following:
            return "wing_hazuki_notice", speaker + notice + following
        return "", []
    if heading[0].text == "选择日程":
        status = labels(readings, (366, 8, 1102, 74), WING_SCHEDULE)
        if len(status) >= 2:
            times = _number_labels(readings, (315, 8, 443, 43), r"シーズン(\d+)", "第{}季", "action")
            work = labels(readings, (8, 80, 1263, 586), WING_SCHEDULE, control="action")
            work += _number_labels(readings, (12, 491, 356, 610), r"練習効率(\d+)%", "练习效率{}%")
            work += _number_labels(readings, (1141, 9, 1280, 88), r"あと(\d+)", "还差{}")
            next_step = labels(readings, (258, 488, 1253, 695), {**PRODUCE_ACTIONS, **WING_SCHEDULE}, control="action")
            unique = {label.box: label for label in work + next_step}
            return "wing_schedule", heading + status + times + list(unique.values())
    else:
        tabs = labels(readings, (25, 91, 202, 247), {"Exスキル": "EX技能", "ノウハウブック": "技能书"}, control="action")
        if len(tabs) == 2:
            body = labels(readings, (175, 103, 1228, 443), {
                "保護": "保护", "売却": "出售", "ノウハウブックを選択してください": "请选择技能书",
            }, control="action")
            advice = labels(readings, (748, 14, 1125, 73), {
                "スタミナが無い場合や、保議・売却を行う場合": "体力不足或者执行保护、出售时，",
                "再抽選できません": "不可重抽",
            }, "left")
            actions = labels(readings, (872, 603, 1253, 698), {"再抽選": "重抽", "OK": "确定"}, control="action")
            cost = _number_labels(readings, (874, 656, 1118, 708), r"消費スタミナ:(\d+)", "消耗体力：{}")
            stamina = labels(readings, (1107, 3, 1264, 59), {"スタミナ": "体力"})
            return "wing_rewards", heading + tabs + body + advice + actions + cost + stamina
    return "", []


def labelled_produce_scene(readings, image):
    """Return the confirmed scene and source-position labels, or no match."""
    for identify in (_auto_screen, _produce_progress, _produce_setup, _wing_screen, _knowhow_screen, _idol_screen):
        scene, result = identify(readings)
        if scene:
            return scene, result
    return "", []
