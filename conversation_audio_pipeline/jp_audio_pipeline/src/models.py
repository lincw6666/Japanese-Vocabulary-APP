"""Pydantic v2 資料模型，用於雙引擎日語教學音訊管線的輸入、劇本、課程與時間軸驗證。"""

from typing import Literal

from pydantic import BaseModel, Field


class VocabItem(BaseModel):
    """單句對話中拆解出的單字練習項目。"""

    word: str
    kana: str
    meaning: str
    level: str


class RubySegment(BaseModel):
    """日文句子拆段：漢字片段附帶平假名讀音 `r`，非漢字片段 `r` 為 None。"""

    t: str
    r: str | None = None


class GrammarPoint(BaseModel):
    """單條文法解析卡片（格式對齊歌詞學習：粗體標題＋詳細講解＋關聯單元）。"""

    point: str
    explain: str = ""
    refs: list[str] = Field(default_factory=list)


class DialogueLine(BaseModel):
    """解析自教材文本的單一句對話骨架。"""

    line_id: str
    speaker: str
    jp_text: str
    kana_text: str
    cn_text: str
    grammar_notes: str = ""
    grammar_refs: list[str] = Field(default_factory=list)
    grammar: list[GrammarPoint] = Field(default_factory=list)
    ruby_segments: list[RubySegment] = Field(default_factory=list)
    vocab_drills: list[VocabItem] = Field(default_factory=list)
    section: str = ""


class RawBlock(BaseModel):
    """依 block_size 切分後的對話區塊（Step 1 產出）。"""

    block_id: int
    dialogue_lines: list[DialogueLine]


class RawLesson(BaseModel):
    """Step 1 產出的完整教材骨架，供 Step 2 擴寫 Podcast 劇本。"""

    lesson_id: str = ""
    category: str = "未分類"
    title: str = ""
    tags: list[str] = Field(default_factory=list)
    source_file: str
    block_size: int = 3
    blocks: list[RawBlock]


class PodcastTurn(BaseModel):
    """雙人 Podcast 講解中的單一輪次發言。"""

    host: Literal["Host A", "Host B"]
    text: str


class ScriptLine(DialogueLine):
    """包含雙人 Podcast 講解輪次的單句劇本資料。"""

    turns: list[PodcastTurn] = Field(min_length=1)


class ScriptBlock(BaseModel):
    """包含完整 Podcast 講解與單字跟讀資料的教學區塊。"""

    block_id: int
    dialogue_lines: list[ScriptLine]


class LessonScript(BaseModel):
    """Step 2 產出的完整教學劇本結構，供 Step 3 音訊編譯器消費。"""

    lesson_id: str = ""
    category: str = "未分類"
    title: str = ""
    tags: list[str] = Field(default_factory=list)
    source_file: str
    block_size: int = 3
    blocks: list[ScriptBlock]


class TimeRange(BaseModel):
    """單一段落在最終 MP3 中的起訖毫秒數。"""

    start_ms: int
    end_ms: int


class LineTimestamp(BaseModel):
    """每句對話在步驟 A（完整朗讀）與步驟 B（講解與跟讀）的時間範圍。"""

    line_id: str
    step_a: TimeRange
    step_b: TimeRange


class TimelineOutput(BaseModel):
    """Step 3 最終產出的毫秒級時間軸 JSON。"""

    total_duration_ms: int
    lines: list[LineTimestamp]


class CompiledLine(DialogueLine):
    """合併單句語音與時間軸後的 UI 消費格式（存入 lesson.json）。"""

    block_id: int
    line_audio: str
    auto_vocab_ids: list[str] = Field(default_factory=list)
    step_a: TimeRange | None = None
    step_b: TimeRange | None = None


class CompiledLesson(BaseModel):
    """單一課程編譯後的完整內容與音訊索引（output/<slug>/lesson.json）。"""

    id: str
    category: str = "未分類"
    title: str
    tags: list[str] = Field(default_factory=list)
    speakers: list[str]
    total_duration_ms: int = 0
    podcast_audio: str = ""
    lines: list[CompiledLine]


class LessonIndexItem(BaseModel):
    """output/index.json 中的單一課程摘要項目。"""

    id: str
    category: str = "未分類"
    title: str
    tags: list[str] = Field(default_factory=list)
    speakers: list[str]
    line_count: int
    duration_ms: int = 0
    updated_at: str
    lesson_file: str
    podcast_audio: str = ""


class LessonIndex(BaseModel):
    """output/index.json 總目錄。"""

    lessons: list[LessonIndexItem] = Field(default_factory=list)
