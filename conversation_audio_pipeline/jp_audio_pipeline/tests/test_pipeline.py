"""單元測試：涵蓋解析器、漢字振假名對齊、文法索引擷取、標籤防呆、聲線解析、時間軸、多課程路徑與靜音驗證。"""

import asyncio
from pathlib import Path

import pytest

from main import resolve_compile_paths, resolve_parse_output
from src.models import CompiledLesson, CompiledLine
from src.parser import build_ruby_segments, lint_grammar_quality, parse_lesson_file, parse_lesson_files, parse_lesson_text
from src.stage2_compile import (
    TimelineAccumulator,
    enrich_lesson_file,
    probe_duration_ms,
    rebuild_output_index,
    sanitize_inline_jp_tags,
    split_podcast_tokens,
)
from src.vocab_matcher import VocabMatcher
from src.state import format_scan_report, load_state, md5_of, record_state_entry, scan_input_dir
from src.tts_backends import (
    DualTTSBackend,
    format_edge_rate,
    resolve_edge_jp_voices,
    resolve_edge_voices,
    resolve_voicevox_speakers,
)

SAMPLE_PATH = Path(__file__).resolve().parent.parent / "input" / "sample_lesson.txt"


def test_parse_sample_lesson_and_empty_kana_fallback() -> None:
    lesson = parse_lesson_file(SAMPLE_PATH, block_size=3)
    assert lesson.lesson_id == "sample_lesson"
    assert len(lesson.blocks) == 1
    block = lesson.blocks[0]
    assert block.block_id == 1
    assert len(block.dialogue_lines) == 2

    line1, line2 = block.dialogue_lines
    assert line1.line_id == "001"
    assert line1.speaker == "翔太"
    assert "U13" not in line1.grammar_notes
    assert "文法單元" not in line1.grammar_notes
    assert line1.grammar_refs == ["U13", "U17", "U06"]
    assert len(line1.vocab_drills) == 5

    yatto = next(item for item in line1.vocab_drills if item.word == "やっと")
    assert yatto.kana == "やっと"
    assert yatto.meaning == "終於"
    assert yatto.level == "N4"

    assert line2.line_id == "002"
    assert line2.speaker == "美咲"
    assert line2.grammar_refs == ["U03", "U06", "U13"]
    assert len(line2.vocab_drills) == 3

    chunked = parse_lesson_text(SAMPLE_PATH.read_text(encoding="utf-8"), source_file="sample", block_size=1)
    assert len(chunked.blocks) == 2
    assert [b.block_id for b in chunked.blocks] == [1, 2]


def test_build_ruby_segments_alignment_and_fallback() -> None:
    lesson = parse_lesson_file(SAMPLE_PATH, block_size=3)
    line1, line2 = lesson.blocks[0].dialogue_lines

    ruby1 = {seg.t: seg.r for seg in line1.ruby_segments if seg.r}
    assert ruby1 == {"今日": "きょう", "授業": "じゅぎょう", "終": "お", "疲": "つか"}
    assert "".join(seg.t for seg in line1.ruby_segments) == line1.jp_text

    ruby2 = {seg.t: seg.r for seg in line2.ruby_segments if seg.r}
    assert ruby2 == {"本当": "ほんとう", "今日": "きょう", "英語": "えいご", "難": "むずか"}
    assert "".join(seg.t for seg in line2.ruby_segments) == line2.jp_text

    fallback = build_ruby_segments("漢字テスト", "ぜんぜんちがう")
    assert len(fallback) == 1
    assert fallback[0].t == "漢字テスト"
    assert fallback[0].r is None


def test_sanitize_inline_jp_tags_and_split_tokens() -> None:
    raw = "這裡用 <jp>マジで</jp> 很口語，加上ね代表共鳴，還有テスト也很常見。"
    sanitized = sanitize_inline_jp_tags(raw)
    assert "<jp>マジで</jp>" in sanitized
    assert "<jp><jp>" not in sanitized
    assert "<jp>ね</jp>" in sanitized
    assert "<jp>テスト</jp>" in sanitized

    tokens = split_podcast_tokens("重點：<jp>終わった</jp>、<jp>疲れた</jp>！")
    assert tokens == [
        ("zh", "重點："),
        ("jp", "終わった"),
        ("jp", "疲れた"),
    ]


