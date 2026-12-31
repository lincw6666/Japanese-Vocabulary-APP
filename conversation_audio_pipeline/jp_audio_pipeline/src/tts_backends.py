"""VOICEVOX + edge-tts 混合雙引擎封裝、SHA-256 內容定址快取、靜音裁切與 EBU R128 響度對齊。"""

import asyncio
import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import aiohttp
import edge_tts

VOICEVOX_ROLE_MAP: dict[str, tuple[str, str]] = {
    "翔太": ("玄野武宏", "ノーマル"),
    "美咲": ("四国めたん", "ノーマル"),
    "instructor": ("春日部つむぎ", "ノーマル"),
}

EDGE_JP_ROLE_MAP: dict[str, tuple[str, str]] = {
    # 男性聲線
    "翔太": ("ja-JP-KeitaNeural", "+0%"),
    "民俊": ("ja-JP-KeitaNeural", "+2%"),
    "盧卡斯": ("ja-JP-KeitaNeural", "-2%"),
    "居酒屋老闆": ("ja-JP-KeitaNeural", "-4%"),
    "田中先生": ("ja-JP-KeitaNeural", "-4%"),
    "審查官": ("ja-JP-KeitaNeural", "-2%"),
    "海關人員": ("ja-JP-KeitaNeural", "-2%"),
    "站務員": ("ja-JP-KeitaNeural", "+0%"),
    "喫茶店老闆": ("ja-JP-KeitaNeural", "-4%"),
    "肉店老闆": ("ja-JP-KeitaNeural", "-2%"),
    "屋台老闆": ("ja-JP-KeitaNeural", "-2%"),
    "仙貝店老闆": ("ja-JP-KeitaNeural", "-2%"),
    "寫生老爺爺": ("ja-JP-KeitaNeural", "-6%"),
    "熱心的日本大叔": ("ja-JP-KeitaNeural", "-4%"),
    "外國旅客": ("ja-JP-KeitaNeural", "+0%"),
    "外國旅人": ("ja-JP-KeitaNeural", "+0%"),
    "旅人Ａ": ("ja-JP-KeitaNeural", "+0%"),
    "旁白": ("ja-JP-KeitaNeural", "-4%"),
    "串燒店老闆": ("ja-JP-KeitaNeural", "-4%"),
    "拉麵店師傅": ("ja-JP-KeitaNeural", "-2%"),
    "水果攤老闆": ("ja-JP-KeitaNeural", "-2%"),
    "海鮮攤老闆": ("ja-JP-KeitaNeural", "-2%"),
    "大叔": ("ja-JP-KeitaNeural", "-4%"),
    "當地老爺爺": ("ja-JP-KeitaNeural", "-6%"),
    "日本旅客": ("ja-JP-KeitaNeural", "+0%"),
    "接駁車司機": ("ja-JP-KeitaNeural", "-2%"),
    "阿Ken": ("ja-JP-KeitaNeural", "+2%"),
    "台灣公司課長": ("ja-JP-KeitaNeural", "-4%"),
    "行李託運人員": ("ja-JP-KeitaNeural", "+0%"),
    "新宿站務員": ("ja-JP-KeitaNeural", "+0%"),
    # 男性聲線（獨旅第 16～19 集）
    "JR 站務員": ("ja-JP-KeitaNeural", "+0%"),
    "健太": ("ja-JP-KeitaNeural", "+2%"),
    "列車長": ("ja-JP-KeitaNeural", "-2%"),
    "吊椅工作人員": ("ja-JP-KeitaNeural", "+0%"),
    "同車廂小男孩": ("ja-JP-KeitaNeural", "+4%"),
    "巴士司機": ("ja-JP-KeitaNeural", "-2%"),
    "巴士服務處站務員": ("ja-JP-KeitaNeural", "+0%"),
    "拿單眼相機的日本大叔": ("ja-JP-KeitaNeural", "-4%"),
    "旁邊的日本老爺爺": ("ja-JP-KeitaNeural", "-6%"),
    "旁邊的當地常客大叔": ("ja-JP-KeitaNeural", "-4%"),
    "日本上班族大叔": ("ja-JP-KeitaNeural", "-4%"),
    "日本大叔": ("ja-JP-KeitaNeural", "-4%"),
    "日本情侶男生": ("ja-JP-KeitaNeural", "+0%"),
    "日本老爺爺": ("ja-JP-KeitaNeural", "-6%"),
    "民宿男主人": ("ja-JP-KeitaNeural", "-4%"),
    "港口驗票員": ("ja-JP-KeitaNeural", "+0%"),
    "神職人員": ("ja-JP-KeitaNeural", "-4%"),
    "租車行店員": ("ja-JP-KeitaNeural", "+0%"),
    "纜車月台工作人員": ("ja-JP-KeitaNeural", "+0%"),
    "計程車司機": ("ja-JP-KeitaNeural", "-2%"),
    "隔壁桌的日本上班族大叔": ("ja-JP-KeitaNeural", "-4%"),
    "食堂老闆": ("ja-JP-KeitaNeural", "-4%"),
    "餐廳店長": ("ja-JP-KeitaNeural", "-4%"),
    "高速巴士司機": ("ja-JP-KeitaNeural", "-2%"),
    "鰻魚店店員": ("ja-JP-KeitaNeural", "+0%"),
    # 女性聲線
    "上野飯店櫃檯人員": ("ja-JP-NanamiNeural", "+0%"),
    "旅館大廳服務人員": ("ja-JP-NanamiNeural", "+0%"),
    "旅館女將": ("ja-JP-NanamiNeural", "-4%"),
    "仲居小姐": ("ja-JP-NanamiNeural", "-2%"),
    "食堂老闆娘": ("ja-JP-NanamiNeural", "-4%"),
    "海鮮食堂老闆娘": ("ja-JP-NanamiNeural", "-4%"),
    "和菓子店阿姨": ("ja-JP-NanamiNeural", "-4%"),
    "空服員": ("ja-JP-NanamiNeural", "+0%"),
    "日本情侶": ("ja-JP-NanamiNeural", "+0%"),
    "航空公司地勤人員": ("ja-JP-NanamiNeural", "+0%"),
    "旅遊中心人員": ("ja-JP-NanamiNeural", "+0%"),
    "伴手禮店員": ("ja-JP-NanamiNeural", "+0%"),
    "干物店店員": ("ja-JP-NanamiNeural", "+0%"),
    "售票處店員": ("ja-JP-NanamiNeural", "+0%"),
    "布丁店員": ("ja-JP-NanamiNeural", "+2%"),
    "茶寮店員": ("ja-JP-NanamiNeural", "-2%"),
    "咖啡廳店員": ("ja-JP-NanamiNeural", "+0%"),
    "漢堡排店店員": ("ja-JP-NanamiNeural", "+0%"),
    "餐廳店員": ("ja-JP-NanamiNeural", "+0%"),
    "天丼店店員": ("ja-JP-NanamiNeural", "+0%"),
    "家電店員": ("ja-JP-NanamiNeural", "+0%"),
    "文具店店員": ("ja-JP-NanamiNeural", "+0%"),
    "模型店店員": ("ja-JP-NanamiNeural", "+0%"),
    "雜貨店店員": ("ja-JP-NanamiNeural", "+0%"),
    "旅館櫃檯人員": ("ja-JP-NanamiNeural", "+0%"),
    # 女性聲線（既有）
    "美咲": ("ja-JP-NanamiNeural", "+0%"),
    "店員": ("ja-JP-NanamiNeural", "+0%"),
    "翔太媽媽": ("ja-JP-NanamiNeural", "-4%"),
    "美咲媽媽": ("ja-JP-NanamiNeural", "-4%"),
    "櫃檯人員": ("ja-JP-NanamiNeural", "+0%"),
    "飯店櫃檯人員": ("ja-JP-NanamiNeural", "+0%"),
    "膠囊旅館櫃檯人員": ("ja-JP-NanamiNeural", "+0%"),
    "服務台人員": ("ja-JP-NanamiNeural", "+0%"),
    "喫茶店女店員": ("ja-JP-NanamiNeural", "+2%"),
    "人形燒老店阿姨": ("ja-JP-NanamiNeural", "-4%"),
    "仙貝店老闆娘": ("ja-JP-NanamiNeural", "-4%"),
    "炸肉餅店員": ("ja-JP-NanamiNeural", "+0%"),
    "抹茶店員": ("ja-JP-NanamiNeural", "+2%"),
    "可麗餅店員": ("ja-JP-NanamiNeural", "+0%"),
    "超商店員": ("ja-JP-NanamiNeural", "+0%"),
    "中華街店員": ("ja-JP-NanamiNeural", "+0%"),
    "咖啡店員": ("ja-JP-NanamiNeural", "+0%"),
    "洋食店員": ("ja-JP-NanamiNeural", "+0%"),
    "漢堡店店員": ("ja-JP-NanamiNeural", "+0%"),
    "咖哩店店員": ("ja-JP-NanamiNeural", "+0%"),
    "服飾店店員": ("ja-JP-NanamiNeural", "+0%"),
    "藥妝店店員": ("ja-JP-NanamiNeural", "+0%"),
    "電器行店員": ("ja-JP-NanamiNeural", "+0%"),
    "冰淇淋店員": ("ja-JP-NanamiNeural", "+2%"),
    "海鮮店店員": ("ja-JP-NanamiNeural", "+0%"),
    "章魚仙貝店員": ("ja-JP-NanamiNeural", "+0%"),
    "餐廳服務人員": ("ja-JP-NanamiNeural", "+0%"),
    "博物館櫃檯人員": ("ja-JP-NanamiNeural", "+0%"),
    "工廠工作人員": ("ja-JP-NanamiNeural", "+0%"),
    "纜車工作人員": ("ja-JP-NanamiNeural", "+0%"),
    "摩天輪工作人員": ("ja-JP-NanamiNeural", "+0%"),
    "展望台工作人員": ("ja-JP-NanamiNeural", "+0%"),
    "售票處人員": ("ja-JP-NanamiNeural", "+0%"),
    "巫女": ("ja-JP-NanamiNeural", "-2%"),
    "神社巫女": ("ja-JP-NanamiNeural", "-2%"),
    "授與處人員": ("ja-JP-NanamiNeural", "-2%"),
    "巫女／授與處人員": ("ja-JP-NanamiNeural", "-2%"),
    "外國女遊客": ("ja-JP-NanamiNeural", "+0%"),
    "車內廣播": ("ja-JP-NanamiNeural", "-4%"),
    "電車廣播": ("ja-JP-NanamiNeural", "-4%"),
    # 女性聲線與廣播（獨旅第 16～19 集）
    "伊東當地奶奶": ("ja-JP-NanamiNeural", "-6%"),
    "伴手禮店女店員": ("ja-JP-NanamiNeural", "+0%"),
    "同車廂的日本媽媽": ("ja-JP-NanamiNeural", "-2%"),
    "巴士窗口人員": ("ja-JP-NanamiNeural", "+0%"),
    "旁邊休息的日本女大學生二人組": ("ja-JP-NanamiNeural", "+2%"),
    "旁邊坐著的伊東當地奶奶": ("ja-JP-NanamiNeural", "-6%"),
    "旁邊的一對日本情侶": ("ja-JP-NanamiNeural", "+0%"),
    "旁邊的年輕情侶": ("ja-JP-NanamiNeural", "+0%"),
    "旅宿櫃檯人員": ("ja-JP-NanamiNeural", "+0%"),
    "日本女大學生": ("ja-JP-NanamiNeural", "+2%"),
    "日本情侶女生": ("ja-JP-NanamiNeural", "+2%"),
    "河口湖站售票員": ("ja-JP-NanamiNeural", "+0%"),
    "海景餐廳女店員": ("ja-JP-NanamiNeural", "+0%"),
    "狸貓茶屋店員": ("ja-JP-NanamiNeural", "+0%"),
    "纜車內自動廣播": ("ja-JP-NanamiNeural", "-4%"),
    "船內廣播": ("ja-JP-NanamiNeural", "-4%"),
    "餐廳老闆娘": ("ja-JP-NanamiNeural", "-4%"),
    "instructor": ("ja-JP-NanamiNeural", "+0%"),
}

