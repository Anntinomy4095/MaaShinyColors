"""Idol profiles, mini-games, P-Desk, Producer Level, P-Level Shop, and Beginner/WING/True End missions."""

import re

from agent.core.immersive_dictionary import ALL_IDOL_NAMES
from agent.core.immersive_missions import mission_text
from agent.core.immersive_ui_labels import Label, in_region, joined_label, labels


_PAGE_TITLE = (35, 10, 340, 68)
_COMMU_UNLOCK = re.compile(r"0?コミュニケーションレベル(\d{1,3})で解放")
_LEVEL_UNLOCK = re.compile(r"レベル(\d{1,3})で(?:解放)?")
_P_LEVEL = re.compile(r"Pレベル(\d{1,3})")
_EXPIRY = re.compile(r"(\d{4}/\d{1,2}/\d{1,2})\s*(\d{2}:\d{2})まで")
_PRICE_SALE = re.compile(r"([0-9,]+)で販売中!")
_IDOL_FURIGANA = re.compile(r"(.+?)\(([^()]+)\)")
_REWARD_READY = re.compile(r"報酬が(\d+)個受け取れます")

PROFILE_FIELDS = {
    "名前": "姓名", "ユニット": "组合", "年齢": "年龄", "誕生日": "生日",
    "星座": "星座", "身長": "身高", "体重": "体重", "スリーサイズ": "三围",
    "血液型": "血型", "利き手": "惯用手", "出身地": "出生地", "趣味": "兴趣", "特技": "特长",
}
PROFILE_TABS = {
    "プロフィール": "个人资料",
    "アイドルのひみつ": "偶像的秘密",
    "ユニットメンバーについて": "关于组合成员",
}
UNITS = {
    "イルミネーションスターズ": "illumination STARS",
    "アンティーカ": "L'Antica",
    "放課後クライマックスガールズ": "放课后Climax Girls",
    "アルストロメリア": "ALSTROEMERIA",
    "ストレイライト": "Straylight",
    "ノクチル": "noctchill",
    "シーズ": "SHHis",
    "コメティック": "CoMETIK",
}
ZODIAC = {
    "牡羊座": "白羊座", "牡牛座": "金牛座", "双子座": "双子座", "蟹座": "巨蟹座",
    "獅子座": "狮子座", "乙女座": "处女座", "天秤座": "天秤座", "蠍座": "天蝎座",
    "射手座": "射手座", "山羊座": "摩羯座", "水瓶座": "水瓶座", "魚座": "双鱼座",
}
HANDS_DOM = {"右": "右", "左": "左", "両": "双手"}
BIRTHPLACES = {
    "東京": "东京", "東京都": "东京", "神奈川": "神奈川", "神奈川県": "神奈川",
    "長崎": "长崎", "長崎県": "长崎", "高知": "高知", "高知県": "高知",
    "福島": "福岛", "福島県": "福岛", "青森": "青森", "青森県": "青森",
    "千葉": "千叶", "千葉県": "千叶", "鳥取": "鸟取", "鳥取県": "鸟取",
    "愛知": "爱知", "愛知県": "爱知", "富山": "富山", "富山県": "富山",
    "山口": "山口", "山口県": "山口", "茨城": "茨城", "茨城県": "茨城",
    "埼玉": "埼玉", "埼玉県": "埼玉", "北海道": "北海道",
    "岡山": "冈山", "岡山県": "冈山", "長野": "长野", "長野県": "长野",
    "マサチューセッツ": "马萨诸塞", "アメリカマサチューセッツ州": "美国马萨诸塞州",
}
# Complete 28-idol verified hobbies and specialties.
IDOL_PROFILE_VALUES = {
    # illumination STARS
    "お出かけ、公園で日向ぼっこ": "出门游玩、在公园晒太阳",
    "鳥に好かれる": "受小鸟喜爱",
    "音楽鑑賞、綺麗な景色を探すこと、占い": "欣赏音乐、寻找美景、占卜",
    "料理、スケジュール管理": "料理、日程管理",
    "人と話すこと、体を動かすこと": "与人聊天、运动",
    "スポーツ全般": "各类运动",
    # L'Antica
    "うちの手料理、何でも絶品たい!": "我做的家常菜样样绝品哦！",
    "そっくりな似顔絵ば描けるたい!": "能画出超像的肖像画哦！",
    "放浪、人をからかう": "四处闲逛、捉弄人",
    "自分で髪を切る": "自己剪头发",
    "色々な所に出かける": "去各种地方游玩",
    "自分を最大限カッコ良く見せる立ち振舞い": "将自己衬托得最帅气的举止",
    "アイドルライブ鑑賞、カメラ、ゲーム、アニメ、読書": "看偶像演唱会、摄影、游戏、动画、读书",
    "勉強、推しに一早く認知されること": "学习、最快被推记住",
    "かわいいもの全般の収集、手芸、献血": "收集各类可爱物品、手工、献血",
    "包帯を綺麗に巻く、足音を立てない、りんごの皮むき": "漂亮地缠绷带、走路无声、削苹果皮",
    # Houkago Climax Girls
    "日曜日朝の子供向け番組を見る事・グッズ集め": "看周日早晨儿童节目、收集周边",
    "日曜日朝の子供向け番組を見ること・グッズ集め": "看周日早晨儿童节目、收集周边",
    "日曜日朝の子供向け番組を見る事、グッズ集め": "看周日早晨儿童节目、收集周边",
    "好きな番組の決め台詞を数多く覚えていること": "记住很多喜欢节目的招牌台词",
    "スイーツ店巡り": "甜品店巡游",
    "たくさん食べられること": "很能吃",
    "洋楽とゲーム": "欧美音乐与游戏",
    "スポーツ全般・(中2までは)バスケ": "各类运动、（初二前）篮球",
    "スポーツ全般、(中2までは)バスケ": "各类运动、（初二前）篮球",
    "少女漫画・芸道全般": "少女漫画、各类艺道",
    "少女漫画、芸道全般": "少女漫画、各类艺道",
    "折り紙・百人一首": "折纸、百人一首",
    "折り紙、百人一首": "折纸、百人一首",
    "トレーニング、ストレッチ": "健身训练、拉伸",
    "トータルコーディネート": "整体穿搭造型",
    # ALSTROEMERIA
    "ショッピング、ネイル、自撮り": "购物、美甲、自拍",
    "早起き、倹約": "早起、节俭",
    "お昼寝、ネットサーフィン、アニメ、ゲーム": "午睡、上网冲浪、动画、游戏",
    "特に無い": "没有特别的",
    "雑貨作り": "制作杂货",
    "裁縫、道案内": "缝纫、指路",
    # Straylight
    "人間観察、話しかけること": "观察人类、找人搭话",
    "記憶力がいい": "记忆力好",
    "お友達とおしゃべり♪": "和朋友聊天♪",
    "みんなと仲良くなること♪": "和大家打成一片♪",
    "友達と遊ぶ、最近の曲を聞く": "和朋友玩、听最近的新歌",
    "何時間でも電話できること": "能打好几个小时电话",
    # noctchill
    "映画やドラマを見ること": "看电影和电视剧",
    "人の顔を覚えること": "记住别人的脸",
    "別にないです": "没什么特别的",
    "ゲーム、読書": "游戏、读书",
    "読書": "读书",
    "勉強": "学习",
    "なんでもそれなりに好き~": "什么都还算喜欢~",
    "なんでもそれなりにできる~": "什么都还算擅长~",
    # SHHis
    "音楽鑑賞": "欣赏音乐",
    "家事": "家务",
    "作詞作曲": "作词作曲",
    "ダンスの振り付け": "舞蹈编舞",
    # CoMETIK
    "ナシ": "无",
    "散歩": "散步",
    "おいしそうに食べること": "吃得很香的样子",
    "街歩き、整理整頓": "逛街、整理收纳",
    "イラストを描くこと": "画插画",
}
PROFILE_QA_HEADERS = {
    "アイドルになったきっかけ": "成为偶像的契机",
    "チャームポイント": "魅力点",
    "家族": "家庭成员",
    "家族のこと": "关于家人",
    "好きな食べ物": "喜欢的食物",
    "苦手な食べ物": "不喜欢的食物",
    "アイドルになって驚いたこと": "成为偶像后惊讶的事",
    "居住形態": "居住方式",
    "マイルール": "个人原则",
    "座右の銘": "座右铭",
    "ライブ前にしていること": "演出前会做的事",
    "好きな動物": "喜欢的动物",
    "苦手な動物": "不喜欢的动物",
    "日課": "日常习惯",
    "最初の印象": "最初印象",
    "癖": "小习惯",
    "好きな季節": "喜欢的季节",
    "苦手な季節": "不喜欢的季节",
    "昔の将来の夢": "小时候的梦想",
    "チャームポイントは?": "魅力点是什么？",
    "生まれ変わるなら何になりたい?": "转世想成为什么？",
    "起床時間": "起床时间",
    "就寝時間": "就寝时间",
    "好きな服": "喜欢的服装",
    "動物に例えると?": "比作动物的话？",
    "好きな入浴剤": "喜欢的入浴剂",
    "休日の過ごし方": "假日度过方式",
    "好きな物語のジャンル": "喜欢的故事类型",
    "おすすめスポット": "推荐去处",
    "アイドルとしての魅力は?": "作为偶像的魅力？",
    "苦手なこと": "不擅长的事",
    "一度は行ってみたい場所": "想去一次的地方",
    "一度はやってみたいこと": "想试一次的事",
    "好きな音楽": "喜欢的音乐",
    "一緒に遊ぶ時の定番": "一起玩时的固定节目",
    "得意なスポーツ": "擅长的运动",
    "習いごとの経験": "才艺学习经历",
    "落ち込んだ時にすること": "低落时会做的事",
    "絶対に失くしたら困るもの": "绝对不能弄丢的东西",
    "個人的パワースポット": "个人能量圣地",
    "緒に遊ぶ時の定番": "一起玩时的固定节目",
}
PROFILE_ANSWERS = {
    # Captured answers (expanded after OCR cache inspection)
    "スカウト": "星探发掘",
    "ほんわかしているところ": "温吞柔和的性格",
    "父、母": "父亲、母亲",
    "両親共にほんわかしている": "父母都很温和",
    "サンドイッチ、フルーツ全般": "三明治、各种水果",
    "辛いもの、苦いもの": "辣的东西、苦的东西",
    "応援してくれる存在がいること": "有支持着自己的人存在",
    "実家": "家里",
}


