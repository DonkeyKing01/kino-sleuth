#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "pillow-heif", "numpy", "opencv-python-headless"]
# ///
"""Clean a movie still or player screenshot and read what the frame itself says about the film.

  still.py clean IMAGE --out-dir still/ [--mask x0,y0,x1,y1 ...] [--sub-band y0,y1 | --no-sub] [--keep-bars]

Writes into --out-dir
  frame.jpg         letterbox/pillarbox removed, subtitles kept (viewing + reverse image search)
  frame_nosub.jpg   the same with the detected subtitle band cropped away (second search variant)
  frame_match.jpg   the same with the subtitle band and manual masks painted flat (SIFT matching)
  frame_grid.jpg    frame with a labelled pixel grid, to read off pixel columns/rows of features
  still.json        measurements: crop box, aspect ratio and format reading, colour, grain, masks
  still.md          the same in words

Every reading is a hypothesis about the film, not evidence of a place. The aspect ratio survives
cropping and scaling, so it is the one reading that is usually safe to lean on.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402,F401  (puts the vendored geo-sleuth scripts on sys.path)
from _image import ImageReadError, open_photo  # noqa: E402

# Aspect ratio (width / height) -> what the frame was probably shot or delivered in.
FORMATS = [
    (1.30, 1.42, "Academy 1.37 (or a 4:3 video transfer)", "1930s–1950s studio era, or a 4:3 TV/streaming transfer"),
    (1.42, 1.50, "IMAX 1.43", "large-format; check the film for IMAX sequences"),
    (1.50, 1.68, "1.66 European widescreen / 1.60", "common in European productions of the 1950s–60s"),
    (1.68, 1.76, "1.75–1.85 flat widescreen", "the standard flat widescreen ratio from the 1950s on"),
    (1.76, 1.82, "16:9 (1.78)", "a video/streaming screenshot, or a 1.78 digital master"),
    (1.82, 1.95, "1.85 flat widescreen", "the standard flat widescreen ratio from the 1950s on"),
    (1.95, 2.10, "2.00 Univisium / 2.20 70 mm", "modern 2.00, or 70 mm roadshow prints"),
    (2.10, 2.30, "2.20 70 mm (or a cropped scope frame)", "70 mm roadshow, or a scope frame cropped by a player"),
    (2.30, 2.50, "2.39 scope (anamorphic)", "anamorphic widescreen, the most common 1950s–today wide format"),
    (2.50, 2.90, "2.76 Ultra Panavision 70", "a handful of 1950s–60s epics"),
]


def load(path: Path) -> Image.Image:
    try:
        return open_photo(path).convert("RGB")
    except (ImageReadError, OSError):
        return Image.open(path).convert("RGB")


def bar_runs(gray: np.ndarray) -> dict:
    """Rows/columns that are flat letterbox/pillarbox bars (near-black or uniform white/light screenshot margins)."""
    h, w = gray.shape

    def is_bar(line: np.ndarray) -> bool:
        mean = line.mean()
        return (mean < 14 and line.std() < 8) or (mean > 242 and line.std() < 5)

    def run(lines: np.ndarray) -> tuple[int, int]:
        # Only consecutive edge lines can be bars. Avoid full-frame std temporaries.
        top = bottom = 0
        while top < len(lines) and is_bar(lines[top]):
            top += 1
        while bottom < len(lines) - top and is_bar(lines[-1 - bottom]):
            bottom += 1
        return top, bottom

    top, bottom = run(gray)
    left, right = run(gray.T)
    lim_r, lim_c = max(2, int(h * 0.012)), max(2, int(w * 0.012))
    return {"top": top if top >= lim_r else 0, "bottom": bottom if bottom >= lim_r else 0,
            "left": left if left >= lim_c else 0, "right": right if right >= lim_c else 0}


def subtitle_band(rgb: np.ndarray) -> dict | None:
    """Bottom band of thin, near-white strokes on a darker ground: a burned-in subtitle or caption.

    Uses a white top-hat (thin bright strokes survive, smooth sky and white walls do not) and requires
    a centred horizontal run of discrete character-width strokes in the lower third. Pass --no-sub if
    a bright kerb or road marking triggers a false positive.
    """
    h, w = rgb.shape[:2]
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    stroke = (cv2.morphologyEx(g, cv2.MORPH_TOPHAT, k) > 60) & (g > 185)
    frac = stroke.mean(axis=1)
    win = max(3, int(h * 0.015)) | 1
    smooth = np.convolve(frac, np.ones(win) / win, mode="same")
    lo = int(h * 0.66)
    flags = smooth[lo:] > 0.0025
    runs, start = [], None
    for i, f in enumerate(np.append(flags, False)):
        if f and start is None:
            start = i
        elif not f and start is not None:
            runs.append((start, i))
            start = None
    gap = max(4, int(h * 0.03))          # two caption lines belong to one band
    merged: list[list[int]] = []
    for a, b in runs:
        if merged and a - merged[-1][1] <= gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    best = None
    for a, b in merged:
        if not (0.018 * h <= b - a <= 0.22 * h):
            continue
        band = stroke[lo + a:lo + b]
        col_hits = band.any(axis=0)
        cols = np.where(col_hits)[0]
        if len(cols) == 0:
            continue
        x0, x1 = int(cols.min()), int(cols.max())
        span_w = x1 - x0
        if span_w < 0.05 * w:
            continue
        if not (0.22 * w <= (x0 + x1) / 2 <= 0.78 * w):
            continue
        if col_hits.mean() > 0.50:
            continue
        # Subtitles consist of multiple discrete character strokes across the span, not 1-2 isolated bright blobs.
        widths = []
        row_run_counts = []
        for row in band[:: max(1, len(band) // 12)]:
            cur, rc = 0, 0
            for v in row:
                if v:
                    cur += 1
                elif cur:
                    widths.append(cur)
                    rc += 1
                    cur = 0
            if cur:
                widths.append(cur)
                rc += 1
            if rc:
                row_run_counts.append(rc)
        if not widths or float(np.median(widths)) > 0.012 * w or max(widths) > 0.03 * w:
            continue
        if not row_run_counts or float(np.median(row_run_counts)) < 4:
            continue
        # Reject bands that are almost empty horizontally (e.g. two distant specular highlights at the bottom edge).
        fill_in_span = float(col_hits[x0:x1 + 1].mean())
        if fill_in_span < 0.12:
            continue
        if best is None or (b - a) > (best[1] - best[0]):
            best = (a, b, x0, x1)
    if best is None:
        return None
    a, b, x0, x1 = best
    pad = max(4, int(h * 0.012))
    mean_frac = float(frac[lo + a:lo + b].mean())
    return {"y0": max(0, lo + a - pad), "y1": min(h, lo + b + pad), "x0": max(0, x0 - pad), "x1": min(w, x1 + pad),
            "stroke_rows": round(mean_frac, 4),
            "confidence": "high" if mean_frac > 0.01 else "low"}


def format_reading(aspect: float) -> dict:
    for lo, hi, name, note in FORMATS:
        if lo <= aspect < hi:
            return {"ratio": round(aspect, 3), "format": name, "note": note}
    return {"ratio": round(aspect, 3), "format": "unusual ratio", "note": "check for a crop, a stretched frame or a split screen"}


def colour_reading(rgb: np.ndarray) -> dict:
    small = cv2.resize(rgb, (320, 320), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    mx, mn = small.max(axis=2), small.min(axis=2)
    sat = float(((mx - mn) / np.maximum(mx, 1e-3)).mean())
    means = [round(float(small[..., c].mean()), 3) for c in range(3)]
    spread = max(means) - min(means)
    if sat < 0.06 and spread < 0.03:
        kind = "black-and-white"
    elif sat < 0.06:
        kind = "monochrome with a tint (sepia, blue-toned or a single-channel scan)"
    elif sat < 0.16:
        kind = "muted colour (aged print, bleach-bypass, or a desaturated grade)"
    else:
        kind = "colour"
    return {"mean_saturation": round(sat, 3), "channel_means_rgb": means, "reading": kind}


def grain_reading(rgb: np.ndarray) -> dict:
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    s = min(1.0, 1600.0 / max(g.shape))
    if s < 1.0:
        g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    hp = g - cv2.GaussianBlur(g, (0, 0), 1.5)
    blur = cv2.GaussianBlur(g, (0, 0), 4)
    h, w = hp.shape
    bs = 24
    # Match range(0, length - bs, bs), including its strict far-edge cutoff.
    ny, nx = (h - 1) // bs, (w - 1) // bs
    if not ny or not nx:
        return {"sigma": 0.0, "reading": "unreadable"}

    def blocks(a: np.ndarray) -> np.ndarray:
        grid = a[:ny * bs, :nx * bs].reshape(ny, bs, nx, bs)
        return grid.transpose(0, 2, 1, 3).reshape(ny * nx, bs * bs)

    texture = blocks(blur).std(axis=1)
    flat = np.argsort(texture, kind="stable")[:max(1, len(texture) // 5)]
    residual = np.abs(blocks(hp)[flat]).mean(axis=1)
    sigma = float(np.median(residual.astype(np.float64)) * 1.4826)
    if sigma < 1.0:
        reading = "clean (digital frame, screenshot, or a heavily denoised scan)"
    elif sigma < 3.0:
        reading = "light texture (film grain, sharpening or compression)"
    else:
        reading = "strong grain or texture (film scan; sharpening and compression also raise this)"
    return {"sigma": round(sigma, 2), "reading": reading}


def watermark_hints(rgb: np.ndarray) -> list[dict]:
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = g.shape
    edges = cv2.Canny(g, 80, 180) > 0
    base = float(edges.mean()) or 1e-6
    white = g > 225
    out = []
    bh, bw = int(h * 0.18), int(w * 0.18)
    for name, (y0, x0) in {"top-left": (0, 0), "top-right": (0, w - bw), "bottom-left": (h - bh, 0),
                           "bottom-right": (h - bh, w - bw)}.items():
        e = float(edges[y0:y0 + bh, x0:x0 + bw].mean())
        wt = float(white[y0:y0 + bh, x0:x0 + bw].mean())
        if e / base > 2.2 and wt > 0.03:
            out.append({"corner": name, "edge_density_ratio": round(e / base, 2), "white_fraction": round(wt, 3),
                        "box": [x0, y0, x0 + bw, y0 + bh],
                        "note": "corner is busier and whiter than the frame: look for a channel logo, watermark or player UI; "
                                "pass --mask x0,y0,x1,y1 to paint it out of the matching frame"})
    return out


def _nice_step(span: int) -> int:
    """Choose a clean round minor-grid interval (25, 50, 100, 200 px) for readable coordinate labels."""
    target = max(25.0, span / 16.0)
    for s in (25, 50, 100, 200, 250, 500):
        if s >= target:
            return s
    return 500


def grid_image(frame: Image.Image) -> Image.Image:
    """Frame with clean round-interval labelled pixel grid lines for reading off feature positions."""
    im = frame.copy()
    d = ImageDraw.Draw(im, "RGBA")
    w, h = im.size
    f = _vendor.font(max(12, w // 70))
    step_x, step_y = _nice_step(w), _nice_step(h)
    for idx, x in enumerate(range(0, w, step_x)):
        major = (idx % 2 == 0)
        d.line([(x, 0), (x, h)], fill=(255, 255, 0, 165 if major else 75), width=1)
        if major:
            lbl = str(x)
            tw = int(d.textlength(lbl, font=f))
            d.rectangle([x + 2, 2, x + tw + 8, f.size + 6], fill=(0, 0, 0, 175))
            d.text((x + 4, 2), lbl, fill=(255, 255, 0, 255), font=f)
    for idx, y in enumerate(range(0, h, step_y)):
        major = (idx % 2 == 0)
        d.line([(0, y), (w, y)], fill=(0, 255, 255, 165 if major else 75), width=1)
        if major and y > 0:
            lbl = str(y)
            tw = int(d.textlength(lbl, font=f))
            d.rectangle([2, y + 2, tw + 8, y + f.size + 6], fill=(0, 0, 0, 175))
            d.text((4, y + 2), lbl, fill=(0, 255, 255, 255), font=f)
    return im


def clean(image: Path, out_dir: Path, masks: list[tuple[int, int, int, int]], sub_band: tuple[int, int] | None,
          keep_bars: bool, no_sub: bool = False) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    im = load(image)
    W, H = im.size
    rgb = np.asarray(im)
    bars = {"top": 0, "bottom": 0, "left": 0, "right": 0} if keep_bars else bar_runs(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    x0, y0 = bars["left"], bars["top"]
    x1, y1 = W - bars["right"], H - bars["bottom"]
    if x1 - x0 < 64 or y1 - y0 < 64:
        x0, y0, x1, y1 = 0, 0, W, H
        bars = {"top": 0, "bottom": 0, "left": 0, "right": 0}
    frgb = rgb[y0:y1, x0:x1]
    frame = im if (x0, y0, x1, y1) == (0, 0, W, H) else im.crop((x0, y0, x1, y1))
    fh, fw = frgb.shape[:2]

    if no_sub:
        band = None
    elif sub_band:
        sy0, sy1 = max(0, sub_band[0] - y0), min(fh, sub_band[1] - y0)
        if sy1 <= sy0:
            raise SystemExit(f"invalid --sub-band {sub_band[0]},{sub_band[1]}: bottom must exceed top inside frame")
        band = {"y0": sy0, "y1": sy1, "x0": 0, "x1": fw, "stroke_rows": None, "confidence": "given"}
    else:
        band = subtitle_band(frgb)

    fm: list[list[int]] = []
    for mx0, my0, mx1, my1 in masks:
        a, b = max(0, mx0 - x0), max(0, my0 - y0)
        c, d = min(fw, mx1 - x0), min(fh, my1 - y0)
        if c - a > 2 and d - b > 2:
            fm.append([a, b, c, d])
    if band:
        fm.append([band["x0"], band["y0"], band["x1"], band["y1"]])
    fm.sort(key=lambda b: (b[1], b[0]))

    frame_path = out_dir / "frame.jpg"
    frame.save(frame_path, quality=93)
    if fm:
        match = frgb.copy()
        for a, b, c, d in fm:
            region = frgb[b:d, a:c]
            if region.size:
                match[b:d, a:c] = np.median(region.reshape(-1, 3), axis=0).astype(np.uint8)
        Image.fromarray(match).save(out_dir / "frame_match.jpg", quality=93)
    else:
        shutil.copyfile(frame_path, out_dir / "frame_match.jpg")
    if band and band["y0"] >= 32:
        frame.crop((0, 0, fw, band["y0"])).save(out_dir / "frame_nosub.jpg", quality=93)
    else:
        shutil.copyfile(frame_path, out_dir / "frame_nosub.jpg")
    grid_image(frame).save(out_dir / "frame_grid.jpg", quality=88)

    aspect = fw / fh
    info = {
        "image": str(image),
        "size": [W, H],
        "bars_px": bars,
        "crop": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
        "frame_size": [fw, fh],
        "aspect": round(aspect, 4),
        "format": format_reading(aspect),
        "subtitle_band": band,
        "masks_frame_px": fm,
        "skip_boxes_frac": [[round(a / fw, 4), round(b / fh, 4), round(c / fw, 4), round(d / fh, 4)] for a, b, c, d in fm],
        "colour": colour_reading(frgb),
        "grain": grain_reading(frgb),
        "watermark_hints": watermark_hints(frgb),
        "files": {"frame": str(out_dir / "frame.jpg"), "frame_nosub": str(out_dir / "frame_nosub.jpg"),
                  "frame_match": str(out_dir / "frame_match.jpg"), "frame_grid": str(out_dir / "frame_grid.jpg")},
    }
    (out_dir / "still.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "still.md").write_text(md(info), encoding="utf-8")
    return info


def md(i: dict) -> str:
    b = i["bars_px"]
    lines = [f"# Still: {i['image']}", "",
             f"- Original {i['size'][0]}×{i['size'][1]}; bars removed: top {b['top']}, bottom {b['bottom']}, "
             f"left {b['left']}, right {b['right']} px → frame {i['frame_size'][0]}×{i['frame_size'][1]}",
             f"- Aspect {i['aspect']} → {i['format']['format']} ({i['format']['note']})",
             f"- Colour: {i['colour']['reading']} (mean saturation {i['colour']['mean_saturation']})",
             f"- Grain: {i['grain']['reading']} (sigma {i['grain']['sigma']})"]
    if i["subtitle_band"]:
        s = i["subtitle_band"]
        lines.append(f"- Subtitle band: rows {s['y0']}–{s['y1']}, columns {s['x0']}–{s['x1']} ({s['confidence']} confidence) "
                     "→ masked out via skip_boxes_frac in reframe.py, painted flat in frame_match.jpg, cropped in frame_nosub.jpg "
                     "(pass --no-sub if this is a false positive)")
    else:
        lines.append("- Subtitle band: none detected (pass --sub-band y0,y1 or --mask if one is visible)")
    for h in i["watermark_hints"]:
        lines.append(f"- Possible watermark at {h['corner']}: {h['note']}")
    lines += ["", "These are readings of the frame, not evidence of a place. Use them to decide which film facts to look up "
              "and which parts of the frame to keep out of matching."]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("clean")
    c.add_argument("image", type=Path)
    c.add_argument("--out-dir", type=Path, required=True)
    c.add_argument("--mask", action="append", default=[], type=lambda s: tuple(int(v) for v in s.split(",")),
                   help="x0,y0,x1,y1 in original-image pixels: exclude this box from matching (logos, watermarks, player UI)")
    sub_grp = c.add_mutually_exclusive_group()
    sub_grp.add_argument("--sub-band", type=lambda s: tuple(int(v) for v in s.split(",")),
                         help="y0,y1 in original-image pixels: force the subtitle band")
    sub_grp.add_argument("--no-sub", action="store_true", help="disable automatic subtitle-band detection")
    c.add_argument("--keep-bars", action="store_true", help="do not crop letterbox/pillarbox bars")
    args = ap.parse_args()
    if args.cmd == "clean":
        info = clean(args.image, args.out_dir, args.mask, args.sub_band, args.keep_bars, args.no_sub)
        print(md(info))
        print(f"-> {args.out_dir / 'still.json'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