EDGE_VOICES: dict[str, tuple[str, str]] = {
    "Host A": ("zh-TW-HsiaoChenNeural", "+10%"),
    # zh-TW-YunJheNeural 目前於微軟 edge-tts 伺服器端回傳 close code 1006，改用可用的台灣語音；
    # 若日後恢復或需切換其他聲線，可透過 .env 的 EDGE_VOICE_HOST_B / EDGE_RATE_HOST_B 覆蓋。
    "Host B": ("zh-TW-HsiaoYuNeural", "+4%"),
}

STANDARD_SILENCE_MS: tuple[int, ...] = (50, 120, 180, 220, 300, 400, 500, 700, 1000)
SAMPLE_RATE = 44100
CACHE_PROFILE = "v2_trim"


def resolve_edge_jp_voices() -> dict[str, tuple[str, str]]:
    """依預設值與環境變數（EDGE_JP_VOICE_*）解析日文對話角色的 Edge TTS 聲線。"""
    fallback_voice = os.getenv("EDGE_JP_VOICE_DEFAULT")
    env_override = {
        "翔太": "EDGE_JP_VOICE_SHOTA",
        "美咲": "EDGE_JP_VOICE_MISAKI",
        "店員": "EDGE_JP_VOICE_CLERK",
        "instructor": "EDGE_JP_VOICE_INSTRUCTOR",
    }
    resolved: dict[str, tuple[str, str]] = {}
    for role, (default_voice, default_rate) in EDGE_JP_ROLE_MAP.items():
        env_key = env_override.get(role)
        voice = (os.getenv(env_key) if env_key else None) or fallback_voice or default_voice
        resolved[role] = (voice, default_rate)
    return resolved


