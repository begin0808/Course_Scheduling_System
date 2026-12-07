"""產生操作示範影片:旁白語音 → 自動錄影 → 合成 MP4(含燒入字幕)與 .srt。

用法(在專案根目錄):
    python scripts/video/build_video.py leave-substitute [--base http://localhost:8120] [--out <資料夾>]

成品預設放在 docs/影片/(.gitignore 已排除,不進版本庫)。

需要:
  - pip install edge-tts(微軟 Edge 線上語音;非官方介面,服務若變動再換別種)
  - Docker(用 linuxserver/ffmpeg 映像量長度與合成,電腦不必另裝 ffmpeg)
  - 一個全新的示範站(同 manual-shots:docker compose -p manual,ADMIN_PASSWORD=DemoSetup2026!)

講稿在 frontend/e2e/video/<name>.json(text 是字幕,say 是念法,沒寫就念 text);
錄影腳本在 frontend/e2e/video/<name>.video.ts。
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
FFMPEG_IMAGE = "linuxserver/ffmpeg:7.1.1"
# 字型路徑寫死(v1.7.1):不從環境變數組指令,源碼檢測才不會判為指令注入。本工具只在 Windows 上用。
FONTS_DIR = Path(r"C:\Windows\Fonts")
VIDEO_DIR = FRONTEND / "e2e" / "video"
VIDEOS = sorted(p.stem for p in VIDEO_DIR.glob("*.json"))  # 可以做的影片 = 有講稿的
SUB_MAX = 22          # 一行字幕最多幾個字
SUB_FONT = "Microsoft JhengHei"
FULLWIDTH = str.maketrans({",": "，", ";": "；", ":": "：", "!": "！", "?": "？"})  # 字幕用全形標點


def docker(args: list[str], work: Path, entry: str = "ffmpeg", capture_stderr: bool = False) -> str:
    cmd = ["docker", "run", "--rm", "--entrypoint", entry,
           "-v", f"{work.as_posix()}:/w", "-v", f"{FONTS_DIR.as_posix()}:/fonts:ro",
           FFMPEG_IMAGE, *args]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        sys.exit(f"ffmpeg 失敗:\n{r.stderr[-3000:]}")
    return r.stderr if capture_stderr else r.stdout


def duration(work: Path, name: str) -> float:
    out = docker(["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f"/w/{name}"],
                 work, entry="ffprobe")
    return float(out.strip())


# ── 0. 示範用的匯入檔 ─────────────────────────────────────
def write_fixtures(script: dict, work: Path) -> None:
    """講稿裡的 fixtures 寫成 xlsx:前三列是欄名/說明/範例(匯入時會略過),第四列起是資料。

    v1.7.2 起匯入只略過「第一格以『必填』開頭」的說明列與和範本一模一樣的範例列,
    所以說明列照範本以「必填」開頭,範例列留空(空白列一律略過)。
    """
    from openpyxl import Workbook

    for name, fx in script.get("fixtures", {}).items():
        wb = Workbook()
        ws = wb.active
        ws.append(fx["columns"])
        ws.append(["必填"] + [""] * (len(fx["columns"]) - 1))
        ws.append([""] * len(fx["columns"]))
        for row in fx["rows"]:
            ws.append(row)
        wb.save(work / name)


def sync_frame(work: Path) -> float:
    """錄影開頭找第一個「由黑轉亮」的畫格時間(秒)。"""
    out = docker(["-v", "info", "-t", "60", "-i", "/w/screen.webm", "-vf",
                  "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"],
                 work, capture_stderr=True)
    dark = False
    t = 0.0
    for line in out.splitlines():
        if m := re.search(r"pts_time:([0-9.]+)", line):
            t = float(m.group(1))
        elif m := re.search(r"YAVG=([0-9.]+)", line):
            y = float(m.group(1))
            if y < 20:
                dark = True
            elif dark and y > 60:
                return t
    sys.exit("錄影裡找不到對時記號(黑畫面):錄影腳本在片頭前要呼叫 d.sync()")


# ── 1. 旁白語音 ──────────────────────────────────────────────
async def tts(script: dict, work: Path) -> None:
    import edge_tts

    voice, rate = script.get("voice", "zh-TW-HsiaoChenNeural"), script.get("rate", "+0%")
    for seg in script["segments"]:
        comm = edge_tts.Communicate(seg.get("say", seg["text"]), voice, rate=rate)
        sentences = []
        with open(work / f"{seg['id']}.mp3", "wb") as f:
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] in ("SentenceBoundary", "WordBoundary"):
                    sentences.append({"type": chunk["type"], "offset": chunk["offset"] / 1e7,
                                      "duration": chunk["duration"] / 1e7, "text": chunk["text"]})
        (work / f"{seg['id']}.boundaries.json").write_text(
            json.dumps(sentences, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  語音 {seg['id']}")


# ── 2. 字幕 ─────────────────────────────────────────────────
def chunks(text: str) -> list[str]:
    """把一段旁白切成一行一行的字幕:先依句號分句,太長再依逗號、分號切。"""
    out: list[str] = []
    for sent in [s for s in re.split(r"(?<=[。!?])", text) if s.strip()]:
        if len(sent) <= SUB_MAX:
            out.append(sent)
            continue
        line = ""
        for part in [p for p in re.split(r"(?<=[,;:、])", sent) if p]:
            if line and len(line) + len(part) > SUB_MAX:
                out.append(line)
                line = ""
            line += part
        if line:
            out.append(line)
    return [c.strip() for c in out]


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def build_srt(script: dict, starts: dict[str, float], durs: dict[str, float]) -> str:
    """每段的字幕依字數比例分配這段語音的時間(標點處停頓也算進去)。"""
    lines, n = [], 1
    for seg in script["segments"]:
        parts = chunks(seg["text"])
        weight = [len(re.sub(r"[「」]", "", p)) + 2 for p in parts]
        total, t = sum(weight), starts[seg["id"]]
        for p, w in zip(parts, weight, strict=True):
            span = durs[seg["id"]] * w / total
            text = p.rstrip(",;、。").translate(FULLWIDTH)
            lines.append(f"{n}\n{srt_time(t)} --> {srt_time(t + span)}\n{text}\n")
            n, t = n + 1, t + span
    return "\n".join(lines)


# ── 3. 合成 ─────────────────────────────────────────────────
def touch_created(path: Path) -> None:
    """把 Windows 的「建立日期」改成現在。

    覆蓋舊檔(連先刪再建也一樣,NTFS 的 file tunneling)會沿用舊檔的建立日期,
    檔案總管的「日期」欄看起來就像影片沒更新。其他系統沒有這個問題,不處理。
    """
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = wintypes.HANDLE
    h = k32.CreateFileW(str(path), 0x0100, 0x7, None, 3, 0x80, None)  # FILE_WRITE_ATTRIBUTES, OPEN_EXISTING
    if h == wintypes.HANDLE(-1).value:
        return
    try:
        now = wintypes.FILETIME()
        k32.GetSystemTimeAsFileTime(ctypes.byref(now))
        k32.SetFileTime(h, ctypes.byref(now), None, None)
    finally:
        k32.CloseHandle(h)


def mux(script: dict, work: Path, out_mp4: Path) -> None:
    timeline = json.loads((work / "timeline.json").read_text(encoding="utf-8"))
    durs = json.loads((work / "durations.json").read_text(encoding="utf-8"))
    video_len = duration(work, "screen.webm")
    # 對時:錄影裡「黑畫面變亮」的那一格 = 時間軸上的 sync(見 director.ts 的 sync())。
    # 從那一格開始剪,聲音與字幕的時間都以 sync 為零點。
    cut = sync_frame(work)
    sync = timeline["sync"] / 1000
    starts = {s["id"]: s["start"] / 1000 - sync for s in timeline["segments"]}
    video_len -= cut
    srt = build_srt(script, starts, durs)
    (work / "subs.srt").write_text(srt, encoding="utf-8")

    segs = script["segments"]
    inputs = ["-ss", f"{cut:.3f}", "-i", "/w/screen.webm"]
    for s in segs:
        inputs += ["-i", f"/w/{s['id']}.mp3"]
    delays = ";".join(
        f"[{i + 1}:a]adelay={int(starts[s['id']] * 1000)}:all=1[a{i}]" for i, s in enumerate(segs))
    mix = "".join(f"[a{i}]" for i in range(len(segs)))
    # SRT 轉成字幕時的座標高度是 288:FontSize 15 ≈ 720p 畫面上 37px;BorderStyle 3 = 半透明底框
    style = (f"FontName={SUB_FONT},FontSize=15,PrimaryColour=&H00FFFFFF,OutlineColour=&H8C000000,"
             "BorderStyle=3,Outline=5,Shadow=0,MarginV=10,Spacing=0.3")
    graph = (f"{delays};{mix}amix=inputs={len(segs)}:normalize=0[aout];"
             f"[0:v]fps=30,subtitles=/w/subs.srt:fontsdir=/fonts:force_style='{style}'[vout]")
    docker(["-y", *inputs, "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-t", f"{video_len:.2f}", "-movflags", "+faststart",
            "/w/final.mp4"], work)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(work / "final.mp4", out_mp4)
    shutil.copy(work / "subs.srt", out_mp4.with_suffix(".srt"))
    for f in (out_mp4, out_mp4.with_suffix(".srt")):
        touch_created(f)
    print(f"完成:{out_mp4}({video_len:.0f} 秒)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("name", choices=VIDEOS)
    ap.add_argument("--base", default="http://localhost:8120")
    ap.add_argument("--out", default=str(ROOT / "docs" / "影片"))
    ap.add_argument("--skip-tts", action="store_true")
    ap.add_argument("--skip-record", action="store_true")
    a = ap.parse_args()
    os.environ["MSYS_NO_PATHCONV"] = "1"  # 從 Git Bash 執行時,別把 /w 這類容器路徑轉成 Windows 路徑

    script = json.loads((VIDEO_DIR / f"{a.name}.json").read_text(encoding="utf-8"))
    work = FRONTEND / "video-out" / a.name
    work.mkdir(parents=True, exist_ok=True)

    write_fixtures(script, work)
    if not a.skip_tts:
        print("1/3 產生旁白語音")
        asyncio.run(tts(script, work))
        durs = {s["id"]: duration(work, f"{s['id']}.mp3") for s in script["segments"]}
        (work / "durations.json").write_text(json.dumps(durs, indent=1), encoding="utf-8")
        print(f"  旁白共 {sum(durs.values()):.0f} 秒")

    if not a.skip_record:
        print("2/3 錄影")
        os.environ.update(VIDEO_OUT=str(work), E2E_BASE_URL=a.base)
        npx = shutil.which("npx")  # Windows 上是 npx.cmd;找到完整路徑就不必經過 shell
        if npx is None:
            sys.exit("找不到 npx,請先安裝 Node.js")
        spec = f"e2e/video/{a.name}.video.ts"
        r = subprocess.run([npx, "playwright", "test", "--project=video", spec], cwd=FRONTEND)
        if r.returncode != 0:
            sys.exit("錄影失敗")

    print("3/3 合成")
    # 檔名加序號(01-安裝、02-第一次設定…),影片資料夾照觀看順序排
    mux(script, work, Path(a.out) / f"{script.get('file', script.get('title', a.name))}.mp4")


if __name__ == "__main__":
    main()