def test_resolve_voicevox_speakers_dynamic_and_missing() -> None:
    mock_payload = [
        {"name": "四国めたん", "styles": [{"name": "あまあま", "id": 0}, {"name": "ノーマル", "id": 2}]},
        {"name": "玄野武宏", "styles": [{"name": "ノーマル", "id": 11}]},
        {"name": "春日部つむぎ", "styles": [{"name": "ノーマル", "id": 8}]},
    ]
    resolved = resolve_voicevox_speakers(mock_payload)
    assert resolved == {"翔太": 11, "美咲": 2, "instructor": 8}

    incomplete_payload = [
        {"name": "四国めたん", "styles": [{"name": "あまあま", "id": 0}]},
        {"name": "玄野武宏", "styles": [{"name": "ノーマル", "id": 11}]},
    ]
    with pytest.raises(RuntimeError, match="VOICEVOX Engine 找不到"):
        resolve_voicevox_speakers(incomplete_payload)


def test_timeline_accumulator_rounding_without_drift() -> None:
    acc = TimelineAccumulator()
    acc.add(Path("a.flac"), 1000.4)
    start_a = acc.mark()
    acc.add(Path("b.flac"), 500.4)
    end_a = acc.mark()
    acc.add(Path("c.flac"), 500.4)

    assert start_a == 1000
    assert end_a == 1501
    assert acc.mark() == 2001
    assert len(acc.segments) == 3


def test_silence_generation_and_ffprobe_duration(tmp_path: Path) -> None:
    backend = DualTTSBackend(cache_dir=tmp_path)

    async def run() -> dict[int, float]:
        silences = await backend.ensure_standard_silences()
        return {ms: await probe_duration_ms(silences[ms]) for ms in (50, 120, 220, 1000)}

    durations = asyncio.run(run())
    for ms, dur in durations.items():
        assert abs(dur - float(ms)) <= 2.0


def test_resolve_edge_voices_defaults_and_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("EDGE_VOICE_HOST_A", "EDGE_RATE_HOST_A", "EDGE_VOICE_HOST_B", "EDGE_RATE_HOST_B"):
        monkeypatch.delenv(var, raising=False)
    assert resolve_edge_voices() == {
        "Host A": ("zh-TW-HsiaoChenNeural", "+10%"),
        "Host B": ("zh-TW-HsiaoYuNeural", "+4%"),
    }

    monkeypatch.setenv("EDGE_VOICE_HOST_B", "zh-TW-YunJheNeural")
    monkeypatch.setenv("EDGE_RATE_HOST_B", "-5%")
    voices = resolve_edge_voices()
    assert voices["Host B"] == ("zh-TW-YunJheNeural", "-5%")


def test_multi_lesson_path_resolution() -> None:
    slug, parse_out = resolve_parse_output(None, Path("input/cafe_01.txt"), None)
    assert slug == "cafe_01"
    assert parse_out == Path("output/cafe_01/raw_blocks.json")

    slug_c, script_p, mp3_p, ts_p = resolve_compile_paths("cafe_01", None, None, None)
    assert slug_c == "cafe_01"
    assert script_p == Path("output/cafe_01/lesson_script.json")
    assert mp3_p == Path("output/cafe_01/final_lesson.mp3")
    assert ts_p == Path("output/cafe_01/timestamps.json")


def test_dialogue_only_compiled_lesson_and_index(tmp_path: Path) -> None:
    lesson_dir = tmp_path / "cafe_01"
    lesson_dir.mkdir()
    compiled = CompiledLesson(
        id="cafe_01",
        category="旅遊日語",
        title="咖啡廳",
        speakers=["翔太"],
        lines=[
            CompiledLine(
                line_id="001",
                speaker="翔太",
                jp_text="こんにちは。",
                kana_text="こんにちは。",
                cn_text="你好。",
                block_id=1,
                line_audio="lines/001.mp3",
            )
        ],
    )
    (lesson_dir / "lesson.json").write_text(compiled.model_dump_json(indent=2), encoding="utf-8")
    idx = rebuild_output_index(tmp_path)
    assert len(idx.lessons) == 1
    assert idx.lessons[0].id == "cafe_01"
    assert idx.lessons[0].category == "旅遊日語"
    assert idx.lessons[0].podcast_audio == ""
    assert idx.lessons[0].duration_ms == 0