def format_edge_rate(speed: float, base_rate: str = "+0%") -> str:
    """將倍率語速與基準百分比換算為 edge-tts 接受的百分比語速字串（如 +0%、-15%）。"""
    raw_base = base_rate.strip().rstrip("%")
    base_pct = int(raw_base) if raw_base.lstrip("+-").isdigit() else 0
    delta_pct = round((speed - 1.0) * 100)
    return f"{base_pct + delta_pct:+d}%"


def resolve_edge_voices() -> dict[str, tuple[str, str]]:
    """依預設值與環境變數（EDGE_VOICE_HOST_* / EDGE_RATE_HOST_*）解析雙主持人聲線。"""
    default_a_voice, default_a_rate = EDGE_VOICES["Host A"]
    default_b_voice, default_b_rate = EDGE_VOICES["Host B"]
    return {
        "Host A": (
            os.getenv("EDGE_VOICE_HOST_A") or default_a_voice,
            os.getenv("EDGE_RATE_HOST_A") or default_a_rate,
        ),
        "Host B": (
            os.getenv("EDGE_VOICE_HOST_B") or default_b_voice,
            os.getenv("EDGE_RATE_HOST_B") or default_b_rate,
        ),
    }


def check_ffmpeg_tools() -> tuple[str, str]:
    """確認系統已安裝 ffmpeg 與 ffprobe，否則引導使用者以 Homebrew 安裝。"""
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        missing = [name for name, path in (("ffmpeg", ffmpeg_path), ("ffprobe", ffprobe_path)) if not path]
        raise RuntimeError(
            f"找不到系統工具：{', '.join(missing)}。請先執行 `brew install ffmpeg` 安裝原生 ARM64 版本。"
        )
    return ffmpeg_path, ffprobe_path


