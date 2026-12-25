"""確定性音訊狀態機、行內日文防呆標籤清理、單句 MP3 與多課程索引建構器。"""

import asyncio
import datetime
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Literal

from .models import (
    CompiledLesson,
    CompiledLine,
    LessonIndex,
    LessonIndexItem,
    LessonScript,
    LineTimestamp,
    RawLesson,
    TimelineOutput,
    TimeRange,
)
from .parser import build_ruby_segments
from .tts_backends import DualTTSBackend, SAMPLE_RATE, run_subprocess
from .vocab_matcher import VocabMatcher, get_default_matcher

JP_TAG_SPLIT_RE = re.compile(r"(<jp>.*?</jp>)", re.DOTALL)
BARE_KANA_RE = re.compile(r"([\u3040-\u309F\u30A0-\u30FFー]+)")
MEANINGFUL_TEXT_RE = re.compile(r"[\w\u4e00-\u9fff\u3040-\u30ff]", re.UNICODE)


def sanitize_inline_jp_tags(text: str) -> str:
    """掃描 <jp>...</jp> 以外的文字，若出現裸露平假名或片假名則自動補上 <jp>...</jp> 標籤。"""
    parts = JP_TAG_SPLIT_RE.split(text)
    sanitized: list[str] = []
    for part in parts:
        if not part:
            continue
        if part.startswith("<jp>") and part.endswith("</jp>"):
            sanitized.append(part)
        else:
            sanitized.append(BARE_KANA_RE.sub(r"<jp>\1</jp>", part))
    return "".join(sanitized)


def split_podcast_tokens(text: str) -> list[tuple[Literal["zh", "jp"], str]]:
    """先行套用防呆補標籤，再依 <jp>...</jp> 切分中／日文 Token，並過濾純標點空段。"""
    safe_text = sanitize_inline_jp_tags(text)
    tokens: list[tuple[Literal["zh", "jp"], str]] = []
    for part in JP_TAG_SPLIT_RE.split(safe_text):
        if not part:
            continue
        if part.startswith("<jp>") and part.endswith("</jp>"):
            inner = part[4:-5].strip()
            if inner:
                tokens.append(("jp", inner))
        else:
            seg = part.strip()
            if seg and MEANINGFUL_TEXT_RE.search(seg):
                tokens.append(("zh", seg))
    return tokens


class TimelineAccumulator:
    """累加每個音訊片段的精確毫秒數，避免逐段四捨五入累積誤差。"""

    def __init__(self) -> None:
        self.cursor_ms: float = 0.0
        self.segments: list[Path] = []

    def add(self, path: Path, duration_ms: float) -> None:
        self.segments.append(path)
        self.cursor_ms += duration_ms

    def mark(self) -> int:
        return round(self.cursor_ms)