def test_multi_file_merge_and_category_inference(tmp_path: Path) -> None:
    in_root = tmp_path / "input"
    unit_dir = in_root / "校園生活" / "01_下課閒聊"
    unit_dir.mkdir(parents=True)
    f1 = unit_dir / "01_對話A.txt"
    f2 = unit_dir / "02_對話B.txt"
    f1.write_text(
        "# 標題：教室裡\n"
        "001｜翔太日文：今日テストだ。假名：きょうてすとだ。中文：今天有考試。\n"
        "- 📖 文法單元：U13 名詞與の\n",
        encoding="utf-8",
    )
    f2.write_text(
        "001｜美咲日文：本当？假名：ほんとう？中文：真的嗎？\n"
        "002｜翔太日文：うん。假名：うん。中文：嗯。\n",
        encoding="utf-8",
    )

    merged = parse_lesson_files([unit_dir], block_size=2, input_root=in_root)
    assert merged.category == "校園生活"
    assert merged.title == "01_下課閒聊"
    assert merged.lesson_id == "校園生活__01_下課閒聊"
    assert len(merged.blocks) == 2

    all_lines = [ln for b in merged.blocks for ln in b.dialogue_lines]
    assert [ln.line_id for ln in all_lines] == ["001", "002", "003"]
    assert [ln.section for ln in all_lines] == ["教室裡", "02_對話B", "02_對話B"]
    assert all_lines[0].grammar_refs == ["U13"]
    assert {s.t: s.r for s in all_lines[0].ruby_segments if s.r} == {"今日": "きょう"}

    single_cat = in_root / "校園生活" / "02_社團活動.txt"
    single_cat.write_text(
        "# 小節：社團招新\n"
        "001｜美咲日文：行こう！假名：いこう！中文：走吧！\n",
        encoding="utf-8",
    )
    single_parsed = parse_lesson_files([single_cat], input_root=in_root)
    assert single_parsed.category == "校園生活"
    assert single_parsed.title == "02_社團活動"
    assert single_parsed.lesson_id == "校園生活__02_社團活動"
    assert single_parsed.blocks[0].dialogue_lines[0].section == "社團招新"


def test_structured_grammar_blocks_from_sample_and_explicit() -> None:
    lesson = parse_lesson_file(SAMPLE_PATH, block_size=3)
    line1, line2 = lesson.blocks[0].dialogue_lines

    assert [g.refs for g in line1.grammar] == [["U13"], ["U17"], ["U06"]]
    assert line1.grammar[0].point.startswith("今日の授業")
    assert line1.grammar[1].explain.endswith("。")

    assert [g.refs for g in line2.grammar] == [["U03"], ["U06"], ["U13"]]
    assert line2.grammar[2].point.startswith("今日 與 の")

    explicit = parse_lesson_text(
        "001｜翔太日文：走らせる。假名：はしらせる。中文：讓跑。\n"
        "- 🔍 文法：使役形（走る）｜五段動詞走る去掉う改あ段＋せる變成走らせる。 [U31]\n"
        "- 🔍 文法：句尾語氣｜常體句尾直接斷言。 [U32, U06]\n"
    )
    g_items = explicit.blocks[0].dialogue_lines[0].grammar
    assert len(g_items) == 2
    assert g_items[0].point == "使役形（走る）"
    assert g_items[0].refs == ["U31"]
    assert g_items[1].refs == ["U32", "U06"]