def _norm_val(word: str) -> str:
    return word.lstrip(":：").replace("～", "~").replace("！", "!").strip()


def _profile_value(word: str) -> str | None:
    prefix = ":" if word.startswith((":", "：")) else ""
    body = _norm_val(word)
    if body in UNITS:
        return prefix + UNITS[body]
    if body in ZODIAC:
        return prefix + ZODIAC[body]
    if body in BIRTHPLACES:
        return prefix + BIRTHPLACES[body]
    if body in HANDS_DOM and prefix:
        return prefix + HANDS_DOM[body]
    if body in IDOL_PROFILE_VALUES:
        return prefix + IDOL_PROFILE_VALUES[body]
    if body in PROFILE_ANSWERS:
        return prefix + PROFILE_ANSWERS[body]
    if m := re.fullmatch(r"([AB]|AB|O)型", body):
        return f"{prefix}{m[1]}型" if prefix else None
    if m := _IDOL_FURIGANA.fullmatch(body):
        if zh := ALL_IDOL_NAMES.get(m[1]):
            return zh
    if m := _COMMU_UNLOCK.fullmatch(body):
        return f"交流等级{m[1]}解锁"
    return None


def _idol_profile(readings):
    title = labels(readings, (35, 10, 260, 66), {"プロフィール": "个人资料"}, "left", "action")
    tabs = labels(readings, (390, 115, 860, 170), PROFILE_TABS, control="item_title")
    if not (title and tabs):
        return "", []
    out = list(title) + tabs
    out += labels(readings, (20, 495, 290, 560), {"コミュニケーションレベル": "交流等级"}, control="pill")
    for b, t in readings:
        if not in_region(b, (365, 165, 1255, 680)):
            continue
        if t in PROFILE_FIELDS:
            out.append(Label(b, PROFILE_FIELDS[t], "left", "item_title"))
        elif t in PROFILE_QA_HEADERS:
            out.append(Label(b, PROFILE_QA_HEADERS[t], "left", "item_title"))
        elif t in ALL_IDOL_NAMES:
            zh = ALL_IDOL_NAMES[t]
            if zh != t:
                out.append(Label(b, zh, "left", "item_title"))
        elif (zh := _profile_value(t)) and zh != t:
            out.append(Label(b, zh, "left", "help_line" if len(t) > 12 else "item_title"))
    return "idol_profile", out