def resolve_voicevox_speakers(
    speakers_payload: list[dict[str, Any]],
    role_map: dict[str, tuple[str, str]] = VOICEVOX_ROLE_MAP,
) -> dict[str, int]:
    """從 VOICEVOX GET /speakers 回傳動態解析角色與 style 對應的 style ID。"""
    lookup: dict[tuple[str, str], int] = {}
    for speaker in speakers_payload:
        name = speaker.get("name")
        for style in speaker.get("styles", []):
            style_name = style.get("name")
            style_id = style.get("id")
            if name and style_name and isinstance(style_id, int):
                lookup[(name, style_name)] = style_id

    resolved: dict[str, int] = {}
    missing: list[str] = []
    for role, (speaker_name, style_name) in role_map.items():
        key = (speaker_name, style_name)
        if key not in lookup:
            missing.append(f"{role} -> {speaker_name}（{style_name}）")
        else:
            resolved[role] = lookup[key]

    if missing:
        raise RuntimeError(
            "VOICEVOX Engine 找不到以下必要角色或語氣設定：" + "、".join(missing)
        )
    return resolved


def make_cache_key(
    engine: str,
    voice_id: str | int,
    speed: float | str,
    text: str,
    profile: str = CACHE_PROFILE,
) -> str:
    """計算內容定址快取使用的 SHA-256 鍵值。"""
    payload = f"{profile}|{engine}|{voice_id}|{speed}|{text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