async def probe_duration_ms(audio_path: Path) -> float:
    """呼叫 ffprobe 精準測量單一音訊檔的實際毫秒長度。"""
    ffprobe_path = shutil.which("ffprobe") or "ffprobe"
    out = await run_subprocess(
        [
            ffprobe_path,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
    )
    return float(out.strip()) * 1000.0


def _natural_index_key(item: LessonIndexItem) -> tuple:
    cat_key = tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", item.category))
    id_key = tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", item.id))
    return (1 if item.category == "未分類" else 0, cat_key, id_key)


def rebuild_output_index(output_root: Path) -> LessonIndex:
    """掃描 output/*/lesson.json，重建 output/index.json 課程總目錄（依劇情與單元編號自然排序）。"""
    items: list[LessonIndexItem] = []
    if output_root.is_dir():
        for lesson_json in sorted(output_root.glob("*/lesson.json")):
            lesson_dir = lesson_json.parent
            compiled = CompiledLesson.model_validate_json(lesson_json.read_text(encoding="utf-8"))
            mtime = datetime.datetime.fromtimestamp(lesson_json.stat().st_mtime).isoformat(timespec="seconds")
            items.append(
                LessonIndexItem(
                    id=compiled.id,
                    category=compiled.category,
                    title=compiled.title,
                    tags=compiled.tags,
                    speakers=compiled.speakers,
                    line_count=len(compiled.lines),
                    duration_ms=compiled.total_duration_ms,
                    updated_at=mtime,
                    lesson_file=f"{lesson_dir.name}/lesson.json",
                    podcast_audio=f"{lesson_dir.name}/{compiled.podcast_audio}" if compiled.podcast_audio else "",
                )
            )

    items.sort(key=_natural_index_key)
    index = LessonIndex(lessons=items)
    output_root.mkdir(parents=True, exist_ok=True)
    (output_root / "index.json").write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return index


async def compile_dialogue_only(
    raw_lesson: RawLesson,
    backend: DualTTSBackend,
    lesson_dir: Path,
    lesson_id: str | None = None,
) -> CompiledLesson:
    """純對話編譯模式：生成每句對話的單句 MP3（lines/<line_id>.mp3）與 lesson.json，不含 Podcast。"""
    await backend.initialize()
    lesson_dir.mkdir(parents=True, exist_ok=True)

    resolved_id = lesson_id or raw_lesson.lesson_id or lesson_dir.name
    resolved_title = raw_lesson.title or resolved_id
    speakers: list[str] = []
    ordered_pairs: list[tuple[int, object]] = []
    for block in raw_lesson.blocks:
        for line in block.dialogue_lines:
            if line.speaker not in speakers:
                speakers.append(line.speaker)
            ordered_pairs.append((block.block_id, line))

    matcher = get_default_matcher()

    async def build_one(block_id: int, line: object) -> CompiledLine:
        flac_path = await backend.get_jp_tts(line.speaker, line.jp_text, speed=1.0)
        await backend.export_mp3(flac_path, lesson_dir / "lines" / f"{line.line_id}.mp3")
        ruby = line.ruby_segments or build_ruby_segments(line.jp_text, line.kana_text)
        auto_ids = matcher.match_line_vocab_ids(line.jp_text)
        return CompiledLine(
            line_id=line.line_id,
            speaker=line.speaker,
            jp_text=line.jp_text,
            kana_text=line.kana_text,
            cn_text=line.cn_text,
            grammar_notes=line.grammar_notes,
            grammar_refs=line.grammar_refs,
            grammar=line.grammar,
            ruby_segments=ruby,
            vocab_drills=line.vocab_drills,
            auto_vocab_ids=auto_ids,
            section=line.section,
            block_id=block_id,
            line_audio=f"lines/{line.line_id}.mp3",
            step_a=None,
            step_b=None,
        )

    compiled_lines = list(
        await asyncio.gather(*(build_one(bid, ln) for bid, ln in ordered_pairs))
    )

    compiled = CompiledLesson(
        id=resolved_id,
        category=raw_lesson.category,
        title=resolved_title,
        tags=raw_lesson.tags,
        speakers=speakers,
        total_duration_ms=0,
        podcast_audio="",
        lines=compiled_lines,
    )
    (lesson_dir / "lesson.json").write_text(compiled.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return compiled


async def compile_lesson(
    script: LessonScript,
    backend: DualTTSBackend,
    output_mp3: Path,
    output_timestamps: Path,
    lesson_id: str | None = None,
) -> TimelineOutput:
    """依據狀態機將 LessonScript 編譯為 MP3、單句 MP3、lesson.json 與 timestamps.json。"""
    await backend.initialize()
    silences = await backend.ensure_standard_silences()

    acc = TimelineAccumulator()
    duration_cache: dict[Path, float] = {}

    async def append_clip(clip_path: Path) -> None:
        if clip_path not in duration_cache:
            duration_cache[clip_path] = await probe_duration_ms(clip_path)
        acc.add(clip_path, duration_cache[clip_path])

    step_a_ranges: dict[str, TimeRange] = {}
    step_b_ranges: dict[str, TimeRange] = {}
    ordered_lines: list[tuple[int, object]] = []
    line_flacs: dict[str, Path] = {}

    for block_idx, block in enumerate(script.blocks):
        # 步驟 A：STATE_A_FULL_READING（自然完整朗讀）
        for line_idx, line in enumerate(block.dialogue_lines):
            ordered_lines.append((block.block_id, line))
            start_a = acc.mark()
            clip = await backend.get_jp_tts(line.speaker, line.jp_text, speed=1.0)
            line_flacs[line.line_id] = clip
            await append_clip(clip)
            end_a = acc.mark()
            step_a_ranges[line.line_id] = TimeRange(start_ms=start_a, end_ms=end_a)
            if line_idx < len(block.dialogue_lines) - 1:
                await append_clip(silences[400])

        # 過場：TRANSITION
        await append_clip(silences[1000])

        # 步驟 B：STATE_B_BREAKDOWN（逐句慢速重播 ＋ Podcast 講解 ＋ 單字跟讀迴圈）
        for line in block.dialogue_lines:
            start_b = acc.mark()

            # 1. 慢速重播
            slow_clip = await backend.get_jp_tts(line.speaker, line.jp_text, speed=0.85)
            await append_clip(slow_clip)
            await append_clip(silences[500])

            # 2. 雙主持 Podcast 拆解（緊湊切換節奏：turn 間 220ms、行內日文前後 50ms）
            for turn_idx, turn in enumerate(line.turns):
                if turn_idx > 0:
                    await append_clip(silences[220])
                for kind, content in split_podcast_tokens(turn.text):
                    if kind == "zh":
                        zh_clip = await backend.get_edge_tts(turn.host, content)
                        await append_clip(zh_clip)
                    else:
                        await append_clip(silences[50])
                        jp_clip = await backend.get_jp_tts("instructor", content, speed=0.90)
                        await append_clip(jp_clip)
                        await append_clip(silences[50])

            # 3. 確定性單字帶唸迴圈
            for vocab in line.vocab_drills:
                word_clip = await backend.get_jp_tts("instructor", vocab.word, speed=0.90)
                meaning_clip = await backend.get_edge_tts("Host B", vocab.meaning)
                await append_clip(word_clip)
                await append_clip(silences[700])
                await append_clip(word_clip)
                await append_clip(silences[300])
                await append_clip(meaning_clip)
                await append_clip(silences[500])

            end_b = acc.mark()
            step_b_ranges[line.line_id] = TimeRange(start_ms=start_b, end_ms=end_b)

        if block_idx < len(script.blocks) - 1:
            await append_clip(silences[1000])

    lesson_dir = output_mp3.parent
    lesson_dir.mkdir(parents=True, exist_ok=True)
    output_timestamps.parent.mkdir(parents=True, exist_ok=True)

    # 輸出每句獨立單句 MP3（lines/<line_id>.mp3）
    for _, line in ordered_lines:
        await backend.export_mp3(line_flacs[line.line_id], lesson_dir / "lines" / f"{line.line_id}.mp3")

    # ffmpeg concat list 寫入暫存檔後合併為 44.1kHz 192kbps CBR MP3
    fd_list, concat_list_name = tempfile.mkstemp(prefix="concat_", suffix=".txt", dir=lesson_dir)
    os.close(fd_list)
    concat_list_path = Path(concat_list_name)

    fd_mp3, tmp_mp3_name = tempfile.mkstemp(prefix="final_", suffix=".mp3", dir=lesson_dir)
    os.close(fd_mp3)
    tmp_mp3_path = Path(tmp_mp3_name)

    try:
        concat_entries = [
            "file '" + str(seg.resolve()).replace("'", "'\\''") + "'"
            for seg in acc.segments
        ]
        concat_list_path.write_text("\n".join(concat_entries) + "\n", encoding="utf-8")

        ffmpeg_path = shutil.which("ffmpeg") or "ffmpeg"
        await run_subprocess(
            [
                ffmpeg_path,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list_path),
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(tmp_mp3_path),
            ]
        )
        os.replace(tmp_mp3_path, output_mp3)
    except Exception:
        tmp_mp3_path.unlink(missing_ok=True)
        raise
    finally:
        concat_list_path.unlink(missing_ok=True)

    total_ms = acc.mark()
    timeline = TimelineOutput(
        total_duration_ms=total_ms,
        lines=[
            LineTimestamp(
                line_id=line.line_id,
                step_a=step_a_ranges[line.line_id],
                step_b=step_b_ranges[line.line_id],
            )
            for _, line in ordered_lines
        ],
    )
    output_timestamps.write_text(
        timeline.model_dump_json(indent=2) + "\n",
        encoding="utf-8",
    )

    matcher = get_default_matcher()
    resolved_id = lesson_id or script.lesson_id or lesson_dir.name
    resolved_title = script.title or resolved_id
    speakers: list[str] = []
    compiled_lines: list[CompiledLine] = []
    for block_id, line in ordered_lines:
        if line.speaker not in speakers:
            speakers.append(line.speaker)
        ruby = line.ruby_segments or build_ruby_segments(line.jp_text, line.kana_text)
        compiled_lines.append(
            CompiledLine(
                line_id=line.line_id,
                speaker=line.speaker,
                jp_text=line.jp_text,
                kana_text=line.kana_text,
                cn_text=line.cn_text,
                grammar_notes=line.grammar_notes,
                grammar_refs=line.grammar_refs,
                grammar=line.grammar,
                ruby_segments=ruby,
                vocab_drills=line.vocab_drills,
                auto_vocab_ids=matcher.match_line_vocab_ids(line.jp_text),
                section=line.section,
                block_id=block_id,
                line_audio=f"lines/{line.line_id}.mp3",
                step_a=step_a_ranges[line.line_id],
                step_b=step_b_ranges[line.line_id],
            )
        )

    compiled = CompiledLesson(
        id=resolved_id,
        category=script.category,
        title=resolved_title,
        tags=script.tags,
        speakers=speakers,
        total_duration_ms=total_ms,
        podcast_audio=output_mp3.name,
        lines=compiled_lines,
    )
    (lesson_dir / "lesson.json").write_text(compiled.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return timeline


def enrich_lesson_file(lesson_json: Path, matcher: VocabMatcher | None = None) -> tuple[int, int]:
    """原地更新單一 lesson.json 的 `auto_vocab_ids`（不重錄任何 MP3）。回傳 (總句數, 總匹配單字數)。"""
    active_matcher = matcher or get_default_matcher()
    compiled = CompiledLesson.model_validate_json(lesson_json.read_text(encoding="utf-8"))
    total_matches = 0
    for ln in compiled.lines:
        ln.auto_vocab_ids = active_matcher.match_line_vocab_ids(ln.jp_text)
        total_matches += len(ln.auto_vocab_ids)
    lesson_json.write_text(compiled.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return len(compiled.lines), total_matches


def enrich_all_lessons(
    output_root: Path,
    lesson_slug: str | None = None,
    matcher: VocabMatcher | None = None,
) -> list[tuple[str, int, int]]:
    """批次更新 output/*/lesson.json（或指定 --lesson）的 `auto_vocab_ids` 並重建 index.json。"""
    active_matcher = matcher or get_default_matcher()
    if lesson_slug:
        targets = [output_root / lesson_slug / "lesson.json"]
        if not targets[0].is_file():
            raise FileNotFoundError(f"找不到課程 JSON：{targets[0]}")
    else:
        targets = sorted(output_root.glob("*/lesson.json"))
    results: list[tuple[str, int, int]] = []
    for lp in targets:
        n_lines, n_matches = enrich_lesson_file(lp, matcher=active_matcher)
        results.append((lp.parent.name, n_lines, n_matches))
    rebuild_output_index(output_root)
    return results