def _minigame(readings):
    title = labels(readings, _PAGE_TITLE, {"ミニゲーム": "小游戏"}, "left", "action")
    anchor = labels(readings, (240, 250, 900, 670), {
        "プロフィールを確認": "查看个人资料",
        "大富豪で遊ぶ": "游玩大富豪",
        "大富豪で遊心": "游玩大富豪",
    }, control="action")
    if not (title and anchor):
        return "", []
    out = list(title) + anchor
    out += labels(readings, (240, 360, 900, 585), {
        "アイドルと一緒に遊んで、コミュニケーションLv.を上げよう!": "和偶像一起游玩，提升交流等级吧！",
        "コミュニケーションLv.を上げて、アイドルのひみつを解放!": "提升交流等级，解锁偶像的秘密！",
    }, "left", "help_line")
    out += labels(readings, (930, 540, 1245, 620), {
        "大富豪、懐かしいですね~": "大富豪，真怀念呢~",
        "大富豪、懐かしいで": "大富豪，真怀念呢",
    }, "left", "help_line")
    return "minigame", out


def _pdesk_help(readings):
    heading = labels(readings, (70, 30, 660, 125), {
        "プロデューサーデスクについて": "关于P办公桌",
        "プロデューサーデスク": "P办公桌",
    }, "left", "help_title")
    body = labels(readings, (50, 95, 1180, 520), {
        "プロデューサーデスクとは、プロデューサー業務が一目で分かる機能です。":
            "P办公桌是一目了然查看制作人业务的功能。",
        "プロデューサーレベルを上げることで様々な特典を得ることができます":
            "提升制作人等级可获得多种奖励",
        "プロデューサー業務をこなすことで経験値が入り、プロデューサーレベルが上がります。":
            "完成制作人业务可获得经验值，提升制作人等级。",
        "貰える経験値は以下の通りです": "可获得的经验值如下",
        "ホワイトボードの各項目クリア": "完成白板各项任务",
        "アイドルコミュ1人読了": "读完1名偶像剧情",
        "シナリオイベントひとつ読了": "读完1个活动剧情",
        "信頼度レベルが1上昇": "信赖度提升1级",
        "衣装解放": "解锁服装",
        "アイテム報酬": "道具奖励",
        "アイドルの": "偶像的",
        "初期ステータスとスキルUP": "初始属性与技能提升",
        "初期ステータスUP": "初始属性提升",
        "特別ショップの解放": "解锁特别商店",
        "初期値": "初始值", "初期值": "初始值",
    }, control="item_title")
    if not (heading and body):
        return "", []
    extra = labels(readings, (150, 640, 260, 700), {"内訳": "明细"}, control="item_title")
    extra += labels(readings, (940, 18, 1220, 70), {"ステータスアップ確認": "查看属性加成"}, control="action")
    extra += labels(readings, (500, 550, 780, 650), {"閉じる": "关闭"}, control="action")
    return "pdesk_help", heading + body + extra