async def run_subprocess(cmd: list[str]) -> str:
    """非同步執行外部命令並在非零結束碼時附帶 stderr 拋出例外。"""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_bytes, stderr_bytes = await proc.communicate()
    if proc.returncode != 0:
        stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"命令執行失敗（code={proc.returncode}）：{' '.join(cmd)}\n{stderr_text}")
    return stdout_bytes.decode("utf-8", errors="replace")


class DualTTSBackend:
    """管理 VOICEVOX 與 edge-tts 合成、FLAC 快取、首尾靜音裁切、標準靜音與響度正規化。"""

    def __init__(
        self,
        voicevox_url: str = "http://127.0.0.1:50021",
        cache_dir: Path | str = ".cache_audio",
        jp_backend: str = "edge",
    ) -> None:
        if jp_backend not in ("edge", "voicevox"):
            raise ValueError(f"不支援的日文語音後端：{jp_backend!r}（僅支援 'edge' 或 'voicevox'）")
        self.jp_backend = jp_backend
        self.voicevox_url = voicevox_url.rstrip("/")
        self.cache_dir = Path(cache_dir)
        self.edge_semaphore = asyncio.Semaphore(3)
        self.edge_voices = resolve_edge_voices()
        self.edge_jp_voices = resolve_edge_jp_voices()
        self._dynamic_jp_roles: dict[str, tuple[str, str]] = {}
        self.speaker_ids: dict[str, int] = {}
        self._ffmpeg_path = "ffmpeg"

    async def initialize(self) -> None:
        """驗證系統依賴、生成標準靜音，並依設定選擇是否檢查本地 VOICEVOX Engine。"""
        self._ffmpeg_path, _ = check_ffmpeg_tools()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        await self.ensure_standard_silences()

        if self.jp_backend != "voicevox":
            return

        speakers_url = f"{self.voicevox_url}/speakers"
        timeout = aiohttp.ClientTimeout(total=10)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(speakers_url) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        raise RuntimeError(
                            f"VOICEVOX Health Check 失敗（HTTP {resp.status}）：{body}"
                        )
                    payload = await resp.json()
        except aiohttp.ClientError as exc:
            raise RuntimeError(
                f"無法連線至本地 VOICEVOX Engine（{speakers_url}）。請確認 VOICEVOX 已啟動且連接埠為 50021。原始錯誤：{exc}"
            ) from exc

        if not isinstance(payload, list):
            raise RuntimeError(f"VOICEVOX /speakers 回傳格式異常，預期為 list，收到：{type(payload).__name__}")

        self.speaker_ids = resolve_voicevox_speakers(payload)

    async def ensure_standard_silences(self) -> dict[int, Path]:
        """預先生成並快取 44.1kHz Mono s16 標準靜音 FLAC 片段。"""
        self._ffmpeg_path, _ = check_ffmpeg_tools()
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        silences: dict[int, Path] = {}
        for ms in STANDARD_SILENCE_MS:
            target = self.cache_dir / f"silence_{ms}ms.flac"
            silences[ms] = target
            if target.exists():
                continue

            end_sample = int(round(SAMPLE_RATE * ms / 1000))
            fd, tmp_name = tempfile.mkstemp(prefix=f"silence_{ms}_", suffix=".flac", dir=self.cache_dir)
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                cmd = [
                    self._ffmpeg_path,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    f"anullsrc=channel_layout=mono:sample_rate={SAMPLE_RATE}",
                    "-af",
                    f"atrim=end_sample={end_sample}",
                    "-ar",
                    str(SAMPLE_RATE),
                    "-ac",
                    "1",
                    "-sample_fmt",
                    "s16",
                    "-c:a",
                    "flac",
                    str(tmp_path),
                ]
                await run_subprocess(cmd)
                os.replace(tmp_path, target)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

        return silences

    async def _normalize_to_flac(self, raw_path: Path, target_flac: Path) -> None:
        """以 EBU R128 loudnorm + 首尾死寂裁切將音訊轉碼為 44.1kHz Mono s16 FLAC。"""
        fd, tmp_name = tempfile.mkstemp(prefix="norm_", suffix=".flac", dir=self.cache_dir)
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            af_chain = (
                "loudnorm=I=-16:TP=-1.5:LRA=11,"
                f"aresample={SAMPLE_RATE},"
                "silenceremove=start_periods=1:start_duration=0:start_threshold=-42dB:detection=peak,"
                "areverse,"
                "silenceremove=start_periods=1:start_duration=0:start_threshold=-42dB:detection=peak,"
                "areverse,"
                "afade=t=in:st=0:d=0.008,"
                "apad=pad_dur=0.02,"
                "asetnsamples=n=4096:p=0"
            )
            cmd = [
                self._ffmpeg_path,
                "-y",
                "-i",
                str(raw_path),
                "-af",
                af_chain,
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "1",
                "-sample_fmt",
                "s16",
                "-c:a",
                "flac",
                str(tmp_path),
            ]
            await run_subprocess(cmd)
            os.replace(tmp_path, target_flac)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    async def export_mp3(self, src_flac: Path, dest_mp3: Path) -> None:
        """將單句快取 FLAC 轉碼為 44.1kHz Mono 192kbps MP3 並原子寫入。"""
        self._ffmpeg_path, _ = check_ffmpeg_tools()
        dest_mp3.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix="line_", suffix=".mp3", dir=dest_mp3.parent)
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            await run_subprocess(
                [
                    self._ffmpeg_path,
                    "-y",
                    "-i",
                    str(src_flac),
                    "-ar",
                    str(SAMPLE_RATE),
                    "-ac",
                    "1",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    str(tmp_path),
                ]
            )
            os.replace(tmp_path, dest_mp3)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    async def get_voicevox(self, role: str, text: str, speed: float) -> Path:
        """以 VOICEVOX 合成日語片段（命中快取則跳過），並標準化為 44.1kHz Mono FLAC。"""
        if role not in self.speaker_ids:
            raise KeyError(
                f"未知的 VOICEVOX 角色 {role!r}，目前僅支援：{', '.join(self.speaker_ids.keys())}"
            )

        speaker_id = self.speaker_ids[role]
        cache_key = make_cache_key("voicevox", speaker_id, f"{speed:.2f}", text)
        target_flac = self.cache_dir / f"{cache_key}.flac"
        if target_flac.exists():
            return target_flac

        timeout = aiohttp.ClientTimeout(total=60)
        fd, tmp_wav_name = tempfile.mkstemp(prefix="vv_", suffix=".wav", dir=self.cache_dir)
        os.close(fd)
        tmp_wav = Path(tmp_wav_name)

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    f"{self.voicevox_url}/audio_query",
                    params={"text": text, "speaker": speaker_id},
                ) as query_resp:
                    if query_resp.status != 200:
                        body = await query_resp.text()
                        raise RuntimeError(f"VOICEVOX audio_query 失敗（HTTP {query_resp.status}）：{body}")
                    audio_query = await query_resp.json()

                audio_query["speedScale"] = speed
                audio_query["volumeScale"] = 1.0

                async with session.post(
                    f"{self.voicevox_url}/synthesis",
                    params={"speaker": speaker_id},
                    json=audio_query,
                ) as synth_resp:
                    if synth_resp.status != 200:
                        body = await synth_resp.text()
                        raise RuntimeError(f"VOICEVOX synthesis 失敗（HTTP {synth_resp.status}）：{body}")
                    wav_bytes = await synth_resp.read()

            tmp_wav.write_bytes(wav_bytes)
            await self._normalize_to_flac(tmp_wav, target_flac)
            return target_flac
        finally:
            tmp_wav.unlink(missing_ok=True)

    def _resolve_jp_role_voice(self, role: str) -> tuple[str, str]:
        if role in self.edge_jp_voices:
            return self.edge_jp_voices[role]
        default_voice = os.getenv("EDGE_JP_VOICE_DEFAULT")
        if default_voice:
            return (default_voice, "+0%")
        if role not in self._dynamic_jp_roles:
            pool = ("ja-JP-KeitaNeural", "ja-JP-NanamiNeural")
            chosen = pool[len(self._dynamic_jp_roles) % len(pool)]
            self._dynamic_jp_roles[role] = (chosen, "+0%")
        return self._dynamic_jp_roles[role]

    async def get_edge_jp(self, role: str, text: str, speed: float = 1.0) -> Path:
        """以 edge-tts 日語聲優合成對話片段（含併發限制與指數退避重試），並標準化為 44.1kHz Mono FLAC。"""
        voice, base_rate = self._resolve_jp_role_voice(role)
        rate = format_edge_rate(speed, base_rate)
        cache_key = make_cache_key("edge_jp", voice, rate, text)
        target_flac = self.cache_dir / f"{cache_key}.flac"
        if target_flac.exists():
            return target_flac

        fd, tmp_mp3_name = tempfile.mkstemp(prefix="edge_jp_", suffix=".mp3", dir=self.cache_dir)
        os.close(fd)
        tmp_mp3 = Path(tmp_mp3_name)

        try:
            async with self.edge_semaphore:
                last_exc: Exception | None = None
                for attempt in range(3):
                    try:
                        communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
                        await communicate.save(str(tmp_mp3))
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        if attempt < 2:
                            await asyncio.sleep(2**attempt)
                if last_exc is not None:
                    raise RuntimeError(f"edge-tts 日文合成連續重試 3 次仍失敗（role={role}, voice={voice}, text={text!r}）：{last_exc}") from last_exc

            await self._normalize_to_flac(tmp_mp3, target_flac)
            return target_flac
        finally:
            tmp_mp3.unlink(missing_ok=True)

    async def get_jp_tts(self, role: str, text: str, speed: float = 1.0) -> Path:
        """依目前設定的日文語音後端（edge 或 voicevox）合成日語音訊。"""
        if self.jp_backend == "voicevox":
            return await self.get_voicevox(role, text, speed)
        return await self.get_edge_jp(role, text, speed)

    async def get_edge_tts(self, host: str, text: str) -> Path:
        """以 edge-tts 合成繁體中文片段（含併發限制與指數退避重試），並標準化為 FLAC。"""
        if host not in self.edge_voices:
            raise KeyError(f"未知的 Podcast 主持人 {host!r}，目前支援：{', '.join(self.edge_voices.keys())}")

        voice, rate = self.edge_voices[host]
        cache_key = make_cache_key("edge_tts", voice, rate, text)
        target_flac = self.cache_dir / f"{cache_key}.flac"
        if target_flac.exists():
            return target_flac

        fd, tmp_mp3_name = tempfile.mkstemp(prefix="edge_", suffix=".mp3", dir=self.cache_dir)
        os.close(fd)
        tmp_mp3 = Path(tmp_mp3_name)

        try:
            async with self.edge_semaphore:
                last_exc: Exception | None = None
                for attempt in range(3):
                    try:
                        communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
                        await communicate.save(str(tmp_mp3))
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        if attempt < 2:
                            await asyncio.sleep(2**attempt)
                if last_exc is not None:
                    raise RuntimeError(f"edge-tts 連續重試 3 次仍失敗（host={host}, text={text!r}）：{last_exc}") from last_exc

            await self._normalize_to_flac(tmp_mp3, target_flac)
            return target_flac
        finally:
            tmp_mp3.unlink(missing_ok=True)
