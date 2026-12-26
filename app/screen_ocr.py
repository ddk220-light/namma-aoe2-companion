"""Resolution- and ultrawide-agnostic OCR using Windows 10/11 built-in WinRT OCR.

Captures ONLY the AoE2: DE client rectangle (never taskbar or other apps),
runs ``Windows.Media.Ocr.OcrEngine`` (zero extra dependencies or model
downloads), and returns ``TextHit`` bounding boxes mapped to exact screen pixels.
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("namma.ocr")

_WIN_OCR_PS = r"""
param([string]$ImagePath)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($Op, $ResultType) {
    $task = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($Op))
    $task.Wait() | Out-Null
    return $task.Result
}

$file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
$stream = Await-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
}
$result = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

$lines = @()
foreach ($line in $result.Lines) {
    $words = @()
    foreach ($w in $line.Words) {
        $r = $w.BoundingRect
        $words += [ordered]@{ text = $w.Text; x = [math]::Round($r.X); y = [math]::Round($r.Y); w = [math]::Round($r.Width); h = [math]::Round($r.Height) }
    }
    if ($words.Count -gt 0) {
        $minX = ($words | ForEach-Object { $_.x } | Measure-Object -Minimum).Minimum
        $minY = ($words | ForEach-Object { $_.y } | Measure-Object -Minimum).Minimum
        $maxX = ($words | ForEach-Object { $_.x + $_.w } | Measure-Object -Maximum).Maximum
        $maxY = ($words | ForEach-Object { $_.y + $_.h } | Measure-Object -Maximum).Maximum
        $lines += [ordered]@{
            text = $line.Text
            x = $minX
            y = $minY
            w = ($maxX - $minX)
            h = ($maxY - $minY)
            words = $words
        }
    }
}
$lines | ConvertTo-Json -Depth 5 -Compress
$stream.Dispose()
"""


@dataclass(frozen=True)
class TextHit:
    """OCR text region in absolute screen pixel coordinates."""
    text: str
    x: int
    y: int
    w: int
    h: int

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2

    @property
    def right(self) -> int:
        return self.x + self.w


def _norm(s: str) -> str:
    return " ".join((s or "").strip().lower().split())


def ocr_image_file(image_path: str | Path, offset_x: int = 0, offset_y: int = 0) -> list[TextHit]:
    """Run Windows built-in OCR on a local image and return ``TextHit`` list."""
    if sys.platform != "win32":
        return []
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as psf:
        psf.write(_WIN_OCR_PS)
        ps_path = psf.name
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_path, str(image_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            log.warning("WinOCR failed: %s", (proc.stderr or "").strip()[:300])
            return []
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        data = json.loads(raw, strict=False)
        if isinstance(data, dict):
            data = [data]
        hits: list[TextHit] = []
        for item in data:
            txt = str(item.get("text") or "").strip()
            if not txt:
                continue
            hits.append(TextHit(
                text=txt,
                x=int(item["x"]) + offset_x,
                y=int(item["y"]) + offset_y,
                w=int(item["w"]),
                h=int(item["h"]),
            ))
        return hits
    except Exception as e:
        log.warning("WinOCR exception: %s", e)
        return []
    finally:
        try:
            Path(ps_path).unlink(missing_ok=True)
        except OSError:
            pass


def ocr_aoe2_screen() -> tuple[list[TextHit], tuple[int, int, int, int] | None]:
    """Capture ONLY the AoE2: DE client rect and OCR it. Returns ``(hits, client_rect)``."""
    from .game_state import get_aoe2_window_info

    win = get_aoe2_window_info()
    if not win["running"] or not win["foreground"] or win["minimized"] or not win.get("client_rect"):
        return [], None
    sx, sy, w, h = win["client_rect"]
    if w < 200 or h < 200:
        return [], None

    try:
        import mss
        from PIL import Image
    except ImportError as e:
        log.warning("OCR capture missing dependency: %s", e)
        return [], None

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        img_path = tf.name
    try:
        with mss.mss() as sct:
            raw = sct.grab({"left": sx, "top": sy, "width": w, "height": h})
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        img.save(img_path, format="PNG")
        hits = ocr_image_file(img_path, offset_x=sx, offset_y=sy)
        return hits, (sx, sy, w, h)
    except Exception as e:
        log.warning("OCR screen capture failed: %s", e)
        return [], (sx, sy, w, h)
    finally:
        try:
            Path(img_path).unlink(missing_ok=True)
        except OSError:
            pass


def _compact(s: str) -> str:
    return "".join((s or "").lower().split())


def find_text(hits: list[TextHit], *patterns: str, exact: bool = False) -> TextHit | None:
    """Return the best matching ``TextHit`` for any of ``patterns`` (case/space-insensitive)."""
    norm_patterns = [_norm(p) for p in patterns if p]
    compact_patterns = [_compact(p) for p in patterns if p]
    if exact:
        for p, cp in zip(norm_patterns, compact_patterns):
            for h in hits:
                if _norm(h.text) == p or _compact(h.text) == cp:
                    return h
        return None
    # Exact (space-insensitive) match first, then substring match (shortest hit wins).
    for p, cp in zip(norm_patterns, compact_patterns):
        for h in hits:
            if _norm(h.text) == p or _compact(h.text) == cp:
                return h
    for p, cp in zip(norm_patterns, compact_patterns):
        matches = [h for h in hits if p in _norm(h.text) or cp in _compact(h.text)]
        if matches:
            return min(matches, key=lambda item: len(item.text))
    return None