def _pdesk_shop_banner(readings):
    title = labels(readings, (380, 35, 900, 100), {"Pレベルショップに商品追加!": "P等级商店商品上新！"}, control="action")
    if not title:
        return "", []
    out = list(title)
    out += labels(readings, (250, 130, 1050, 670), {
        "Pデスクだけの特別価格!": "P办公桌专属特价！",
        "7日間限定!!": "7天限定！！",
        "有償ジュエル": "付费宝石",
        "Pレベルショップへ": "前往P等级商店",
        "★10連★": "★10连★", "★10連": "★10连",
        "閉じる": "关闭",
    }, control="action")
    for b, t in readings:
        if in_region(b, (680, 480, 1050, 570)) and (m := _PRICE_SALE.fullmatch(t)):
            out.append(Label(b, f"{m[1]} 发售中！", control="action"))
    return "pdesk_shop_banner", out


def _pdesk_status_up(readings):
    title = labels(readings, (220, 40, 620, 105), {"ステータスアップ一覧": "属性加成一览"}, "left", "action")
    if not title:
        return "", []
    out = list(title)
    out += labels(readings, (280, 120, 990, 175), {
        "プロデュース開始時に以下のステータスとスキルがアップします": "开始育成时，以下属性和技能将获得提升",
    }, control="help_line")
    out += labels(readings, (280, 120, 960, 500), {
        "初期値": "初始值", "初期值": "初始值", "上限": "上限",
        "おやすみケア": "休息关怀", "絆ブースト": "羁绊加成",
        "休む時回復量低下確率減少": "休息时恢复量下降概率降低",
        "プロデュース開始時に絆+1": "开始育成时羁绊+1",
    }, control="item_title")
    out += labels(readings, (420, 515, 860, 570), {
        "9数値はPレベル報酬の合計値になります": "※数值为P等级奖励合计值",
        "※数値はPレベル報酬の合計値になります": "※数值为P等级奖励合计值",
    }, control="fine_print")
    out += labels(readings, (500, 575, 780, 680), {"閉じる": "关闭"}, control="action")
    return "pdesk_status_up", out


