#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch_grammar_v15.py — 補強「動詞過去式（普通體た形／なかった形）」教學：（可重複執行，冪等）

缺漏：U17 只教丁寧體「〜ました／〜ませんでした」，U08 只有一列「た形＝て形把て換成た」，
U32 矩陣只有「書く」一個動詞；沒有完整的「普通體過去式」變化表（如 いる → いた、
ある → なかった、行く → 行った、来る → 来なかった）與例句、測驗。

1. 擴充既有單元（只往末尾追加，不更動既有小節與例句順序，避免既有音檔檔名錯位；
   單元 ID 不變，歌詞的文法連結 refs 完全不受影響）：
   - U17 S3（新增）：普通體過去式「た形／なかった形」全動詞類型變化表、
     丁寧體↔普通體對照、易混淆動詞（いる／要る、着る／切る、変える／帰る）、
     〜ていた（過去進行・過去狀態），以及 6 句例句。
   - U08 S2 warnings：追加一句指向 U17 S3 的交叉參照。
2. 新增 8 題挖空題（CLOZE_345～352）。

用法：uv run --with fugashi --with unidic-lite python3 patch_grammar_v15.py
※ 須在 patch_grammar_v12.py ～ v14.py 之後執行。
之後：generate_grammar_readings.py → generate_grammar_audio.py → verify_grammar.py
"""
import json, re
from patch_grammar_v12 import bind, ex, vocab_by_id, POLITE, TIER3

BASE_CLOZES = 344
FIRST_NEW = BASE_CLOZES + 1

U17_S3 = {
    "subtitle": "⏪ 3. 普通體過去式：た形／なかった形（いる → いた、食べる → 食べた）",
    "level": "N5",
    "mindset": "丁寧體「〜ました」脫掉西裝就是「〜た」；「〜ませんでした」脫掉西裝就是「〜なかった」。た形不用另外背：把て形的「て／で」換成「た／だ」即可。",
    "formula": "過去肯定：動詞て形 ➔ て→た／で→だ（いて → いた、飲んで → 飲んだ）　過去否定：動詞ない形 ➔ ない→なかった（いない → いなかった）",
    "table": {
        "headers": ["動詞類型（字尾）", "辭書形", "て形", "た形（過去肯定）", "なかった形（過去否定）"],
        "rows": [
            ["第二類（一段）：去る＋た", "いる／見る／食べる／起きる", "いて／見て／食べて／起きて", "いた／見た／食べた／起きた", "いなかった／見なかった／食べなかった／起きなかった"],
            ["第一類：う・つ・る ➔ った", "会う／待つ／帰る", "会って／待って／帰って", "会った／待った／帰った", "会わなかった／待たなかった／帰らなかった"],
            ["第一類：ぬ・ぶ・む ➔ んだ", "死ぬ／遊ぶ／飲む", "死んで／遊んで／飲んで", "死んだ／遊んだ／飲んだ", "死ななかった／遊ばなかった／飲まなかった"],
            ["第一類：く ➔ いた", "書く／聞く", "書いて／聞いて", "書いた／聞いた", "書かなかった／聞かなかった"],
            ["第一類：ぐ ➔ いだ", "泳ぐ／急ぐ", "泳いで／急いで", "泳いだ／急いだ", "泳がなかった／急がなかった"],
            ["第一類：す ➔ した", "話す／出す", "話して／出して", "話した／出した", "話さなかった／出さなかった"],
            ["⚠️ 例外：行く", "行く", "行って", "行った（❌ 行いた）", "行かなかった"],
            ["⚠️ 例外：ある", "ある", "あって", "あった", "なかった（❌ あらなかった）"],
            ["第三類（不規則）", "する／来る", "して／来(き)て", "した／来(き)た", "しなかった／来(こ)なかった"]
        ]
    },
    "points": [
        "【丁寧體 ↔ 普通體對照】食べました ＝ 食べた／食べませんでした ＝ 食べなかった；いました ＝ いた／いませんでした ＝ いなかった；ありました ＝ あった／ありませんでした ＝ なかった。",
        "【長得像但分隊不同】いる（在，一段）→ いた；要る（需要，五段）→ 要った。着る（穿，一段）→ 着た；切る（剪，五段）→ 切った。変える（改變，一段）→ 変えた；帰る（回去，五段）→ 帰った。分類方法見 U08 的 3 步判定樹。",
        "【〜ている → 〜ていた】把「いる」變成「いた」，就成了過去進行或過去持續的狀態：待っている（正在等）→ 待っていた（當時正在等）；住んでいる → 住んでいた（以前住過）。口語常省略「い」說成「〜てた」（見 U40）。",
        "【普通體過去的用途】①好友間的常體對話直接結句（昨日、映画を見た）；②接在「から／ので／と思う／かもしれない」等文型前（見 U32）；③直接修飾名詞（昨日買った本，見 U34）。",
        "【「た」不只表示過去】發現或想起某事也用た形：あ、バスが来た！（啊，公車來了！）；完成則常搭配「もう」（もう食べた＝已經吃了，見 U19）。"
    ],
    "warnings": [
        "⚠️ い形容詞與名詞的過去式不是「た形」：暑い → 暑かった、学生 → 学生だった（見 U20、U32），不要說成 ❌ 暑いた、❌ 学生た。",
        "⚠️ 来る 的發音會變：来(き)た／来(こ)なかった，不是 ❌ くた、❌ くなかった。"
    ],
    "examples": [
        ex("昨日はずっと家にいた。", "昨天一直待在家裡。"),
        ex("先週、友達と京都へ行った。", "上週和朋友去了京都。"),
        ex("朝ご飯を食べなかったから、お腹がすいた。", "因為沒吃早餐，所以肚子餓了。"),
        ex("財布はかばんの中にあった。", "錢包原來在包包裡。"),
        ex("子どものころ、犬を飼っていた。", "小時候養過狗。"),
        ex("昨日は誰も来なかった。", "昨天誰都沒有來。")
    ]
}

U08_S2_EXTRA_WARN = "⚠️ 「た形」就是動詞的普通體過去式（いる → いた、行く → 行った、ある → なかった）；完整的過去肯定／過去否定變化表與例句見 U17 第 3 節。"

CZ = []


def cz(unit, cat, sentence, tr, ans, traps, expl, t3=False):
    CZ.append(dict(unit=unit, cat=cat, sentence=sentence, tr=tr, ans=ans, traps=traps, expl=expl, t3=t3))


cz("U17", "一段動詞過去肯定（存在）", "【昨天一整天都待在家】昨日はずっと家に（  ）。", "昨天一直待在家裡。", "いた",
   ["いりた", "いるた", "いって"],
   "「いる」是一段動詞：去る＋た ➔「いた」；「いりた／いるた」不存在，「いって」是て形無法結句。")
cz("U17", "五段例外過去肯定", "【上週和朋友出遊】先週、友達と京都へ（  ）。", "上週和朋友去了京都。", "行った",
   ["行いた", "行きた", "行んだ"],
   "「行く」是唯一的例外：字尾是く卻不變成いた，而是促音便「行った」；其餘三者皆非語法形。")
cz("U17", "動詞過去否定（普通體）", "【說明肚子餓的原因】朝ご飯を（  ）から、お腹がすいた。", "因為沒吃早餐，所以肚子餓了。", "食べなかった",
   ["食べないた", "食べなくた", "食べませんだ"],
   "普通體過去否定：ない形「食べない」把ない換成なかった ➔「食べなかった」；其餘三者皆為錯誤接法。")
cz("U17", "存在動詞過去否定（無生命）", "【抱怨昨天太忙】昨日は時間が（  ）。", "昨天沒有時間。", "なかった",
   ["あらなかった", "あるなかった", "ないた"],
   "「ある」的否定是「ない」，過去否定為「なかった」；❌「あらなかった」是常見錯誤。")
cz("U17", "撥音便過去肯定", "【分享週末做了什麼】週末は友達と公園で（  ）。", "週末和朋友在公園玩了。", "遊んだ",
   ["遊った", "遊いだ", "遊びた"],
   "字尾ぶ的五段動詞：て形「遊んで」➔ た形「遊んだ」（ぬ・ぶ・む ➔ んだ）。")
cz("U17", "不規則動詞過去否定", "【說明昨天沒有訪客】昨日は誰も（  ）。", "昨天誰都沒有來。", "来なかった",
   ["来ないた", "来らなかった", "来ませんだ"],
   "「来る」的ない形是「来(こ)ない」，過去否定為「来(こ)なかった」；其餘三者皆非語法形。")
cz("U17", "過去持續狀態", "【回憶小時候的寵物】子どものころ、犬を飼って（  ）。", "小時候養過狗。", "いた",
   ["いる", "いりた", "いて"],
   "過去持續的狀態 ➔「〜ていた」；「子どものころ」是過去，用現在式「ている」時態不合，「いりた」不存在，「いて」是て形無法結句。")
cz("U17", "五段動詞過去肯定（書く）", "【報告昨晚寫完的東西】昨日の夜、母に手紙を（  ）。", "昨天晚上寫了信給媽媽。", "書いた",
   ["書った", "書きた", "書んだ"],
   "字尾く的五段動詞：て形「書いて」➔ た形「書いた」；其餘三者皆非語法形。")


def main():
    t = open("grammar_DB.js", encoding="utf-8").read()
    m = t.find("window.GRAMMAR_DB = ")
    start = m + len("window.GRAMMAR_DB = ")
    db, end = json.JSONDecoder().raw_decode(t[start:])
    header = t[:m]
    iife_pos = t.find("/* ---------------------------------------------------------------------------", start + end)
    iife = t[iife_pos:] if iife_pos != -1 else ""

    units = db["vaultUnits"]
    byid = {u["id"]: u for u in units}
    if "U53" not in byid:
        raise SystemExit("❌ 請先執行 patch_grammar_v12.py ～ v14.py")

    # 1. U17：保留原本前 2 節，追加 S3
    u17 = byid["U17"]
    if len(u17["sections"]) < 2:
        raise SystemExit("❌ U17 小節數異常")
    u17["title"] = "單元 17：願望希望表現與動詞時態基礎（〜たいです／動詞過去・否定／普通體た形・なかった形）"
    u17["sections"] = u17["sections"][:2] + [U17_S3]

    # 2. U08 S2：只追加 warnings（不動例句）
    u08_s2 = byid["U08"]["sections"][1]
    warns = [w for w in u08_s2.get("warnings", []) if w != U08_S2_EXTRA_WARN]
    u08_s2["warnings"] = warns + [U08_S2_EXTRA_WARN]

    # 3. 挖空題（保留 1..344）
    clz = db["clozeQuestions"]
    base = [q for q in clz if int(q["id"].split("_")[1]) <= BASE_CLOZES]
    if len(base) != BASE_CLOZES:
        raise SystemExit("❌ 挖空題基礎數應為 %d，目前 %d" % (BASE_CLOZES, len(base)))
    clz[:] = base
    n = FIRST_NEW
    for c in CZ:
        full = c["sentence"].replace("（  ）", c["ans"])
        for x in [c["ans"]] + c["traps"]:
            assert x not in c["cat"], "分類名稱洩漏答案/干擾項：%s / %s" % (c["cat"], x)
        for inst in re.findall(r"【(.*?)】", full):
            assert c["ans"] not in inst, "情境提示洩漏答案：%s / %s" % (inst, c["ans"])
        ids = bind(re.sub(r"【.*?】", "", full), limit=6)
        tid = None
        for i in ids:
            lvl, w = vocab_by_id[i]
            if w["kanji"] != c["ans"] and w["kana"] != c["ans"]:
                tid = i
                break
        tid = tid or (ids[0] if ids else None)
        if not tid:
            raise SystemExit("❌ 挖空題找不到可綁定的單字：" + full)
        lvl, w = vocab_by_id[tid]
        polite = any(p in full for p in POLITE)
        is_t3 = (not polite) and (c["t3"] or any(x in full for x in TIER3))
        tier = "Tier 1 丁寧體" if polite else ("Tier 3 死黨道地口語" if is_t3 else "Tier 2 一般常體")
        cid = "CLOZE_%03d" % n
        item = {
            "id": cid, "vocabLevel": lvl, "unitId": c["unit"], "scenarioId": "S07", "category": c["cat"], "tier": tier,
            "sentence": c["sentence"], "translation": c["tr"], "answer": c["ans"], "traps": c["traps"],
            "targetWordId": tid, "pitchHint": "%s [%s]" % (w["kanji"], w.get("accent", 0)),
            "explanation": c["expl"], "audio": "./audio/grammar/%s.mp3" % cid
        }
        if is_t3 and not any(x in full for x in TIER3):
            item["colloquial"] = True
        clz.append(item)
        n += 1

    out = header + "window.GRAMMAR_DB = " + json.dumps(db, ensure_ascii=False, indent=2) + ";\n\n" + iife
    open("grammar_DB.js", "w", encoding="utf-8").write(out)
    print("✅ 單元 %d、挖空題 %d（本階段新增 %d 題）" % (len(units), len(clz), n - FIRST_NEW))


if __name__ == "__main__":
    main()
