"""CLI 入口：支援單／多檔解析（--parse）與單課／全部課程編譯（--compile）。"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.models import LessonScript, RawLesson
from src.parser import (
    expand_input_paths,
    infer_lesson_metadata,
    lint_grammar_quality,
    parse_lesson_files,
    parse_tags_str,
)
from src.stage2_compile import compile_dialogue_only, compile_lesson, enrich_all_lessons, rebuild_output_index
from src.state import (
    DEFAULT_INPUT_ROOT,
    DEFAULT_STATE_PATH,
    format_scan_report,
    format_status_report,
    load_state,
    record_state_entry,
    scan_input_dir,
)
from src.tts_backends import DualTTSBackend


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="macOS ARM64 零 API Key 混合雙引擎日語教學音訊管線"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scan", action="store_true", help="掃描 input/ 與 state.json，列出新檔、重複檔、異動檔與已略過檔")
    mode.add_argument("--status", action="store_true", help="顯示 state.json 內所有已記錄的對話教材")
    mode.add_argument("--record-state", action="store_true", help="將已完成編譯的 --input 檔案寫入／更新 state.json")
    mode.add_argument("--parse", action="store_true", help="執行 Step 1：解析單一或多個教材文本並產出 raw_blocks.json")
    mode.add_argument("--compile", action="store_true", help="執行編譯：預設為純對話單句 MP3（加 --with-podcast 才併編 Podcast）")
    mode.add_argument("--enrich-vocab", action="store_true", help="依最新 vocab_*.js 原地補齊 lesson.json 的 auto_vocab_ids（不重錄任何 MP3）")

    parser.add_argument("--input-root", type=Path, default=DEFAULT_INPUT_ROOT, help="--scan / --record-state 的輸入根目錄（預設 input）")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_PATH, help="狀態追蹤檔路徑（預設 state.json）")
    parser.add_argument("--raw-md5", default="", help="搭配 --record-state：記錄原始未重寫檔的 MD5（防重複丟檔）")
    parser.add_argument("--original-name", default="", help="搭配 --record-state：記錄重新命名前的原始檔名")

    parser.add_argument("--with-podcast", action="store_true", help="搭配 --compile：改用 lesson_script.json 同時編譯整課 Podcast MP3")
    parser.add_argument("--all", action="store_true", help="搭配 --compile：編譯 output/ 內所有已解析的課程")
    parser.add_argument("--lesson", default=None, help="課程代號（決定 output/<lesson>/ 目錄名稱；未指定時自動由輸入路徑推導）")
    parser.add_argument("--category", default=None, help="搭配 --parse：覆蓋劇情名稱（如「翔太與美咲的日常」）")
    parser.add_argument("--title", default=None, help="搭配 --parse：覆蓋單元標題")
    parser.add_argument("--tags", default="", help="搭配 --parse / --record-state：單元標籤（逗號或頓號分隔，如「校園生活,超商購物」）")
    parser.add_argument(
        "--input",
        nargs="+",
        type=Path,
        default=[Path("input/sample_lesson.txt")],
        help="輸入 .txt 檔案或資料夾（支援萬用字元如 input/校園生活/01_下課閒聊/*.txt）",
    )
    parser.add_argument("--output", type=Path, default=None, help="--parse 輸出 JSON 路徑（預設 output/<lesson>/raw_blocks.json）")
    parser.add_argument("--block-size", type=int, default=3, help="每個 Block 包含的句子數（預設 3）")

    parser.add_argument("--script", type=Path, default=None, help="Podcast 劇本 JSON 路徑（預設 output/<lesson>/lesson_script.json）")
    parser.add_argument("--output-mp3", type=Path, default=None, help="Podcast MP3 路徑（預設 output/<lesson>/final_lesson.mp3）")
    parser.add_argument("--output-timestamps", type=Path, default=None, help="Podcast 時間軸 JSON 路徑（預設 output/<lesson>/timestamps.json）")
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache_audio"), help="FLAC 內容定址快取目錄")
    parser.add_argument(
        "--jp-backend",
        choices=["edge", "voicevox"],
        default=os.getenv("JP_TTS_BACKEND", "edge"),
        help="日文對話語音後端（預設 edge：免安裝 Edge TTS；voicevox：需自行啟動本地 ENGINE）",
    )
    parser.add_argument(
        "--voicevox-url",
        default=os.getenv("VOICEVOX_URL", "http://127.0.0.1:50021"),
        help="本地 VOICEVOX Engine URL（僅於 --jp-backend voicevox 時使用）",
    )
    return parser


def resolve_parse_output(
    lesson: str | None,
    inputs: Path | list[Path],
    output_path: Path | None,
) -> tuple[str, Path]:
    paths = [inputs] if isinstance(inputs, Path) else list(inputs)
    if lesson:
        slug = lesson
    else:
        try:
            expanded = expand_input_paths(paths)
            _, _, slug = infer_lesson_metadata(expanded)
        except ValueError:
            slug = paths[0].stem
    return slug, output_path or (Path("output") / slug / "raw_blocks.json")


def resolve_compile_paths(
    lesson: str | None,
    script_path: Path | None,
    output_mp3: Path | None,
    output_timestamps: Path | None,
) -> tuple[str, Path, Path, Path]:
    if lesson:
        slug = lesson
    elif script_path and script_path.parent.name not in ("", ".", "output"):
        slug = script_path.parent.name
    else:
        slug = "sample_lesson"

    lesson_dir = Path("output") / slug
    return (
        slug,
        script_path or (lesson_dir / "lesson_script.json"),
        output_mp3 or (lesson_dir / "final_lesson.mp3"),
        output_timestamps or (lesson_dir / "timestamps.json"),
    )


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_arg_parser().parse_args(argv)

    if args.scan:
        try:
            result = scan_input_dir(input_root=args.input_root, state_path=args.state_file)
        except Exception as exc:
            print(f"❌ 掃描失敗：{exc}", file=sys.stderr)
            return 1
        print(format_scan_report(result))
        return 0

    if args.status:
        try:
            state = load_state(args.state_file)
        except Exception as exc:
            print(f"❌ 讀取狀態檔失敗：{exc}", file=sys.stderr)
            return 1
        print(format_status_report(state))
        return 0

    if args.record_state:
        try:
            expanded = expand_input_paths(args.input)
            root_resolved = args.input_root.resolve()
            for fpath in expanded:
                resolved = fpath.resolve()
                try:
                    rel_key = resolved.relative_to(root_resolved).as_posix()
                except ValueError:
                    rel_key = fpath.as_posix()
                entry = record_state_entry(
                    state_path=args.state_file,
                    key=rel_key,
                    processed_path=fpath,
                    lesson_id=args.lesson or "",
                    category=args.category or "",
                    title=args.title or "",
                    tags=parse_tags_str(args.tags) if args.tags else None,
                    original_name=args.original_name if len(expanded) == 1 else "",
                    raw_md5=args.raw_md5 if len(expanded) == 1 else "",
                )
                print(
                    f"✅ 已記錄狀態：{rel_key} → {entry['lesson_id']}（processed_md5={entry['processed_md5'][:8]}）"
                )
        except Exception as exc:
            print(f"❌ 記錄狀態失敗：{exc}", file=sys.stderr)
            return 1
        return 0

    if args.parse:
        try:
            slug, out_path = resolve_parse_output(args.lesson, args.input, args.output)
            raw_lesson = parse_lesson_files(
                args.input,
                block_size=args.block_size,
                lesson_id=slug,
                category=args.category or "",
                title=args.title or "",
                tags=parse_tags_str(args.tags) if args.tags else None,
            )
        except Exception as exc:
            print(f"❌ 解析失敗：{exc}", file=sys.stderr)
            return 1

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(raw_lesson.model_dump_json(indent=2) + "\n", encoding="utf-8")
        total_lines = sum(len(b.dialogue_lines) for b in raw_lesson.blocks)
        print(
            f"✅ 已解析 [{raw_lesson.category}] {raw_lesson.title}（{total_lines} 句，{len(raw_lesson.blocks)} 個 Block）→ {out_path}"
        )
        warns = lint_grammar_quality(raw_lesson)
        if warns:
            print(f"⚠️ 文法講解品質警告 {len(warns)} 則（對照歌詞學習標準，請依 SKILL.md 補強後重跑 --parse）：")
            for w in warns[:40]:
                print(f"  - {w}")
            if len(warns) > 40:
                print(f"  …另有 {len(warns) - 40} 則")
        else:
            print("✅ 文法講解品質健檢通過")
        return 0

    if args.enrich_vocab:
        try:
            results = enrich_all_lessons(Path("output"), lesson_slug=args.lesson)
        except Exception as exc:
            print(f"❌ 單字關聯補齊失敗：{exc}", file=sys.stderr)
            return 1
        total_lines = sum(n for _, n, _ in results)
        total_hits = sum(m for _, _, m in results)
        print(f"✅ 已補齊 {len(results)} 課・{total_lines} 句・共 {total_hits} 筆 auto_vocab_ids（未重錄任何 MP3）")
        return 0

    if args.all and not args.with_podcast:
        raw_files = sorted(Path("output").glob("*/raw_blocks.json"))
        if not raw_files:
            print("❌ output/ 內找不到任何 raw_blocks.json，請先執行 --parse。", file=sys.stderr)
            return 1
        try:
            backend = DualTTSBackend(
                voicevox_url=args.voicevox_url,
                cache_dir=args.cache_dir,
                jp_backend=args.jp_backend,
            )

            async def run_all() -> list[tuple[str, int]]:
                done: list[tuple[str, int]] = []
                for rp in raw_files:
                    raw_lesson = RawLesson.model_validate_json(rp.read_text(encoding="utf-8"))
                    c = await compile_dialogue_only(
                        raw_lesson=raw_lesson,
                        backend=backend,
                        lesson_dir=rp.parent,
                        lesson_id=rp.parent.name,
                    )
                    done.append((c.id, len(c.lines)))
                return done

            results = asyncio.run(run_all())
            index = rebuild_output_index(Path("output"))
        except Exception as exc:
            print(f"❌ 批次編譯失敗：{exc}", file=sys.stderr)
            return 1

        print(f"✅ 已批次編譯 {len(results)} 課（總目錄共 {len(index.lessons)} 課）：" + ", ".join(f"{s}({n}句)" for s, n in results))
        return 0

    slug, script_path, mp3_path, ts_path = resolve_compile_paths(
        args.lesson, args.script, args.output_mp3, args.output_timestamps
    )
    lesson_dir = mp3_path.parent

    if not args.with_podcast:
        raw_path = lesson_dir / "raw_blocks.json"
        if not raw_path.exists():
            print(f"❌ 找不到解析檔案：{raw_path}（請先執行 --parse）", file=sys.stderr)
            return 1
        try:
            raw_lesson = RawLesson.model_validate_json(raw_path.read_text(encoding="utf-8"))
            backend = DualTTSBackend(
                voicevox_url=args.voicevox_url,
                cache_dir=args.cache_dir,
                jp_backend=args.jp_backend,
            )
            compiled = asyncio.run(
                compile_dialogue_only(
                    raw_lesson=raw_lesson,
                    backend=backend,
                    lesson_dir=lesson_dir,
                    lesson_id=slug,
                )
            )
            index = rebuild_output_index(lesson_dir.parent)
        except Exception as exc:
            print(f"❌ 對話音訊編譯失敗：{exc}", file=sys.stderr)
            return 1

        print(
            f"✅ 對話單句編譯完成（[{compiled.category}] {slug}，共 {len(compiled.lines)} 句，目錄共 {len(index.lessons)} 課）→ {lesson_dir / 'lesson.json'}"
        )
        return 0

    if not script_path.exists():
        print(f"❌ 找不到劇本檔案：{script_path}（請先完成 Step 2）", file=sys.stderr)
        return 1

    try:
        script = LessonScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        backend = DualTTSBackend(
            voicevox_url=args.voicevox_url,
            cache_dir=args.cache_dir,
            jp_backend=args.jp_backend,
        )
        timeline = asyncio.run(
            compile_lesson(
                script=script,
                backend=backend,
                output_mp3=mp3_path,
                output_timestamps=ts_path,
                lesson_id=slug,
            )
        )
        index = rebuild_output_index(lesson_dir.parent)
    except Exception as exc:
        print(f"❌ 音訊編譯失敗：{exc}", file=sys.stderr)
        return 1

    print(
        f"✅ 音訊編譯完成（課程 {slug}，總長度 {timeline.total_duration_ms} ms，共 {len(timeline.lines)} 句，目錄共 {len(index.lessons)} 課）→ {mp3_path} / {ts_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