def _pdesk_level(readings):
    title = labels(readings, _PAGE_TITLE, {"プロデューサーレベル": "制作人等级"}, "left", "action")
    if not title:
        return "", []
    receipt_t = labels(readings, (380, 120, 820, 185), {
        "ミッション報酬一括受け取り": "批量领取任务奖励",
        "ミッション報酬受け取り": "领取任务奖励",
    }, "left", "action")
    receipt_b = labels(readings, (440, 195, 840, 255), {
        "以下の報酬を受け取りました": "已领取以下奖励",
    }, control="item_title")
    if receipt_t and receipt_b:
        ok = labels(readings, (540, 490, 740, 575), {"OK": "确定"}, control="action")
        return "pdesk_level_receipt", receipt_t + receipt_b + ok
    confirm_t = labels(readings, (380, 195, 820, 265), {
        "ミッション報酬一括受け取り": "批量领取任务奖励",
        "ミッション報酬受け取り": "领取任务奖励",
    }, "left", "action")
    confirm_b = labels(readings, (440, 285, 840, 390), {
        "ミッション報酬を新しいものから": "从最新的任务奖励开始",
        "100件まで受け取ります。": "最多领取100项。",
        "100件まで受け取ります": "最多领取100项。",
        "よろしいですか?": "确认领取吗？",
    }, control="item_title")
    if confirm_t and confirm_b:
        btns = labels(readings, (450, 415, 820, 490), {"OK": "确定", "キャンセル": "取消"}, control="action")
        return "pdesk_level_confirm", confirm_t + confirm_b + btns
    out = list(title)
    out += labels(readings, (940, 18, 1220, 70), {"ステータスアップ確認": "查看属性加成"}, control="action")
    out += labels(readings, (30, 80, 1230, 695), {
        "プロデューサーExp:": "制作人经验：",
        "次のLv.まで": "距下级还差",
        "上限": "上限", "上限へ": "前往上限",
        "経験値": "经验值", "経験值": "经验值", "経験": "经验", "内訳": "明细",
        "初期値": "初始值", "初期值": "初始值",
        "ホワイトボード": "白板", "アイドルコミュ": "偶像剧情",
        "シナリオイベント": "活动剧情", "衣装": "服装",
        "ミッション達成数": "已完成任务",
        "一括受取": "一键领取", "括受取": "一键领取", "恬受取": "一键领取", "活受取": "一键领取",
        "受け取る": "领取", "詳細": "详情",
    }, control="item_title")
    return "pdesk_level", out


def _pdesk_shop(readings):
    title = labels(readings, _PAGE_TITLE, {"Pレベルショップ": "P等级商店"}, "left", "action")
    if not title:
        return "", []
    out = list(title)
    out += labels(readings, (40, 10, 1260, 600), {
        "Pレベルに応じて商品が解放されます": "随P等级提升解锁商品",
        "ジュエルSALE中!": "宝石特卖中！",
        "フェザージュエル購入": "购买羽翼宝石", "フェザエジュエル購入": "购买羽翼宝石",
        "Pデスクだけの": "P办公桌专属", "特別価格!": "特价！",
        "購入上限": "购买上限", "有償限定": "仅限付费宝石",
        "特定商取引法に基づく表示": "特定商业交易法相关说明",
        "資金決済法に基づく表示": "资金结算法相关说明",
        "★10連": "★10连", "★10連★": "★10连★", "10連": "10连",
    }, control="item_title")
    for b, t in readings:
        if m := _LEVEL_UNLOCK.fullmatch(t):
            out.append(Label(b, f"等级{m[1]}解锁", control="item_title"))
        elif m := _EXPIRY.fullmatch(t):
            out.append(Label(b, f"{m[1]} {m[2]}前", control="item_title"))
    return "pdesk_shop", out