def test_parse_notebooklm_markdown_and_multiline_format() -> None:
    nb_md = """### 🎬 第 1 輪：週五放學後的教室
> **人物設定**：**翔太** 與 **美咲** 是高中同學。

---

#### 📍 段落一：放學收拾書包（001～020）

> **001｜翔太**
> **日文**：ふぅ、今日の授業もやっと終わったね！
> **假名**：ふぅ、きょうの じゅぎょうも やっと おわったね！
> **中文**：呼——，今天的課也終於結束了呢！
> * 🔍 **文法簡析**：`今日の授業` 用 `の` 連接名詞；`終わった` 為動詞過去式。
> * 📖 **文法單元**：`U13 名詞與の`、`U17 動詞過去式`
> * 📝 **使用單字**：`今日`（きょう／今天）[N5]、`やっと`（／終於）[N4]

---

097｜翔太
日文：うん！あ、階段を降りるとき、気をつけてね。荷物が重そうだから。
假名：うん！あ、かいだんを おりるとき、きを つけてね。にもつが おもそうだから。
中文：嗯！啊，下樓梯的時候要小心喔。因為妳的行李看起來很重。
🔍 文法簡析：降りるとき（動詞原形＋とき 表「…的時候」）；重そう（い形容詞去い＋そう 表「看起來很…」）。
📖 文法單元：U35 動作時點（とき）、U38 推量（そう 外觀推測）
📝 使用單字：階段（かいだん／樓梯）[N5]、降りる（おりる／下去）[N5]
"""
    parsed = parse_lesson_text(nb_md)
    assert parsed.title == "第 1 輪：週五放學後的教室"
    lines = [ln for b in parsed.blocks for ln in b.dialogue_lines]
    assert len(lines) == 2
    assert lines[0].section == "段落一：放學收拾書包（001～020）"
    assert lines[0].grammar[0].point == "今日の授業（名詞與の）"
    assert {s.t: s.r for s in lines[1].ruby_segments if s.r} == {
        "階段": "かいだん", "降": "お", "気": "き", "荷物": "にもつ", "重": "おも"
    }
    assert lines[1].grammar[0].point == "降りるとき（動作時點・とき）"
    assert lines[1].grammar[0].explain == "動詞原形＋とき 表「…的時候」。"
    assert lines[1].grammar[1].point == "重そう（推量・そう 外觀推測）"
    assert lines[1].grammar[1].explain == "い形容詞去い＋そう 表「看起來很…」。"

    with pytest.raises(ValueError, match="098.*缺少：中文"):
        parse_lesson_text("098｜美咲\n日文：ありがとう。\n假名：ありがとう。\n")


def test_parse_nested_grammar_sub_bullets() -> None:
    nested_md = """> **100｜美咲**
> **日文**：わあ、ありがとう！じゃあ、お願いしてもいい？これで安心して降りられるよ！
> **假名**：わあ、ありがとう！じゃあ、おねがいしても いい？これで あんしんして おりられるよ！
> **中文**：哇，謝謝你！那可以拜託你嗎？這樣就能安心下樓了喔！
> * 🔍 **文法簡析**：
>   * **點A（てもいい）**：詢問許可；常見口語用法。
>   * **點B（可能形）**：表示能力或可能性。
> * 📖 **文法單元**：`U01 て形（許可）`、`U08 動詞變形（可能形）`
> * 📝 **使用單字**：`お願い`（おねがい／拜託）[N4]
"""
    parsed = parse_lesson_text(nested_md)
    line = parsed.blocks[0].dialogue_lines[0]
    assert len(line.grammar) == 2
    assert line.grammar[0].point == "點A（てもいい）"
    assert line.grammar[0].explain == "詢問許可；常見口語用法。"
    assert line.grammar[0].refs == ["U01"]
    assert line.grammar[1].point == "點B（可能形）"
    assert line.grammar[1].explain == "表示能力或可能性。"
    assert line.grammar[1].refs == ["U08"]


