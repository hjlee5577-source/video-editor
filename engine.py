"""무손실 편집 엔진 (ffmpeg 스트림 복사 기반, 재인코딩 없음)"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

MAP = ["-map", "0:v?", "-map", "0:a?", "-map", "0:s?"]
_NOWIN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}  # 콘솔창 숨김


# ------------------------------------------------------------ 도구 위치
def find_tool(name):
    exe = name + (".exe" if sys.platform == "win32" else "")
    dirs = []
    if getattr(sys, "frozen", False):
        dirs.append(os.path.dirname(sys.executable))
        if hasattr(sys, "_MEIPASS"):
            dirs.append(sys._MEIPASS)
    dirs.append(os.path.dirname(os.path.abspath(__file__)))
    for d in dirs:
        for sub in ("", "bin"):
            p = os.path.join(d, sub, exe)
            if os.path.isfile(p):
                return p
    p = shutil.which(name)
    if p:
        return p
    raise RuntimeError(f"{name} 를 찾을 수 없습니다. ffmpeg 를 프로그램 폴더에 넣거나 PATH 에 추가하세요.")


def _run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, encoding="utf-8", errors="replace", **_NOWIN)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg 오류:\n{p.stderr[-1200:]}")
    return p


def _ff(*args):
    return [find_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", *args]


# ------------------------------------------------------------ 정보
def probe(path):
    p = _run([find_tool("ffprobe"), "-v", "error", "-show_format", "-show_streams",
              "-of", "json", path])
    return json.loads(p.stdout)


def _fps(s):
    try:
        a, b = s.get("avg_frame_rate", "0/1").split("/")
        v = float(a) / float(b)
        return v if v > 0 else 30.0
    except Exception:
        return 30.0


def media_info(path):
    """duration, fps, size 등 핵심 정보"""
    d = probe(path)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    return {
        "duration": float(d["format"].get("duration", 0)),
        "size": int(d["format"].get("size", os.path.getsize(path))),
        "fps": _fps(v) if v else 30.0,
        "has_video": v is not None,
        "raw": d,
    }


def summary(path):
    info = media_info(path)
    lines = [f"파일: {os.path.basename(path)}",
             f"길이: {fmt_time(info['duration'])}",
             f"용량: {human(info['size'])}"]
    for s in info["raw"]["streams"]:
        t = s["codec_type"]
        if t == "video":
            lines.append(f"영상: {s.get('codec_name')} {s.get('width')}x{s.get('height')} "
                         f"{_fps(s):.2f}fps {s.get('pix_fmt', '')}")
        elif t == "audio":
            lines.append(f"음성: {s.get('codec_name')} {s.get('sample_rate')}Hz "
                         f"{s.get('channels')}ch")
        elif t == "subtitle":
            lines.append(f"자막: {s.get('codec_name')}")
    return "\n".join(lines)


def keyframes(path):
    """비디오 키프레임 시각 목록 (무손실 자르기의 실제 시작 가능 지점)"""
    p = _run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
              "-show_entries", "packet=pts_time,flags", "-of", "csv=print_section=0", path])
    out = []
    for line in p.stdout.splitlines():
        parts = line.strip().split(",")
        if len(parts) >= 2 and "K" in parts[1]:
            try:
                out.append(float(parts[0]))
            except ValueError:
                pass
    return sorted(out)


def check_compatible(files):
    def sig(f):
        r = []
        for s in probe(f)["streams"]:
            t = s.get("codec_type")
            if t == "video":
                r.append(("v", s.get("codec_name"), s.get("profile"), s.get("width"),
                          s.get("height"), s.get("pix_fmt"), s.get("r_frame_rate")))
            elif t == "audio":
                r.append(("a", s.get("codec_name"), s.get("sample_rate"), s.get("channels")))
        return r
    base = sig(files[0])
    for f in files[1:]:
        if sig(f) != base:
            raise RuntimeError(
                "영상 설정이 달라 무손실로 합칠 수 없습니다.\n"
                f"기준: {os.path.basename(files[0])}\n다른 파일: {os.path.basename(f)}\n"
                "코덱/해상도/프레임레이트/오디오 설정이 모두 같아야 합니다.")


# ------------------------------------------------------------ 편집
def cut(src, start, end, out):
    cmd = _ff("-ss", f"{start:.6f}", "-i", src)
    if end is not None:
        cmd += ["-t", f"{end - start:.6f}"]
    cmd += MAP + ["-c", "copy", "-map_metadata", "0", "-avoid_negative_ts", "make_zero", out]
    _run(cmd)
    return out


def concat(files, out):
    fd, lst = tempfile.mkstemp(suffix=".txt", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for f in files:
                p = os.path.abspath(f).replace("\\", "/").replace("'", "'\\''")
                fh.write(f"file '{p}'\n")
        _run(_ff("-f", "concat", "-safe", "0", "-i", lst, *MAP,
                 "-c", "copy", "-map_metadata", "0", out))
    finally:
        os.remove(lst)
    return out


def export_merged(segments, out, log=lambda m: None):
    """segments: [(src, start, end)] 순서대로 이어붙여 하나로"""
    srcs = list(dict.fromkeys(s for s, _, _ in segments))
    if len(srcs) > 1:
        log("파일 호환성 확인 중...")
        check_compatible(srcs)
    if len(segments) == 1:
        s, a, b = segments[0]
        log("자르는 중...")
        return cut(s, a, b, out)
    tmp = tempfile.mkdtemp(prefix="vedit_", dir=os.path.dirname(os.path.abspath(out)))
    try:
        ext = os.path.splitext(out)[1]
        parts = []
        for i, (s, a, b) in enumerate(segments, 1):
            log(f"구간 {i}/{len(segments)} 자르는 중...")
            parts.append(cut(s, a, b, os.path.join(tmp, f"p{i:04d}{ext}")))
        log("합치는 중...")
        concat(parts, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def export_separate(segments, folder, log=lambda m: None):
    outs = []
    for i, (s, a, b) in enumerate(segments, 1):
        base, ext = os.path.splitext(os.path.basename(s))
        out = os.path.join(folder, f"{base}_구간{i:02d}{ext}")
        log(f"구간 {i}/{len(segments)} 저장 중...")
        outs.append(cut(s, a, b, out))
    return outs


# ------------------------------------------------------------ 부가 기능
def remove_audio(src, out):
    _run(_ff("-i", src, "-map", "0:v?", "-map", "0:s?", "-c", "copy",
             "-map_metadata", "0", "-an", out))
    return out


_AUDIO_EXT = {"aac": "m4a", "mp3": "mp3", "opus": "opus", "vorbis": "ogg",
              "ac3": "ac3", "eac3": "eac3", "flac": "flac", "alac": "m4a",
              "pcm_s16le": "wav"}


def audio_ext(src):
    for s in probe(src)["streams"]:
        if s["codec_type"] == "audio":
            return _AUDIO_EXT.get(s.get("codec_name"), "mka")
    raise RuntimeError("이 파일에는 음성 트랙이 없습니다.")


def extract_audio(src, out):
    _run(_ff("-i", src, "-vn", "-map", "0:a:0", "-c", "copy", out))
    return out


def rotate(src, out, degrees):
    """재인코딩 없이 회전 정보만 변경 (mp4/mov 계열). 90/180/270"""
    _run(_ff("-display_rotation", str(-int(degrees)), "-i", src, *MAP,
             "-c", "copy", "-map_metadata", "0", out))
    return out


def snapshot(src, t, out):
    _run(_ff("-ss", f"{t:.6f}", "-i", src, "-frames:v", "1", "-q:v", "1", out))
    return out


# ------------------------------------------------------------ 포맷
def fmt_time(sec):
    sec = max(0.0, sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def human(n):
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:,.0f} {u}" if u == "B" else f"{n:,.2f} {u}"
        n /= 1024


# ------------------------------------------------------------ 스톱모션 (사진 -> 영상)
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff")
RESOLUTIONS = {"첫 사진 크기 그대로": None, "3840x2160 (4K)": (3840, 2160),
               "1920x1080 (FHD)": (1920, 1080), "1280x720 (HD)": (1280, 720),
               "1080x1920 (세로 FHD)": (1080, 1920), "1080x1080 (정사각형)": (1080, 1080)}
QUALITY = {"최고 화질 (용량 큼)": 14, "고화질": 18, "보통": 23, "작은 용량": 28}


def natural_key(s):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def list_images(folder):
    names = [n for n in os.listdir(folder) if n.lower().endswith(IMG_EXT)]
    return [os.path.join(folder, n) for n in sorted(names, key=natural_key)]


def _fix_orientation(path, tmpdir, idx):
    """휴대폰 사진의 회전 정보(EXIF)를 반영해 바른 방향의 PNG 로 변환 (필요할 때만)"""
    if not path.lower().endswith((".jpg", ".jpeg")):
        return path
    try:
        from PySide6.QtGui import QImageReader
        r = QImageReader(path)
        r.setAutoTransform(True)
        if r.transformation() == 0:      # 회전 정보 없음
            return path
        img = r.read()
        if img.isNull():
            return path
        out = os.path.join(tmpdir, f"rot{idx:05d}.png")
        img.save(out, "PNG")
        return out
    except Exception:
        return path


def stopmotion(images, out, fps=12.0, resolution=None, crf=18, log=lambda m: None):
    """사진 목록을 순서대로 fps 속도로 재생되는 mp4 영상으로 만든다.
    resolution=(w,h) 이면 비율 유지 + 검은 여백, None 이면 첫 사진 크기."""
    if not images:
        raise RuntimeError("사진이 없습니다.")
    tmp = tempfile.mkdtemp(prefix="vedit_sm_", dir=os.path.dirname(os.path.abspath(out)))
    try:
        log("사진 준비 중...")
        files = [_fix_orientation(p, tmp, i) for i, p in enumerate(images)]
        if resolution is None:
            st = probe(files[0])["streams"][0]
            resolution = (int(st["width"]), int(st["height"]))
        w, h = (resolution[0] // 2 * 2, resolution[1] // 2 * 2)   # h264 는 짝수 크기 필요
        lst = os.path.join(tmp, "list.txt")
        d = 1.0 / fps
        with open(lst, "w", encoding="utf-8") as fh:
            for f in files:
                p = os.path.abspath(f).replace("\\", "/").replace("'", "'\\''")
                fh.write(f"file '{p}'\nduration {d:.6f}\n")
            fh.write(f"file '{p}'\n")            # 마지막 사진도 지속시간이 적용되도록 한 번 더
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p")
        log(f"영상 만드는 중... ({len(files)}장)")
        _run(_ff("-f", "concat", "-safe", "0", "-i", lst, "-vf", vf, "-r", f"{fps:g}",
                 "-frames:v", str(len(files)), "-c:v", "libx264", "-crf", str(crf),
                 "-preset", "medium",
                 "-movflags", "+faststart", out))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out