def _pdesk(readings):
    title = labels(readings, _PAGE_TITLE, {"Pデスク": "P办公桌"}, "left", "action")
    if not title:
        return "", []
    out = list(title)
    wb_parts = [(b, t) for b, t in readings if in_region(b, (170, 625, 290, 705)) and t in ("ホワイト", "ホワイ", "ボード")]
    if len(wb_parts) == 2 and any(t == "ボード" for _, t in wb_parts):
        out.append(joined_label([b for b, _ in wb_parts], "白板", control="item_title"))
    out += labels(readings, (40, 28, 1255, 705), {
        "プロデューサー就任!": "就任制作人！",
        "初心者ミッション": "新手任务",
        "W.I.N.G.攻略ミッション": "W.I.N.G.攻略任务",
        "True End研修": "True End研修", "TrueEnd研修": "True End研修",
        "283プロダクション": "283事务所",
        "目指せ!": "目标！", "優勝!": "夺冠！", "日標優勝!": "目标夺冠！", "日優勝!": "目标夺冠！",
        "アイドル": "偶像", "アイル": "偶像", "思い出": "回忆", "衣装": "服装",
        "ショップ": "商店", "一覧": "一览", "読了数": "已读数", "信頼度": "信赖度",
        "アイドルコミュ": "偶像剧情", "アイドルコミュ読了": "读完偶像剧情",
        "シナリオイベント": "活动剧情",
        "私服衣装": "私服", "ライブ衣装": "演出服",
        "Pレベル": "P等级", "フPレベル": "P等级", "ニPレベル": "P等级",
    }, control="item_title")
    for b, t in readings:
        if m := _P_LEVEL.fullmatch(t):
            out.append(Label(b, f"P等级{m[1]}", control="item_title"))
        elif m := _REWARD_READY.fullmatch(t):
            out.append(Label(b, f"有{m[1]}项奖励可领取", control="item_title"))
    return "pdesk", out


def _mission_guide_rows(readings):
    from agent.core.immersive_fallback import _split_translation_n

    out = []
    # 2-line wrapped mission objectives on the right panel.
    rows = sorted(
        ((b, t) for b, t in readings if in_region(b, (500, 110, 1080, 665)) and len(t) >= 2),
        key=lambda r: (r[0][1], r[0][0]),
    )
    used = set()
    for i, (b1, t1) in enumerate(rows):
        if b1 in used:
            continue
        direct = mission_text(t1)
        if direct:
            out.append(Label(b1, direct, "left", "help_line"))
            used.add(b1)
            continue
        for j in range(i + 1, len(rows)):
            b2, t2 = rows[j]
            if b2[1] - b1[1] > 42:
                break
            if b2 in used or abs(b1[0] - b2[0]) > 22 or b2[1] - b1[1] < 16:
                continue
            joined = (t1 + t2).replace("W.1.N.G.", "W.I.N.G.")
            target = mission_text(joined)
            if not target:
                continue
            parts = _split_translation_n(target, (b1[2], b2[2]))
            if parts and all(parts):
                out.append(Label(b1, parts[0], "left", "help_line"))
                out.append(Label(b2, parts[1], "left", "help_line"))
            else:
                out.append(joined_label([b1, b2], target, control="help_line"))
            used.update((b1, b2))
            break
    # Hazuki's wrapped 2-line guide bubble on the bottom-left.
    guide = sorted(((b, t) for b, t in readings if in_region(b, (50, 465, 320, 540))), key=lambda r: r[0][1])
    if len(guide) >= 2:
        gtext = "".join(t for _, t in guide).replace("W.1.N.G.", "W.I.N.G.")
        g_map = {
            "初心者ミッションを進めて報酬を受け取ってくださいね~": "推进新手任务并领取奖励吧~",
            "ミッションを進めて『W.I.N.G.』優勝を目指しましょう~": "推进任务，以『W.I.N.G.』夺冠为目标吧~",
            "ミッションを進めて『W.I.N.G.』優勝を目指しましょう": "推进任务，以『W.I.N.G.』夺冠为目标吧",
        }
        if zh := g_map.get(gtext):
            parts = _split_translation_n(zh, [b[2] for b, _ in guide[:2]])
            if parts and all(parts):
                for (b, _), p in zip(guide[:2], parts):
                    out.append(Label(b, p, "left", "help_line"))
            else:
                out.append(joined_label([b for b, _ in guide[:2]], zh, control="help_line"))
    # 3-line completion stamp on the right edge.
    stamp = [(b, t) for b, t in readings if in_region(b, (1070, 500, 1225, 575))]
    if any(t == "ミッションを" for _, t in stamp) and any(t == "リア" for _, t in stamp):
        out.append(joined_label([b for b, _ in stamp], "完成全部任务", control="action"))
    return out


