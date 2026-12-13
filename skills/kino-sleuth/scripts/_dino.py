#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless", "torch", "transformers", "socksio", "pysocks", "requests"]
# ///
"""Optional DINOv2 semantic + dense-patch geometric matcher for kino-sleuth.

Invoked lazily by reframe.py and thennow.py only when pixel-gradient RootSIFT struggles across
decades, colour grading, twilight/night lighting, snow/season changes, or heavy foreground actors.
Shares the exact same facebook/dinov2-small model cached by vendored geo-sleuth/scripts/match.py
(no API key, no paid service).

Subcommands:
  rank-views  --still PATH --views-json PATH [--skip x0,y0,x1,y1 ...] [--top 12] --out PATH
  align-pair  --still PATH --target PATH [--skip x0,y0,x1,y1 ...] --out PATH
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402
from _device import torch_device  # noqa: E402
from _net import model_proxy_env  # noqa: E402

MODEL_ID = "facebook/dinov2-small"
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 3, 1, 1)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 3, 1, 1)


class DinoMatcher:
    """Batched DINOv2 global + dense patch-token extractor and geometric RANSAC verifier."""

    def __init__(self, proxy: str | None = None):
        model_proxy_env(proxy)
        import torch
        from transformers import AutoModel

        self.torch = torch
        self.dev = torch_device(torch)
        t0 = time.time()
        self.model = AutoModel.from_pretrained(MODEL_ID).to(self.dev).eval()
        print(f"dino {MODEL_ID} ready ({self.dev}, {time.time() - t0:.1f}s)", file=sys.stderr)

    def _prep_tensor(self, bgr: np.ndarray, max_patches: int = 30) -> tuple[np.ndarray, int, int]:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        scale = (max_patches * 14) / float(max(h, w))
        nw = max(14, int(round(w * scale / 14.0)) * 14)
        nh = max(14, int(round(h * scale / 14.0)) * 14)
        resized = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
        arr = (resized.astype(np.float32) / 255.0).transpose(2, 0, 1)
        arr = (arr - MEAN[0]) / STD[0]
        return arr, nh // 14, nw // 14

    def extract_one(self, bgr: np.ndarray, max_patches: int = 30) -> tuple[np.ndarray, np.ndarray]:
        """Returns (patches [Hp, Wp, D], global_vec [2D]) both L2-normalised."""
        arr, hp, wp = self._prep_tensor(bgr, max_patches=max_patches)
        x = self.torch.from_numpy(arr[None]).to(self.dev)
        with self.torch.no_grad():
            h = self.model(pixel_values=x).last_hidden_state[0]
            cls = h[0]
            patches = h[1:]
            cls_n = cls / cls.norm().clamp(min=1e-6)
            pm = patches.mean(0)
            pm_n = pm / pm.norm().clamp(min=1e-6)
            glob = self.torch.cat([cls_n, pm_n])
            glob = (glob / glob.norm().clamp(min=1e-6)).float().cpu().numpy()
            p_norm = (patches / patches.norm(dim=1, keepdim=True).clamp(min=1e-6)).float().cpu().numpy()
        return p_norm.reshape(hp, wp, -1), glob

    def extract_batch_global(self, bgrs: list[np.ndarray], size: tuple[int, int] = (280, 210),
                             batch: int = 16) -> np.ndarray:
        """Fast batched global CLS+patch-mean embeddings for same-aspect tangent views -> (N, 2D)."""
        tw, th = (size[0] // 14) * 14, (size[1] // 14) * 14
        arrays = []
        for im in bgrs:
            rgb = cv2.cvtColor(cv2.resize(im, (tw, th), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
            arr = (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)
            arrays.append((arr - MEAN[0]) / STD[0])
        out = []
        with self.torch.no_grad():
            for i in range(0, len(arrays), batch):
                x = self.torch.from_numpy(np.stack(arrays[i:i + batch])).to(self.dev)
                h = self.model(pixel_values=x).last_hidden_state
                cls = h[:, 0]
                pm = h[:, 1:].mean(1)
                cls = cls / cls.norm(dim=1, keepdim=True).clamp(min=1e-6)
                pm = pm / pm.norm(dim=1, keepdim=True).clamp(min=1e-6)
                g = self.torch.cat([cls, pm], dim=1)
                g = g / g.norm(dim=1, keepdim=True).clamp(min=1e-6)
                out.append(g.float().cpu().numpy())
        return np.concatenate(out, axis=0) if out else np.zeros((0, 768), dtype=np.float32)

    def multi_crop_global(self, bgr: np.ndarray,
                          focus: list[tuple[float, float, float, float]] | None = None) -> np.ndarray:
        """Global vectors of focus region(s) or full frame + multi-crops to tolerate actors & VFX skies."""
        h, w = bgr.shape[:2]
        crops = []
        if focus:
            for x0, y0, x1, y1 in focus:
                cx0, cy0, cx1, cy1 = max(0, int(x0 * w)), max(0, int(y0 * h)), min(w, int(x1 * w)), min(h, int(y1 * h))
                if cx1 - cx0 >= 32 and cy1 - cy0 >= 32:
                    crops.append(bgr[cy0:cy1, cx0:cx1])
        if not crops:
            crops = [
                bgr,
                bgr[int(h * 0.1):int(h * 0.9), int(w * 0.1):int(w * 0.9)],
                bgr[:, :int(w * 0.65)],
                bgr[:, int(w * 0.35):],
                bgr[int(h * 0.35):, :],
            ]
        return self.extract_batch_global(crops, size=(280, 210), batch=8)


def _valid_patch_mask(hp: int, wp: int, skip: list[tuple[float, float, float, float]],
                      focus: list[tuple[float, float, float, float]] | None = None) -> np.ndarray:
    mask = np.zeros((hp, wp), dtype=bool) if focus else np.ones((hp, wp), dtype=bool)
    if focus:
        for x0, y0, x1, y1 in focus:
            for r in range(hp):
                yc = (r + 0.5) / hp
                if not (y0 <= yc <= y1):
                    continue
                for c in range(wp):
                    xc = (c + 0.5) / wp
                    if x0 <= xc <= x1:
                        mask[r, c] = True
    for x0, y0, x1, y1 in skip:
        for r in range(hp):
            yc = (r + 0.5) / hp
            if not (y0 <= yc <= y1):
                continue
            for c in range(wp):
                xc = (c + 0.5) / wp
                if x0 <= xc <= x1:
                    mask[r, c] = False
    return mask.ravel()


def match_dense_patches(pa: np.ndarray, ga: np.ndarray, size_a: tuple[int, int],
                        pb: np.ndarray, gb: np.ndarray, size_b: tuple[int, int],
                        skip_a: list[tuple[float, float, float, float]] | None = None,
                        focus_a: list[tuple[float, float, float, float]] | None = None,
                        sim_thr: float = 0.58) -> dict:
    """Mutual-nearest-neighbour dense patch matching + RANSAC homography with strict chirality/aspect checks."""
    ha_p, wa_p, d = pa.shape
    hb_p, wb_p, _ = pb.shape
    Wa, Ha = size_a
    Wb, Hb = size_b
    g_sim = float(ga @ gb)

    fa = pa.reshape(-1, d)
    fb = pb.reshape(-1, d)
    valid_a = _valid_patch_mask(ha_p, wa_p, skip_a or [], focus_a or None)
    sim = fa @ fb.T
    if not valid_a.all():
        sim[~valid_a, :] = -2.0

    a2b = sim.argmax(axis=1)
    b2a = sim.argmax(axis=0)
    idx_a = np.arange(len(fa))
    best_sim = sim[idx_a, a2b]
    mnn = valid_a & (b2a[a2b] == idx_a) & (best_sim >= sim_thr)
    ia = idx_a[mnn]
    ib = a2b[mnn]
    m_sims = best_sim[mnn]
    if len(ia) < 6:
        return {"glob_sim": round(g_sim, 4), "mnn": int(len(ia)), "inliers": 0, "mean_inlier_sim": 0.0,
                "spread": 0.0, "zoom": 0.0, "roll": 0.0, "H": None}

    src = np.stack([((ia % wa_p) + 0.5) / wa_p * Wa, ((ia // wa_p) + 0.5) / ha_p * Ha], axis=1).astype(np.float32)
    dst = np.stack([((ib % wb_p) + 0.5) / wb_p * Wb, ((ib // wb_p) + 0.5) / hb_p * Hb], axis=1).astype(np.float32)
    tol = max(Wb, Hb) / float(max(wb_p, hb_p)) * 1.65
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, tol)
    if H is None or inl is None:
        return {"glob_sim": round(g_sim, 4), "mnn": int(len(ia)), "inliers": 0, "mean_inlier_sim": 0.0,
                "spread": 0.0, "zoom": 0.0, "roll": 0.0, "H": None}

    mask = inl.ravel().astype(bool)
    n = int(mask.sum())
    if n < 6:
        return {"glob_sim": round(g_sim, 4), "mnn": int(len(ia)), "inliers": n, "mean_inlier_sim": 0.0,
                "spread": 0.0, "zoom": 0.0, "roll": 0.0, "H": None}

    pts_src = src[mask]
    pts_dst = dst[mask]
    denom = pts_src @ H[2, :2] + H[2, 2]
    orient = float(np.linalg.det(H)) * denom
    if not np.all(np.isfinite(orient) & (orient > 0)):
        return {"glob_sim": round(g_sim, 4), "mnn": int(len(ia)), "inliers": 0, "mean_inlier_sim": 0.0,
                "spread": 0.0, "zoom": 0.0, "roll": 0.0, "H": None}

    box = (pts_src[:, 0].max() - pts_src[:, 0].min()) * (pts_src[:, 1].max() - pts_src[:, 1].min())
    spread = float(min(1.0, box / float(Wa * Ha)))
    probe = np.float32([[Wa / 2, Ha / 2], [Wa / 2 + 10, Ha / 2], [Wa / 2, Ha / 2 + 10]]).reshape(-1, 1, 2)
    q = cv2.perspectiveTransform(probe, H).reshape(-1, 2)
    vx, vy = q[1] - q[0], q[2] - q[0]
    nx, ny = float(np.linalg.norm(vx) / 10.0), float(np.linalg.norm(vy) / 10.0)
    if nx < 1e-4 or ny < 1e-4 or max(nx / ny, ny / nx) > 2.2:
        return {"glob_sim": round(g_sim, 4), "mnn": int(len(ia)), "inliers": 0, "mean_inlier_sim": 0.0,
                "spread": 0.0, "zoom": 0.0, "roll": 0.0, "H": None}
    s = math.sqrt(nx * ny)
    zoom = float(s / (Wb / float(Wa)))
    roll = float(math.degrees(math.atan2(vx[1], vx[0])))
    mean_sim = float(m_sims[mask].mean())
    return {
        "glob_sim": round(g_sim, 4),
        "mnn": int(len(ia)),
        "inliers": n,
        "mean_inlier_sim": round(mean_sim, 4),
        "spread": round(spread, 3),
        "zoom": round(zoom, 3),
        "roll": round(roll, 1),
        "H": H.tolist(),
    }


def cmd_rank_views(args) -> None:
    matcher = DinoMatcher(args.proxy)
    still = _vendor.imread_unicode(str(args.still))
    if still is None:
        raise SystemExit(f"cannot read still {args.still}")
    skip = [tuple(float(v) for v in s.split(",")) for s in (args.skip or [])]
    focus = [tuple(float(v) for v in s.split(",")) for s in (getattr(args, "focus", None) or [])]
    views_meta = json.loads(Path(args.views_json).read_text(encoding="utf-8"))
    # Keep only one batch of decoded views and their tensors in memory. The
    # small global vectors preserve input order and the original median/ranking.
    q_crops = matcher.multi_crop_global(still, focus=focus)  # (C, D)
    batch_size = 16
    batch, embeddings, valid_meta = [], [], []
    for item in views_meta:
        im = _vendor.imread_unicode(item["file"])
        if im is None:
            continue
        valid_meta.append(item)
        batch.append(im)
        if len(batch) == batch_size:
            embeddings.append(matcher.extract_batch_global(batch, batch=batch_size))
            batch.clear()
    if batch:
        embeddings.append(matcher.extract_batch_global(batch, batch=batch_size))
        batch.clear()
    if not valid_meta:
        raise SystemExit("no readable candidate views")
    v_globs = np.concatenate(embeddings, axis=0)  # (N, D)
    sims = (v_globs @ q_crops.T).max(axis=1)  # (N,)
    med_sim = float(np.median(sims))
    order = np.argsort(-sims)

    pa, ga = matcher.extract_one(still, max_patches=args.patches)
    Wa, Ha = still.shape[1], still.shape[0]
    rows = []
    for rank, idx in enumerate(order[: args.top]):
        idx_i = int(idx)
        item = valid_meta[idx_i]
        im = _vendor.imread_unicode(item["file"])
        if im is None:  # File removed between the global and dense passes.
            continue
        pb, gb = matcher.extract_one(im, max_patches=args.patches)
        m = match_dense_patches(pa, ga, (Wa, Ha), pb, gb, (im.shape[1], im.shape[0]),
                                skip_a=skip, focus_a=focus, sim_thr=args.sim_thr)
        rows.append({
            **item,
            "crop_sim": round(float(sims[idx_i]), 4),
            "sim_above_median": round(float(sims[idx_i] - med_sim), 4),
            **m,
        })
    # Sort by combined semantic-geometric strength: valid homography inliers weighted by patch similarity & crop_sim
    rows.sort(key=lambda r: (-(r["inliers"] * r["mean_inlier_sim"] * max(0.2, r["crop_sim"])) if r["H"] else 0.0,
                             -r["crop_sim"]))
    out = {"median_crop_sim": round(med_sim, 4), "total_views": len(valid_meta), "top": rows}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def cmd_align_pair(args) -> None:
    matcher = DinoMatcher(args.proxy)
    still = _vendor.imread_unicode(str(args.still))
    target = _vendor.imread_unicode(str(args.target))
    if still is None or target is None:
        raise SystemExit("cannot read --still or --target")
    skip = [tuple(float(v) for v in s.split(",")) for s in (args.skip or [])]
    pa, ga = matcher.extract_one(still, max_patches=args.patches)
    pb, gb = matcher.extract_one(target, max_patches=args.patches)
    res = match_dense_patches(pa, ga, (still.shape[1], still.shape[0]),
                              pb, gb, (target.shape[1], target.shape[0]),
                              skip_a=skip, sim_thr=args.sim_thr)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"dino align-pair: glob_sim={res['glob_sim']} mnn={res['mnn']} inliers={res['inliers']} "
          f"mean_sim={res['mean_inlier_sim']} spread={res['spread']} zoom={res['zoom']} roll={res['roll']}")



def cmd_align_pairs(args) -> None:
    """Align one still against a list of target images in a single model load."""
    matcher = DinoMatcher(args.proxy)
    still = _vendor.imread_unicode(str(args.still))
    if still is None:
        raise SystemExit(f"cannot read still {args.still}")
    skip = [tuple(float(v) for v in s.split(",")) for s in (args.skip or [])]
    focus = [tuple(float(v) for v in s.split(",")) for s in (args.focus or [])]
    pa, ga = matcher.extract_one(still, max_patches=args.patches)
    targets = json.loads(Path(args.targets_json).read_text(encoding="utf-8"))
    results = []
    for item in targets:
        im = _vendor.imread_unicode(item["file"])
        if im is None:
            results.append({**item, "error": "unreadable"})
            continue
        pb, gb = matcher.extract_one(im, max_patches=args.patches)
        res = match_dense_patches(pa, ga, (still.shape[1], still.shape[0]),
                                  pb, gb, (im.shape[1], im.shape[0]),
                                  skip_a=skip, focus_a=focus, sim_thr=args.sim_thr)
        results.append({**item, **res})
    Path(args.out).write_text(json.dumps({"results": results}, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proxy", default=None, help=_vendor.PROXY_HELP)
    sub = ap.add_subparsers(dest="cmd", required=True)

    rv = sub.add_parser("rank-views")
    rv.add_argument("--still", type=Path, required=True)
    rv.add_argument("--views-json", type=Path, required=True)
    rv.add_argument("--skip", action="append", default=[])
    rv.add_argument("--focus", action="append", default=[])
    rv.add_argument("--top", type=int, default=12)
    rv.add_argument("--patches", type=int, default=30)
    rv.add_argument("--sim-thr", type=float, default=0.58)
    rv.add_argument("--out", type=Path, required=True)

    apair = sub.add_parser("align-pair")
    apair.add_argument("--still", type=Path, required=True)
    apair.add_argument("--target", type=Path, required=True)
    apair.add_argument("--skip", action="append", default=[])
    apair.add_argument("--focus", action="append", default=[])
    apair.add_argument("--patches", type=int, default=32)
    apair.add_argument("--sim-thr", type=float, default=0.58)
    apair.add_argument("--out", type=Path, required=True)

    apairs = sub.add_parser("align-pairs")
    apairs.add_argument("--still", type=Path, required=True)
    apairs.add_argument("--targets-json", type=Path, required=True)
    apairs.add_argument("--skip", action="append", default=[])
    apairs.add_argument("--focus", action="append", default=[])
    apairs.add_argument("--patches", type=int, default=32)
    apairs.add_argument("--sim-thr", type=float, default=0.58)
    apairs.add_argument("--out", type=Path, required=True)

    # reframe.py and thennow.py append --proxy after the subcommand. Keep
    # supporting the global option as well, even when the subparser omits it.
    for parser in (rv, apair, apairs):
        parser.add_argument("--proxy", default=argparse.SUPPRESS, help=_vendor.PROXY_HELP)
    args = ap.parse_args()
    {"rank-views": cmd_rank_views, "align-pair": cmd_align_pair, "align-pairs": cmd_align_pairs}[args.cmd](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
