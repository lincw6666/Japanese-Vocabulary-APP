#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
patch_grammar_v17.py — 補強「た」當連體修飾（類似連體詞）的完整教學：（可重複執行，冪等）

缺漏：
  - U03 S5 只教了 大きな／小さな／おかしな 三個連體詞，未提及「大した／ちょっとした／しっかりした」等。
  - U17 只順帶一句「直接修飾名詞（昨日買った本，見 U34）」。
  - U34 S4 只有 2 句例句（過去動作＋進行式），未系統性說明「た形修飾名詞」的三大類別：
    ① 過去動作・經驗；② 動作完成後的結果狀態／外在特徵（中文常只翻「～的」）；
    ③ 固定化／像連體詞的 〜た 表現（大した・ちょっとした・しっかりした・ふとした 等）。
    也缺乏「た形＋名詞 vs ている＋名詞」對比與常見誤區。

作法：
  - 既有例句順序完全不動（不影響既有音檔檔名與歌詞/對話文法 refs）：
    - U34 S4：加入三大類比較表、要點、避雷針，並於末尾追加 6 句例句（e3～e8）。
    - U03 S4：補上「points」交叉參照 U34 S4（不更動既有例句）。
    - U17 S3：微調既有點「③直接修飾名詞」補充結果狀態與固定化連體用法。
  - 新增 6 題挖空題（CLOZE_360～365）。