_WING_GUIDE_HELP_LINES = {
    "W.I.N.G.攻略ミッションについて": "关于W.I.N.G.攻略任务",
    "W.I.N.G.攻略ミッションを進めて、様々な報酬を獲得しよう!": "推进W.I.N.G.攻略任务，获得各种奖励吧！",
    "ミッションクリアで、アイドルの育成やプロデュースに": "完成任务即可获得",
    "役立つ報酬がたくさん手に入る!": "大量有助于培育偶像的奖励！",
    "全ミッション達成で編成強化に役立つ": "完成全部任务可获得",
    "特別なガシャチケットをGET!": "强化编队的特别招募券！",
    "W.I.N.G.攻略ミッションでは、W.I.N.G.優勝に必要なステップを学ぶことができます":
        "在W.I.N.G.攻略任务中可以学习夺冠所需的步骤",
    "ミッション内容に沿って進めましょう": "按照任务内容推进吧",
    "W.I.N.G.攻略ミッションを進めてW.I.N.G.優勝を目指しましょう":
        "推进W.I.N.G.攻略任务，目标W.I.N.G.夺冠吧",
    "育てたサポートアイドルを駆使して、": "运用培育好的支援偶像，",
    "得意ジャンルのパラメータを上げよう": "提升擅长属性数值吧",
    "得意ジャンルの流行が上位の時を": "趁擅长属性流行排名靠前时",
    "狙ってW.I.N.G.に挑もう": "挑战W.I.N.G.吧",
    "得意ジャンルアップ": "擅长属性提升",
    "決勝ライブ": "决赛演出",
    "※ミッションで受け取れる報酬やミッション内容は、初心者ミッションで選択しているアイドルによって変化します":
        "※任务内容与奖励会随新手任务所选偶像而变化",
    "S確定": "S确定", "S确定": "S确定", "SSR確定": "SSR确定", "4S催定": "S确定",
}


def _guide_missions(readings):
    help_t = labels(readings, (150, 60, 720, 125), {"W.I.N.G.攻略ミッションについて": "关于W.I.N.G.攻略任务"}, "left", "help_title")
    if help_t:
        body = labels(readings, (50, 125, 1180, 560), _WING_GUIDE_HELP_LINES, control="item_title")
        close = labels(readings, (500, 540, 780, 650), {"閉じる": "关闭"}, control="action")
        return "wing_guide_help", help_t + body + close
    scenes = (
        ("beginner_mission", "初心者ミッション", "新手任务"),
        ("wing_guide_mission", "W.I.N.G.攻略ミッション", "W.I.N.G.攻略任务"),
        ("true_end_training", "TrueEnd研修", "True End研修"),
    )
    for scene, jp, zh in scenes:
        title = labels(readings, _PAGE_TITLE, {jp: zh}, "left", "action")
        if title:
            out = list(title)
            out += labels(readings, (500, 10, 1080, 620), {
                "W.I.N.G.優勝を目指そう": "目标W.I.N.G.夺冠",
                "W.I.N.G.攻略ミッションをすべて達成すると": "完成全部W.I.N.G.攻略任务可",
                "編成強化の役に立つガシャチケットを10枚獲得": "获得有助于强化编队的招募券10张",
                "ミッション達成数": "已完成任务",
            }, control="item_title")
            out += labels(readings, (95, 660, 355, 708), {"ミッション達成数": "已完成任务"}, "left", "item_title")
            out += _mission_guide_rows(readings)
            return scene, out
    return "", []


def labelled_desk_scene(readings, image):
    """Identify and label Idol Profile, Mini-game, P-Desk, P-Level, P-Shop, and Guide Mission screens."""
    for finder in (
        _idol_profile, _minigame, _pdesk_help, _pdesk_shop_banner,
        _pdesk_status_up, _pdesk_level, _pdesk_shop, _pdesk, _guide_missions,
    ):
        scene, out = finder(readings)
        if scene:
            return scene, out
    return "", []