def test_edge_jp_defaults_and_zero_voicevox_init(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for var in (
        "EDGE_JP_VOICE_SHOTA",
        "EDGE_JP_VOICE_MISAKI",
        "EDGE_JP_VOICE_INSTRUCTOR",
        "EDGE_JP_VOICE_DEFAULT",
    ):
        monkeypatch.delenv(var, raising=False)
    voices = resolve_edge_jp_voices()
    assert voices["翔太"] == ("ja-JP-KeitaNeural", "+0%")
    assert voices["美咲"] == ("ja-JP-NanamiNeural", "+0%")
    assert voices["店員"] == ("ja-JP-NanamiNeural", "+0%")
    assert voices["翔太媽媽"] == ("ja-JP-NanamiNeural", "-4%")
    assert voices["美咲媽媽"] == ("ja-JP-NanamiNeural", "-4%")

    # 確認劇情銜接前言列會自動略過
    with_intro = parse_lesson_text(
        "### 🎬 第 2 輪\n"
        "> **劇情銜接**：延續上一輪對話。\n"
        "---\n"
        "101｜翔太日文：着いたね。假名：ついたね。中文：到了呢。\n"
    )
    assert len(with_intro.blocks[0].dialogue_lines) == 1

    monkeypatch.setenv("EDGE_JP_VOICE_SHOTA", "ja-JP-NanamiNeural")
    overridden = resolve_edge_jp_voices()
    assert overridden["翔太"] == ("ja-JP-NanamiNeural", "+0%")

    assert format_edge_rate(1.0) == "+0%"
    assert format_edge_rate(0.85) == "-15%"
    assert format_edge_rate(0.90) == "-10%"

    backend = DualTTSBackend(jp_backend="edge", cache_dir=tmp_path)
    asyncio.run(backend.initialize())
    assert backend.jp_backend == "edge"
    assert backend.speaker_ids == {}


def test_lint_grammar_quality_flags_thin_explanations() -> None:
    thin = parse_lesson_text(
        "001｜翔太日文：行った。假名：いった。中文：去了。\n"
        "- 🔍 文法簡析：行った（動詞過去式）\n"
        "- 📖 文法單元：U17 動詞過去式\n"
    )
    assert any("過於簡略" in w for w in lint_grammar_quality(thin))

    rich = parse_lesson_text(
        "001｜翔太日文：待ってた。假名：まってた。中文：我一直在等。\n"
        "- 🔍 文法：〜てた（口語縮約：〜ていた）｜待つ→待って（て形）＋いた→待っていた，口語省略い變成「待ってた」，表示一直在等的過去持續狀態。 [U40, U17]\n"
    )
    assert lint_grammar_quality(rich) == []


def test_state_tracking_scan_duplicate_skip_and_change(tmp_path: Path) -> None:
    in_root = tmp_path / "input"
    cat_dir = in_root / "校園生活"
    cat_dir.mkdir(parents=True)
    state_path = tmp_path / "state.json"

    # 模擬已歸檔＋文法重寫後的課程
    processed_file = cat_dir / "01_放學後.txt"
    processed_file.write_text("重寫文法後的內容\n", encoding="utf-8")
    raw_orig_file = tmp_path / "orig_raw.txt"
    raw_orig_file.write_text("NotebookLM 原始內容\n", encoding="utf-8")
    raw_md5 = md5_of(raw_orig_file)

    record_state_entry(
        state_path=state_path,
        key="校園生活/01_放學後.txt",
        processed_path=processed_file,
        lesson_id="校園生活__01_放學後",
        category="校園生活",
        title="放學後",
        original_name="sample.txt",
        raw_md5=raw_md5,
    )

    # 1. 全新狀態：無新檔、1 略過
    r1 = scan_input_dir(in_root, state_path)
    assert r1["categories"] == ["校園生活"]
    assert r1["new_root"] == []
    assert r1["duplicate_root"] == []
    assert r1["changed"] == []
    assert len(r1["skipped"]) == 1
    assert "全部已是最新" in format_scan_report(r1)

    # 2. 使用者再丟一份原始內容相同的檔到 input/ 根目錄 → 應識別為重複檔
    dup_drop = in_root / "又貼一次.txt"
    dup_drop.write_text("NotebookLM 原始內容\n", encoding="utf-8")
    # 3. 使用者再丟一份全新的 .md 檔 → 應識別為待處理新檔
    new_drop = in_root / "咖啡廳閒聊.md"
    new_drop.write_text("全新咖啡廳對話\n", encoding="utf-8")

    r2 = scan_input_dir(in_root, state_path)
    assert [x["path"] for x in r2["new_root"]] == ["咖啡廳閒聊.md"]
    assert len(r2["duplicate_root"]) == 1
    assert r2["duplicate_root"][0]["matched_key"] == "校園生活/01_放學後.txt"
    assert r2["duplicate_root"][0]["matched_by"] == "raw_md5"

    # 4. 使用者手動修改既有已歸檔檔案 → 應識別為 changed
    processed_file.write_text("重寫文法後的內容（手動微調）\n", encoding="utf-8")
    r3 = scan_input_dir(in_root, state_path)
    assert [x["path"] for x in r3["changed"]] == ["校園生活/01_放學後.txt"]
    assert r3["skipped"] == []

    # 5. state.json 內保留了原始檔名與 raw_md5
    st = load_state(state_path)
    assert st["校園生活/01_放學後.txt"]["original_name"] == "sample.txt"
    assert st["校園生活/01_放學後.txt"]["raw_md5"] == raw_md5


def test_tags_parsing_override_and_natural_index_sort(tmp_path: Path) -> None:
    parsed = parse_lesson_text(
        "# 分類：翔太與美咲的日常\n"
        "# 標題：01 放學後\n"
        "# 標籤：校園生活, 超商購物、校園生活\n"
        "001｜翔太日文：帰ろう。假名：かえろう。中文：回去吧。\n"
    )
    assert parsed.category == "翔太與美咲的日常"
    assert parsed.title == "01 放學後"
    assert parsed.tags == ["校園生活", "超商購物"]

    # CLI/參數顯式 tags 應覆蓋檔頭標籤
    src = tmp_path / "ep.txt"
    src.write_text(
        "# 標籤：舊標籤\n"
        "001｜翔太日文：行こう。假名：いこう。中文：走吧。\n",
        encoding="utf-8",
    )
    overridden = parse_lesson_file(src, tags=["美食餐廳", "休閒娛樂"])
    assert overridden.tags == ["美食餐廳", "休閒娛樂"]

    # rebuild_output_index 應保留 tags 且自然排序（01, 02, 10，未分類置後）
    for slug, cat, title, tags in [
        ("sample_lesson", "未分類", "sample_lesson", []),
        ("日常__10_第十集", "日常", "10 第十集", ["日常生活"]),
        ("日常__02_第二集", "日常", "02 第二集", ["購物逛街"]),
        ("日常__01_第一集", "日常", "01 第一集", ["校園生活"]),
    ]:
        d = tmp_path / slug
        d.mkdir()
        c = CompiledLesson(
            id=slug,
            category=cat,
            title=title,
            tags=tags,
            speakers=["翔太"],
            lines=[
                CompiledLine(
                    line_id="001",
                    speaker="翔太",
                    jp_text="はい。",
                    kana_text="はい。",
                    cn_text="好的。",
                    block_id=1,
                    line_audio="lines/001.mp3",
                )
            ],
        )
        (d / "lesson.json").write_text(c.model_dump_json(indent=2), encoding="utf-8")

    idx = rebuild_output_index(tmp_path)
    assert [x.id for x in idx.lessons] == [
        "日常__01_第一集",
        "日常__02_第二集",
        "日常__10_第十集",
        "sample_lesson",
    ]
    assert idx.lessons[0].tags == ["校園生活"]
    assert idx.lessons[1].tags == ["購物逛街"]


def test_intro_clean_speaker_and_smart_ruby_alignment() -> None:
    md = (
        "### ✈️ 旅遊系列\n"
        "> **背景設定**：長大後的翔太去日本獨旅。\n"
        "> **詞彙與文法規範**：對齊官方字庫。\n"
        "---\n"
        "> **0300｜（翌日清晨，手機鬧鐘響起）翔太（半夢半醒按下鬧鐘）**\n"
        "> **日文**：えーと、「Suica」で第2ターミナルの1番線に行こう。\n"
        "> **假名**：えーと、すいかで だいに たーみなるの いちばんせんに いこう。\n"
        "> **中文**：嗯，用 Suica 去第 2 航廈的 1 號月台吧。\n"
    )
    parsed = parse_lesson_text(md)
    ln = parsed.blocks[0].dialogue_lines[0]
    assert ln.speaker == "翔太"
    ruby_map = {s.t: s.r for s in ln.ruby_segments if s.r}
    assert ruby_map == {"第2": "だいに", "1番線": "いちばんせん", "行": "い"}
    assert any(s.t == "Suica" and s.r is None for s in ln.ruby_segments)
    assert len(ln.ruby_segments) > 1

    segs_atm = build_ruby_segments(
        "すみません、近くに ATM はありますか？",
        "すみません、ちかくに えーてぃーえむは ありますか？",
    )
    assert {s.t: s.r for s in segs_atm if s.r} == {"近": "ちか"}
    assert any("ATM" in s.t and s.r is None for s in segs_atm)


def test_vocab_matcher_og_homophones_and_enrich(tmp_path: Path) -> None:
    matcher = VocabMatcher()

    def matched_words(jp: str) -> set[str]:
        return {matcher.by_id[i]["kanji"] for i in matcher.match_line_vocab_ids(jp)}

    # お/ご 前綴名詞正確對應
    og_hits = matched_words("お風呂に入って、お土産とお菓子とお祭りのお守りを買う。")
    assert {"お風呂", "お土産", "お菓子", "お祭り", "お守り"}.issubset(og_hits)

    # 嚴格詞性過濾：避免同音誤配（すみません≠棲む、いい≠宵）
    assert "棲む" not in matched_words("すみません、いいですか？")
    assert "宵" not in matched_words("いい天気だね。")
    assert "良い" in matched_words("いい天気だね。")

    # 既有詞條於 0108 皆可命中（含 含まれてる -> 含む；暗証番号 以完整複合詞優先匹配）
    line_0108 = "あ、すでにオンライン決済されてますね！ドミトリーの暗証番号はこちらのメモに含まれてるので、確認してください。"
    h0108 = matched_words(line_0108)
    assert {"すでに", "オンライン", "決済", "ドミトリー", "暗証番号", "含む", "こちら", "メモ"}.issubset(h0108)
    assert "棲む" not in h0108

    # enrich_lesson_file 僅更新 auto_vocab_ids，不動 line_audio
    lesson = CompiledLesson(
        id="t_enrich",
        category="測試",
        title="測試單元",
        speakers=["翔太"],
        lines=[
            CompiledLine(
                line_id="001",
                speaker="翔太",
                jp_text="いい天気だね。お風呂に入ろう。",
                kana_text="いいてんきだね。おふろにはいろう。",
                cn_text="天氣真好。去泡澡吧。",
                block_id=1,
                line_audio="lines/001.mp3",
            )
        ],
    )
    lp = tmp_path / "lesson.json"
    lp.write_text(lesson.model_dump_json(indent=2), encoding="utf-8")
    n_lines, n_hits = enrich_lesson_file(lp, matcher=matcher)
    assert n_lines == 1
    assert n_hits >= 3
    reloaded = CompiledLesson.model_validate_json(lp.read_text(encoding="utf-8"))
    assert reloaded.lines[0].line_audio == "lines/001.mp3"
    assert "N5_213" in reloaded.lines[0].auto_vocab_ids
    assert "N5_159" in reloaded.lines[0].auto_vocab_ids


def test_nested_parens_speaker_and_editorial_note_skip() -> None:
    md = (
        "### 🎬 第 19 輪\n"
        "#### 📍 段落一：河口湖\n"
        "*(註：此處為編註說明，應自動略過)*\n"
        "> **1819｜翔太**（走上階梯，門口擺著「卡奇卡奇山（カチカチ山）」的立牌）\n"
        "> **日文**：いい景色だね。\n"
        "> **假名**：いい けしきだね。\n"
        "> **中文**：風景真好。\n"
        "---\n"
        "> **1900｜旁白（第 20 輪預告）**（隔天清晨（晴天），準備出發）\n"
        "> **日文**：また明日！\n"
        "> **假名**：また あした！\n"
        "> **中文**：明天見！\n"
    )
    parsed = parse_lesson_text(md)
    lines = [ln for b in parsed.blocks for ln in b.dialogue_lines]
    assert [ln.speaker for ln in lines] == ["翔太", "旁白"]
    assert [ln.line_id for ln in lines] == ["1819", "1900"]