用法：uv run --with fugashi --with unidic-lite python3 patch_grammar_v17.py
之後：generate_grammar_readings.py → generate_grammar_audio.py → verify_grammar.py
"""
import json
import re
from patch_grammar_v12 import bind, ex, vocab_by_id, POLITE, TIER3

BASE_CLOZES = 359
FIRST_NEW = BASE_CLOZES + 1

U34_S4_ORIG_EX = 2
U34_S4_TABLE = {
    "headers": ["類別", "接續／本質", "常見例子", "中文翻譯與要點"],
    "rows": [
        [
            "① 過去動作・經驗",
            "動詞た形 ＋ 名詞（過去時間）",
            "昨日買った本／先週見た映画／母が作った料理",
            "昨天買的書、上週看的電影；表發生在過去的事件，不可改用 〜ている"
        ],
        [
            "② 結果狀態・外在特徵",
            "自動詞／變化動詞た形 ＋ 名詞",
            "壊れた時計／閉まったドア／開いた窓／曲がった道／疲れた顔／濡れた髪／乾いたタオル／太った人",
            "壞掉的時鐘、疲憊的臉、濕髮；中文常翻「～的」而非「～了的」，部分可與 〜ている 互換（例：太った人 ≈ 太っている人）"
        ],
        [
            "③ 固定化／連體詞化",
            "已失去過去時態感的固定「〜た」",
            "大した（たいした）／ちょっとした／ふとした／しっかりした／限られた／決まった／変わった／優れた",
            "了不起的、一點小小的、無意間的、穩重可靠的；無過去感，字典中常直接標為連體詞（大した・ちょっとした・ふとした）"
        ]
    ]
}
U34_S4_POINTS = [
    "【核心觀念】日語的「た」本身不是像「この／大きな」那樣的獨立連體詞，而是「動詞た形修飾名詞」的連體用法；唯有少數固定化表現（大した・ちょっとした・ふとした 等）因失去過去時態感，字典中常直接收錄為連體詞。",
    "【修飾名詞一律用普通體】無論過去動作或狀態，名詞前面絕對不可用「ます形」（❌ 昨日買いました本、❌ 壊れました時計 ➔ ⭕ 昨日買った本、⭕ 壊れた時計）。",
    "【「た形」vs「〜ている」修飾名詞】① 單純過去事件只能用「た形」（昨日買った本）；② 動作正在進行或穿戴狀態用「〜ている」（眼鏡をかけている人、走っている電車）；③ 變化完成的結果狀態常兩者皆通，但「た形」較簡潔俐落、偏形容特徵（壊れた時計 ≈ 壊れている時計、太った人 ≈ 太っている人）。",
    "【固定化「〜た」不可單獨當句尾】如 しっかりした、大した、ちょっとした 等修飾名詞時用「〜た」；若放在句尾結句，不可說 ❌ 彼はしっかりしたです（➔ ⭕ 彼はしっかりしている）；「大した」多搭配否定表示「沒什麼大不了」（大したことではない）。",
    "【子句內的主詞助詞】修飾節內部的主詞「が」常可自然代換為「の」（私が買った本 ＝ 私の買った本）。"
]
U34_S4_WARNINGS = [
    "⚠️ 中文翻譯陷阱：聽到「疲れた顔」「乾いたタオル」「曲がった道」時，翻譯裡不會出現「了」字，但日語仍用「た形」表達「已經處於該狀態／特徵」。",
    "⚠️ 「大した」的讀音是「たいした」，不是 ❌ おおした。"
]
U34_S4_EXTRA_EX = [
    ex("壊れた時計はもう直せません。", "壞掉的時鐘已經修不好了。（自動詞結果狀態修飾名詞）"),
    ex("彼は疲れた顔で家へ帰りました。", "他一臉疲憊地回家了。（外在狀態修飾名詞，中文常不翻「了」）"),
    ex("乾いたタオルで濡れた髪を拭きました。", "用乾毛巾擦了濕的頭髮。（兩個結果狀態修飾名詞並列）"),
    ex("ちょっとした誤解でけんかになりました。", "因為一點小小的誤會吵架了。（固定化連體詞「ちょっとした」）"),
    ex("大した問題ではないので、心配しないでください。", "不是什麼大不了的問題，所以請別擔心。（固定化連體詞「大した」搭配否定）"),
    ex("姉はいつも落ち着いていて、しっかりした人です。", "姊姊總是冷靜沉著，是個穩重可靠的人。（形容詞化的「〜した」修飾名詞）"),
]
U34_S4_EXTRA_EX[4]["ttsText"] = "たいした問題ではないので、心配しないでください。"

U03_S5_POINTS = [
    "【補充：固定化的「〜た」連體修飾】除了 大きな／小さな／おかしな 之外，像 大した（たいした）、ちょっとした、ふとした、しっかりした 等長得像動詞過去式的修飾語，實際上已失去過去時態感，專門用來修飾名詞；完整分類與「動詞た形修飾名詞」對照請見 U34 第 4 節。"
]

CZ = []


def cz(unit, cat, sentence, tr, ans, traps, expl, t3=False, tts=None):
    CZ.append(dict(unit=unit, cat=cat, sentence=sentence, tr=tr, ans=ans, traps=traps, expl=expl, t3=t3, tts=tts))


cz("U34", "動詞た形修飾名詞（結果狀態）", "【桌上放著一個壞掉的時鐘】机の上に（  ）時計が置いてあります。", "桌上放著一個壞掉的時鐘。", "壊れた",
   ["壊れました", "壊れ", "壊れない"],
   "自動詞「壊れる」的た形「壊れた」修飾名詞「時計」，表示變化完成的結果狀態（中文翻「壞掉的」）；修飾名詞不可用ます形「壊れました」，也不可只用連用形「壊れ」。")
cz("U34", "動詞た形修飾名詞（外在狀態）", "【形容他一臉疲憊地回家】彼は（  ）顔で家へ帰った。", "他一臉疲憊地回家了。", "疲れた",
   ["疲れました", "疲れ", "疲れる"],
   "「疲れた顔」用動詞た形表達已經處於疲憊的狀態（中文常不翻「了」）；修飾名詞不可用ます形「疲れました」，「疲れる」則是尚未發生／一般習慣。")
cz("U34", "固定化連體修飾（微小程度）", "【因為一點小小的誤會而吵架】昨日、（  ）誤解から友達とけんかをした。", "昨天因為一點小小的誤會和朋友吵架了。", "ちょっとした",
   ["ちょっと", "ちょっとな", "ちょっとだ"],
   "「ちょっとした」是已固定化為連體詞的「〜た」表現，專門修飾名詞，表「一點點、小小的」；「ちょっと」是副詞，無法直接修飾名詞（❌ ちょっと誤解、❌ ちょっとな誤解）。")
cz("U34", "固定化連體修飾（程度評估）", "【安慰對方沒什麼大不了】それは（  ）問題じゃないから、安心して。", "那不是什麼大不了的問題，放心吧。", "大した",
   ["大しな", "大しの", "大しだ"],
   "「大した（たいした）」是已固定化為連體詞的「〜た」表現，多搭配否定表示「沒什麼大不了的」；不可當成な形容詞或名詞加「な／の／だ」。",
   tts="それはたいした問題じゃないから、安心して。")
cz("U34", "形容詞化連體修飾（人物評價）", "【稱讚姊姊穩重可靠】姉はとても（  ）人です。", "姊姊是個非常穩重可靠的人。", "しっかりした",
   ["しっかりな", "しっかりの", "しっかりだ"],
   "副詞「しっかり」接「した」修飾名詞，構成形容詞化的固定連體表現「しっかりした（穩重可靠的）」；不可誤當な形容詞說成 ❌ しっかりな人。")
cz("U34", "動詞た形修飾名詞（過去動作）", "【避免誤用敬體修飾名詞】これは私が昨日（  ）本です。", "這是我昨天買的書。", "買った",
   ["買いました", "買います", "買わなかったです"],
   "名詞修飾節內一律使用普通體，過去動作「買的」要用「買った」；即使句尾是敬體「です」，子句內也不可使用「ます形」（❌ 買いました本）。")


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
    if "U34" not in byid or "U03" not in byid or "U17" not in byid:
        raise SystemExit("❌ 找不到 U03 / U17 / U34")

    # U34 S4：補強三大類比較表、要點、避雷針、6 句新例句（不更動既有 e1/e2）
    u34_s4 = byid["U34"]["sections"][3]
    u34_s4["subtitle"] = "🔗 4. 名詞修飾節與「た」的連體用法（過去・結果狀態・固定化連體詞）（學習目標 #96）"
    u34_s4["mindset"] = (
        "日語修飾名詞時，整個子句放在名詞前面且一律用普通體。"
        "「た」本身不是獨立連體詞，而是動詞た形修飾名詞的連體用法；"
        "除了過去動作，也常表達「結果狀態（中文只翻『～的』）」以及少數已固定化成連體詞的「〜た」表現（如 大した、ちょっとした、しっかりした）。"
    )
    u34_s4["table"] = U34_S4_TABLE
    u34_s4["points"] = U34_S4_POINTS
    u34_s4["warnings"] = U34_S4_WARNINGS
    u34_s4["examples"] = u34_s4["examples"][:U34_S4_ORIG_EX] + U34_S4_EXTRA_EX

    # U03 S4：加交叉參照要點（不動既有 3 句例句）
    u03_s4 = byid["U03"]["sections"][3]
    u03_s4["points"] = U03_S5_POINTS

    # U17 S3：微調要點 ③ 提示結果狀態與固定化連體用法
    u17_s3 = byid["U17"]["sections"][2]
    u17_s3["points"] = [
        p.replace(
            "③直接修飾名詞（昨日買った本，見 U34）。",
            "③直接修飾名詞（連體用法：過去動作「昨日買った本」、結果狀態「壊れた時計」、固定化表現「大した問題」，詳見 U34 第 4 節）。"
        )
        for p in u17_s3["points"]
    ]

    # Cloze questions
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
        if c["tts"]:
            item["ttsText"] = c["tts"]
        clz.append(item)
        n += 1

    out = header + "window.GRAMMAR_DB = " + json.dumps(db, ensure_ascii=False, indent=2) + ";\n\n" + iife
    open("grammar_DB.js", "w", encoding="utf-8").write(out)
    print("✅ 單元 %d、U34 S4 例句 %d 句、挖空題 %d（本階段新增 %d 題）" % (
        len(units), len(u34_s4["examples"]), len(clz), n - FIRST_NEW
    ))


if __name__ == "__main__":
    main()
