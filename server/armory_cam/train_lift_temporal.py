"""Train and export LiftTemporalNet (dilated 1D TCN) for ArmoryCam.

Reads ``S:\\ArmoryCam\\training\\lift_temporal_dataset.npz``, performs 5-fold
``GroupKFold`` cross-validation grouped by workout date (zero same-day leakage),
augments ONLY the training split with real pre/post idle boundary splicing,
compares out-of-fold boundary MAE directly against ``lift_detector.detect_lift_blocks_from_pose``,
exports dynamic-axis ``lift_temporal.onnx`` (< 2 MB, standardized inside the ONNX graph),
and benchmarks PyTorch vs CPU ``onnxruntime`` parity and latency.

Usage:
    python server/armory_cam/train_lift_temporal.py
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from sklearn.metrics import f1_score, roc_auc_score
from sklearn.model_selection import GroupKFold

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import export_temporal_dataset as etd  # noqa: E402
import lift_detector  # noqa: E402

DEFAULT_DATASET = Path(r"S:\ArmoryCam\training\lift_temporal_dataset.npz")
DEFAULT_OUT_ONNX = Path(r"S:\ArmoryCam\models\lift_temporal.onnx")
DEFAULT_OUT_META = Path(r"S:\ArmoryCam\models\lift_temporal_meta.json")
SAMPLE_DT = 0.2


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


class ResidualTCNBlock(nn.Module):
    def __init__(self, channels: int, kernel_size: int = 5, dilation: int = 1, dropout: float = 0.15):
        super().__init__()
        pad = (kernel_size - 1) * dilation // 2
        self.conv1 = nn.Conv1d(channels, channels, kernel_size, padding=pad, dilation=dilation)
        self.norm1 = nn.GroupNorm(8, channels)
        self.conv2 = nn.Conv1d(channels, channels, kernel_size, padding=pad, dilation=dilation)
        self.norm2 = nn.GroupNorm(8, channels)
        self.drop = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = F.silu(self.norm1(self.conv1(x)))
        out = self.drop(out)
        out = self.norm2(self.conv2(out))
        out = self.drop(out)
        return F.silu(x + out)


class LiftTemporalNet(nn.Module):
    """Compact dilated 1D TCN with built-in input standardization buffers.

    Inputs:
        features: ``[B, T, 28]`` raw float32 features matching ``FEATURE_NAMES``.
    Outputs:
        active_logits: ``[B, T]`` per-frame active-lift logits.
        rep_density:   ``[B, T]`` non-negative rep-rate per 0.2s frame.
    """

    def __init__(
        self,
        in_dim: int = 28,
        hidden: int = 64,
        dilations: tuple[int, ...] = (1, 2, 4, 8, 16),
        kernel_size: int = 5,
        dropout: float = 0.15,
    ):
        super().__init__()
        self.register_buffer("feat_mean", torch.zeros(1, 1, in_dim, dtype=torch.float32))
        self.register_buffer("feat_std", torch.ones(1, 1, in_dim, dtype=torch.float32))
        self.in_proj = nn.Sequential(
            nn.Conv1d(in_dim, hidden, kernel_size=1),
            nn.GroupNorm(8, hidden),
            nn.SiLU(),
        )
        self.blocks = nn.Sequential(
            *[ResidualTCNBlock(hidden, kernel_size=kernel_size, dilation=d, dropout=dropout) for d in dilations]
        )
        self.active_head = nn.Conv1d(hidden, 1, kernel_size=1)
        self.rep_head = nn.Conv1d(hidden, 1, kernel_size=1)

    def set_norm_stats(self, mean: np.ndarray, std: np.ndarray) -> None:
        m = torch.tensor(mean.astype(np.float32)).view(1, 1, -1)
        s = torch.tensor(np.maximum(std, 1e-4).astype(np.float32)).view(1, 1, -1)
        with torch.no_grad():
            self.feat_mean.copy_(m)
            self.feat_std.copy_(s)

    def forward(self, features: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        x = (features - self.feat_mean) / self.feat_std
        x = torch.clamp(x, -8.0, 8.0)
        x = x.transpose(1, 2)  # [B, C, T]
        h = self.blocks(self.in_proj(x))
        active_logits = self.active_head(h).squeeze(1)  # [B, T]
        rep_density = F.softplus(self.rep_head(h).squeeze(1))  # [B, T]
        return active_logits, rep_density


def load_dataset(npz_path: Path) -> list[dict[str, Any]]:
    data = np.load(npz_path, allow_pickle=False)
    feats = data["features"].astype(np.float32)
    times = data["times"].astype(np.float32)
    labels = data["labels"].astype(np.float32)
    offsets = data["offsets"].astype(np.int32)
    clip_ids = data["clip_ids"]
    group_keys = data["group_keys"]
    tiers = data["tiers"]
    trim_start = data["trim_start"].astype(np.float32)
    trim_end = data["trim_end"].astype(np.float32)
    duration = data["duration"].astype(np.float32)
    weights = data["weights"].astype(np.float32)
    gt_reps = data["gt_reps"].astype(np.float32)
    has_margin = data["has_margin"].astype(bool)
    ex_ids = data["ex_ids"] if "ex_ids" in data.files else np.array([""] * len(clip_ids))
    ex_names = data["ex_names"] if "ex_names" in data.files else np.array([""] * len(clip_ids))
    cameras = data["cameras"] if "cameras" in data.files else np.array([""] * len(clip_ids))
    is_unilateral = data["is_unilateral"].astype(bool) if "is_unilateral" in data.files else np.zeros(len(clip_ids), dtype=bool)

    samples: list[dict[str, Any]] = []
    for i in range(len(clip_ids)):
        s, e = int(offsets[i]), int(offsets[i + 1])
        if e - s < 5:
            continue
        samples.append(
            {
                "idx": i,
                "clip_id": str(clip_ids[i]),
                "group": str(group_keys[i]),
                "tier": str(tiers[i]),
                "ex_id": str(ex_ids[i]),
                "ex_name": str(ex_names[i]),
                "camera": str(cameras[i]),
                "is_unilateral": bool(is_unilateral[i]),
                "features": feats[s:e].copy(),
                "times": times[s:e].copy(),
                "labels": labels[s:e].copy(),
                "trim_start": float(trim_start[i]),
                "trim_end": float(trim_end[i]),
                "duration": float(duration[i]),
                "weight": float(weights[i]),
                "gt_reps": float(gt_reps[i]),
                "has_margin": bool(has_margin[i]),
                "is_negative": str(tiers[i]) in ("confirmed_negative", "mined_negative"),
                "is_confirmed_negative": str(tiers[i]) == "confirmed_negative",
                "is_mined_negative": str(tiers[i]) == "mined_negative",
            }
        )
    return samples


def compute_norm_stats(samples: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray]:
    mat = np.concatenate([s["features"] for s in samples], axis=0)
    mean = np.mean(mat, axis=0).astype(np.float32)
    std = np.std(mat, axis=0).astype(np.float32)
    std = np.where(std < 1e-3, 1.0, std).astype(np.float32)
    return mean, std


def harvest_idle_snippets(samples: list[dict[str, Any]], min_len: int = 4) -> list[np.ndarray]:
    """Harvest real pre-lift and post-lift idle snippets from training-fold clips only."""
    snippets: list[np.ndarray] = []
    for s in samples:
        feats = s["features"]
        times = s["times"]
        if s["is_negative"]:
            if len(feats) >= min_len:
                snippets.append(feats.copy())
            continue
        ts = s["trim_start"]
        te = s["trim_end"]
        pre_idx = np.where(times < ts - 0.6)[0]
        if len(pre_idx) >= min_len:
            snippets.append(feats[pre_idx].copy())
        post_idx = np.where(times > te + 0.6)[0]
        if len(post_idx) >= min_len:
            snippets.append(feats[post_idx].copy())
    return snippets


def _sample_idle_chunk(snippets: list[np.ndarray], target_len: int, rng: random.Random) -> np.ndarray:
    if target_len <= 0:
        return np.zeros((0, 28), dtype=np.float32)
    if not snippets:
        return np.zeros((target_len, 28), dtype=np.float32)
    parts: list[np.ndarray] = []
    remaining = target_len
    while remaining > 0:
        snip = rng.choice(snippets)
        if len(snip) <= remaining:
            parts.append(snip)
            remaining -= len(snip)
        else:
            start = rng.randint(0, len(snip) - remaining)
            parts.append(snip[start : start + remaining])
            remaining = 0
    return np.concatenate(parts, axis=0).astype(np.float32)


def _augment_features(feats: np.ndarray, rng: random.Random) -> np.ndarray:
    """Light coordinate jitter & short dropout bursts (no horizontal flip on fixed wall cameras)."""
    out = feats.copy()
    present = out[:, 0] > 0.5
    # Light coordinate jitter on present frames
    if rng.random() < 0.8:
        noise = np.random.normal(0.0, 0.005, size=out.shape).astype(np.float32)
        noise[:, 0] = 0.0
        noise[:, 25:27] = 0.0  # binary lying/iso flags
        out[present] += noise[present]
    # Short 1-3 frame dropout burst
    if rng.random() < 0.25 and len(out) > 10:
        b_len = rng.randint(1, 3)
        b_pos = rng.randint(0, len(out) - b_len)
        out[b_pos : b_pos + b_len, :22] = 0.0
    return out


def build_augmented_batch(
    train_samples: list[dict[str, Any]],
    idle_snippets: list[np.ndarray],
    rng: random.Random,
    *,
    batch_size: int = 16,
    neg_prob: float = 0.28,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Generate one padded batch with balanced positive/negative sampling & idle boundary splicing."""
    batch_x: list[np.ndarray] = []
    batch_y: list[np.ndarray] = []
    batch_m: list[np.ndarray] = []
    batch_w: list[float] = []
    batch_reps: list[float] = []

    pos_samples = [s for s in train_samples if not s["is_negative"]]
    neg_samples = [s for s in train_samples if s["is_negative"]]
    conf_neg_samples = [s for s in neg_samples if s.get("is_confirmed_negative")]

    for _ in range(batch_size):
        if rng.random() < neg_prob and (neg_samples or idle_snippets):
            # Mix real full-clip negatives (human confirmed + mined tape) and synthesized idle chunks
            pick_real = bool(neg_samples) and (not idle_snippets or rng.random() < 0.62)
            if pick_real:
                # Oversample human-confirmed negatives slightly when available
                if conf_neg_samples and rng.random() < 0.40:
                    s = rng.choice(conf_neg_samples)
                else:
                    s = rng.choice(neg_samples)
                x = _augment_features(s["features"].copy(), rng)
                y = np.zeros((len(x),), dtype=np.float32)
                w = float(s["weight"])
            else:
                t_len = rng.randint(40, 220)
                if rng.random() < 0.15:
                    x = np.zeros((t_len, 28), dtype=np.float32)
                else:
                    x = _augment_features(_sample_idle_chunk(idle_snippets, t_len, rng), rng)
                y = np.zeros((t_len,), dtype=np.float32)
                w = 1.6
            batch_x.append(x)
            batch_y.append(y)
            batch_m.append(np.ones((len(x),), dtype=np.float32))
            batch_w.append(w)
            batch_reps.append(-1.0)
            continue

        s = rng.choice(pos_samples if pos_samples else train_samples)
        x = s["features"].copy()
        y = s["labels"].copy()
        rep_target = float(s["gt_reps"]) if (s["gt_reps"] > 0 and not s["is_negative"]) else -1.0

        # Randomly splice 0..10s (0..50 frames) of real idle before/after positive sequences
        if (not s["is_negative"]) and idle_snippets and rng.random() < 0.70:
            pre_len = rng.randint(0, 50)
            post_len = rng.randint(0, 50)
            chunks_x = []
            chunks_y = []
            if pre_len > 0:
                chunks_x.append(_sample_idle_chunk(idle_snippets, pre_len, rng))
                chunks_y.append(np.zeros((pre_len,), dtype=np.float32))
            chunks_x.append(x)
            chunks_y.append(y)
            if post_len > 0:
                chunks_x.append(_sample_idle_chunk(idle_snippets, post_len, rng))
                chunks_y.append(np.zeros((post_len,), dtype=np.float32))
            x = np.concatenate(chunks_x, axis=0)
            y = np.concatenate(chunks_y, axis=0)

        x = _augment_features(x, rng)
        batch_x.append(x)
        batch_y.append(y)
        batch_m.append(np.ones((len(x),), dtype=np.float32))
        batch_w.append(float(s["weight"]))
        batch_reps.append(rep_target)

    max_t = max(len(a) for a in batch_x)
    bsz = len(batch_x)
    tx = np.zeros((bsz, max_t, 28), dtype=np.float32)
    ty = np.zeros((bsz, max_t), dtype=np.float32)
    tm = np.zeros((bsz, max_t), dtype=np.float32)
    for i in range(bsz):
        tl = len(batch_x[i])
        tx[i, :tl] = batch_x[i]
        ty[i, :tl] = batch_y[i]
        tm[i, :tl] = batch_m[i]
    return (
        torch.from_numpy(tx),
        torch.from_numpy(ty),
        torch.from_numpy(tm),
        torch.tensor(batch_w, dtype=torch.float32),
        torch.tensor(batch_reps, dtype=torch.float32),
    )


def compute_loss(
    active_logits: torch.Tensor,
    rep_density: torch.Tensor,
    y: torch.Tensor,
    mask: torch.Tensor,
    sample_w: torch.Tensor,
    rep_target: torch.Tensor,
) -> torch.Tensor:
    # Masked weighted BCE
    bce = F.binary_cross_entropy_with_logits(active_logits, y, reduction="none")
    bce_per_sample = (bce * mask).sum(dim=1) / torch.clamp(mask.sum(dim=1), min=1.0)
    bce_loss = (bce_per_sample * sample_w).sum() / torch.clamp(sample_w.sum(), min=1.0)

    # Soft Dice loss on positive-containing sequences
    probs = torch.sigmoid(active_logits) * mask
    inter = (probs * y).sum(dim=1)
    denom = probs.sum(dim=1) + y.sum(dim=1)
    pos_has = (y.sum(dim=1) > 0.5).float()
    dice_per = 1.0 - (2.0 * inter + 1.0) / (denom + 1.0)
    dice_loss = (dice_per * pos_has * sample_w).sum() / torch.clamp((pos_has * sample_w).sum(), min=1.0)

    # Rep-count Huber loss over active frames where gt_reps > 0
    rep_mask = (rep_target > 0.0).float()
    rep_pred = (rep_density * torch.sigmoid(active_logits) * mask).sum(dim=1)
    if rep_mask.sum() > 0:
        rep_err = F.smooth_l1_loss(rep_pred, torch.clamp(rep_target, min=0.0), beta=1.0, reduction="none")
        rep_loss = (rep_err * rep_mask).sum() / torch.clamp(rep_mask.sum(), min=1.0)
    else:
        rep_loss = active_logits.sum() * 0.0

    # Clip-level peak false-positive suppression on negative sequences (targets top-6 ~1.2s spikes)
    neg_has = (y.sum(dim=1) <= 0.5).float()
    if neg_has.sum() > 0:
        masked_logits = active_logits.masked_fill(mask <= 0.5, -20.0)
        k_top = min(6, active_logits.shape[1])
        topk_vals = torch.topk(masked_logits, k=k_top, dim=1).values
        neg_peak_per = F.binary_cross_entropy_with_logits(
            topk_vals, torch.zeros_like(topk_vals), reduction="none"
        ).mean(dim=1)
        neg_peak_loss = (neg_peak_per * neg_has * sample_w).sum() / torch.clamp((neg_has * sample_w).sum(), min=1.0)
    else:
        neg_peak_loss = active_logits.sum() * 0.0

    # Small smoothness regularizer to discourage flickering predictions
    if active_logits.shape[1] > 1:
        diff = torch.abs(torch.sigmoid(active_logits[:, 1:]) - torch.sigmoid(active_logits[:, :-1]))
        diff_m = mask[:, 1:] * mask[:, :-1]
        smooth_loss = (diff * diff_m).sum() / torch.clamp(diff_m.sum(), min=1.0)
    else:
        smooth_loss = active_logits.sum() * 0.0

    return bce_loss + 0.50 * dice_loss + 0.40 * neg_peak_loss + 0.10 * rep_loss + 0.15 * smooth_loss


def decode_active_span(
    probs: np.ndarray,
    times: np.ndarray,
    *,
    high_thr: float = 0.55,
    low_thr: float = 0.35,
    min_dur_sec: float = 2.0,
    merge_gap_sec: float = 2.5,
) -> tuple[float, float] | None:
    """Hysteresis span extraction from per-frame active probabilities."""
    n = len(probs)
    if n == 0 or len(times) == 0:
        return None
    # Smooth with a tiny 3-frame box filter
    if n >= 3:
        p = np.convolve(probs, np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="same")
    else:
        p = probs

    # Hysteresis state machine
    active = np.zeros((n,), dtype=bool)
    on = False
    for i in range(n):
        if not on and p[i] >= high_thr:
            on = True
        elif on and p[i] < low_thr:
            on = False
        active[i] = on

    # Extract raw spans
    spans: list[tuple[float, float]] = []
    start_i: int | None = None
    for i in range(n):
        if active[i] and start_i is None:
            start_i = i
        elif not active[i] and start_i is not None:
            spans.append((float(times[start_i]), float(times[i - 1])))
            start_i = None
    if start_i is not None:
        spans.append((float(times[start_i]), float(times[n - 1])))
    if not spans:
        return None

    # Merge short gaps
    merged: list[tuple[float, float]] = [spans[0]]
    for s_t, e_t in spans[1:]:
        ps, pe = merged[-1]
        if s_t - pe <= merge_gap_sec:
            merged[-1] = (ps, max(pe, e_t))
        else:
            merged.append((s_t, e_t))

    valid = [(s_t, e_t) for s_t, e_t in merged if (e_t - s_t) >= min_dur_sec]
    if not valid:
        return None
    # Return the longest valid span
    return max(valid, key=lambda ab: ab[1] - ab[0])


def train_one_model(
    train_samples: list[dict[str, Any]],
    *,
    device: torch.device,
    epochs: int = 80,
    steps_per_epoch: int = 12,
    batch_size: int = 16,
    lr: float = 2e-3,
    seed: int = 42,
    val_samples: list[dict[str, Any]] | None = None,
) -> LiftTemporalNet:
    set_seed(seed)
    rng = random.Random(seed)
    mean, std = compute_norm_stats(train_samples)
    idle_snippets = harvest_idle_snippets(train_samples)

    model = LiftTemporalNet(in_dim=28, hidden=64).to(device)
    model.set_norm_stats(mean, std)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))

    # Fixed-epoch schedule with no validation-fold checkpoint peeking (keeps CV folds honest
    # and matches final full-data training). `val_samples` is retained for signature compatibility.
    _ = val_samples
    for _ep in range(1, epochs + 1):
        model.train()
        for _ in range(steps_per_epoch):
            x, y, m, w, reps = build_augmented_batch(
                train_samples,
                idle_snippets,
                rng,
                batch_size=batch_size,
            )
            x, y, m, w, reps = x.to(device), y.to(device), m.to(device), w.to(device), reps.to(device)
            opt.zero_grad(set_to_none=True)
            logits, rep_d = model(x)
            loss = compute_loss(logits, rep_d, y, m, w, reps)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
        sched.step()

    model.eval()
    return model


@torch.no_grad()
def predict_sample(
    model: LiftTemporalNet,
    features: np.ndarray,
    device: torch.device,
) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    x = torch.from_numpy(features[None, :, :].astype(np.float32)).to(device)
    logits, rep_d = model(x)
    probs = torch.sigmoid(logits).squeeze(0).cpu().numpy()
    rd = rep_d.squeeze(0).cpu().numpy()
    return probs.astype(np.float32), rd.astype(np.float32)


def evaluate_samples(
    model: LiftTemporalNet,
    samples: list[dict[str, Any]],
    device: torch.device,
) -> dict[str, Any]:
    all_y: list[np.ndarray] = []
    all_p: list[np.ndarray] = []
    start_errs: list[float] = []
    end_errs: list[float] = []
    rep_errs: list[float] = []
    neg_total = 0
    neg_rejected = 0
    conf_neg_total = 0
    conf_neg_rejected = 0
    mined_neg_total = 0
    mined_neg_rejected = 0
    missed_pos = 0

    for s in samples:
        probs, rd = predict_sample(model, s["features"], device)
        y = s["labels"]
        all_y.append(y)
        all_p.append(probs)

        span = decode_active_span(probs, s["times"])
        if s["is_negative"]:
            neg_total += 1
            if span is None:
                neg_rejected += 1
            if s.get("is_confirmed_negative"):
                conf_neg_total += 1
                if span is None:
                    conf_neg_rejected += 1
            elif s.get("is_mined_negative"):
                mined_neg_total += 1
                if span is None:
                    mined_neg_rejected += 1
            continue

        if s["has_margin"]:
            if span is not None:
                start_errs.append(abs(span[0] - s["trim_start"]))
                end_errs.append(abs(span[1] - s["trim_end"]))
            else:
                missed_pos += 1
                # Penalize complete miss with full set half-duration
                dur_set = max(1.0, s["trim_end"] - s["trim_start"])
                start_errs.append(dur_set * 0.5)
                end_errs.append(dur_set * 0.5)

        if s["gt_reps"] > 0:
            pred_reps = float(np.sum(rd * probs))
            rep_errs.append(abs(pred_reps - s["gt_reps"]))

    yy = np.concatenate(all_y)
    pp = np.concatenate(all_p)
    preds_bin = (pp >= 0.5).astype(np.int32)
    f1 = float(f1_score(yy.astype(np.int32), preds_bin, zero_division=0))
    auc = float(roc_auc_score(yy.astype(np.int32), pp)) if len(set(yy.astype(np.int32).tolist())) > 1 else None
    return {
        "frame_f1": round(f1, 4),
        "roc_auc": round(auc, 4) if auc is not None else None,
        "start_mae_sec": round(float(np.mean(start_errs)), 3) if start_errs else None,
        "end_mae_sec": round(float(np.mean(end_errs)), 3) if end_errs else None,
        "margin_clips": len(start_errs),
        "missed_margin_clips": missed_pos,
        "rep_mae": round(float(np.mean(rep_errs)), 3) if rep_errs else None,
        "rep_clips": len(rep_errs),
        "neg_rejected": neg_rejected,
        "neg_total": neg_total,
        "confirmed_neg_rejected": conf_neg_rejected,
        "confirmed_neg_total": conf_neg_total,
        "mined_neg_rejected": mined_neg_rejected,
        "mined_neg_total": mined_neg_total,
    }


def evaluate_baseline_detector(
    samples: list[dict[str, Any]],
    root: Path = Path(r"S:\ArmoryCam"),
) -> dict[str, Any]:
    """Apples-to-apples calibrated baseline using ``lift_detector.detect_lift_blocks_from_pose``.

    Matches live production settings: loads ``pose_profiles.json``, passes ``expected_reps``
    when available, and sets ``is_unilateral`` for per-side lifts.
    """
    import pose_calibration as pc  # noqa: E402

    profiles_doc = pc.load_pose_profiles(root)
    start_errs: list[float] = []
    end_errs: list[float] = []
    neg_total = 0
    neg_rejected = 0
    conf_neg_total = 0
    conf_neg_rejected = 0
    mined_neg_total = 0
    mined_neg_rejected = 0
    missed_pos = 0
    matched_profiles = 0

    for s in samples:
        pfs = etd.features_to_pose_frames(s["features"], s["times"])
        cal_profile = pc.lookup_pose_profile(
            profiles_doc,
            ex_id=s.get("ex_id", ""),
            ex_name=s.get("ex_name", ""),
            camera=s.get("camera", ""),
        )
        if cal_profile is not None:
            matched_profiles += 1
        exp_reps = float(s["gt_reps"]) if float(s.get("gt_reps", -1.0)) > 0.0 else None
        is_unilat = bool(s.get("is_unilateral", False))
        blocks = lift_detector.detect_lift_blocks_from_pose(
            pfs,
            clip_dur_sec=s["duration"],
            multi_block=False,
            expected_reps=exp_reps,
            is_unilateral=is_unilat,
            cal_profile=cal_profile,
        )
        if s["is_negative"]:
            neg_total += 1
            if not blocks:
                neg_rejected += 1
            if s.get("is_confirmed_negative"):
                conf_neg_total += 1
                if not blocks:
                    conf_neg_rejected += 1
            elif s.get("is_mined_negative"):
                mined_neg_total += 1
                if not blocks:
                    mined_neg_rejected += 1
            continue
        if not s["has_margin"]:
            continue
        if blocks:
            best = max(blocks, key=lambda b: float(b.get("endSec", 0.0)) - float(b.get("startSec", 0.0)))
            start_errs.append(abs(float(best["startSec"]) - s["trim_start"]))
            end_errs.append(abs(float(best["endSec"]) - s["trim_end"]))
        else:
            missed_pos += 1
            dur_set = max(1.0, s["trim_end"] - s["trim_start"])
            start_errs.append(dur_set * 0.5)
            end_errs.append(dur_set * 0.5)

    return {
        "calibrated_profiles_matched": matched_profiles,
        "start_mae_sec": round(float(np.mean(start_errs)), 3) if start_errs else None,
        "end_mae_sec": round(float(np.mean(end_errs)), 3) if end_errs else None,
        "margin_clips": len(start_errs),
        "missed_margin_clips": missed_pos,
        "neg_rejected": neg_rejected,
        "neg_total": neg_total,
        "confirmed_neg_rejected": conf_neg_rejected,
        "confirmed_neg_total": conf_neg_total,
        "mined_neg_rejected": mined_neg_rejected,
        "mined_neg_total": mined_neg_total,
    }


def evaluate_idle_snippet_rejection(
    model: LiftTemporalNet,
    idle_snippets: list[np.ndarray],
    device: torch.device,
) -> dict[str, Any]:
    """Evaluate false-positive rejection on held-out real idle snippets (>= 1.6s)."""
    eligible = [sn for sn in idle_snippets if len(sn) >= 8]
    if not eligible:
        return {"idle_clips": 0, "idle_rejected": 0, "rejection_rate": None}
    rej = 0
    for sn in eligible:
        times = np.arange(len(sn), dtype=np.float32) * SAMPLE_DT
        probs, _ = predict_sample(model, sn, device)
        if decode_active_span(probs, times, min_dur_sec=1.2) is None:
            rej += 1
    return {
        "idle_clips": len(eligible),
        "idle_rejected": rej,
        "rejection_rate": round(rej / len(eligible), 4),
    }


def export_and_verify_onnx(
    model: LiftTemporalNet,
    out_onnx: Path,
) -> dict[str, Any]:
    """Export dynamic-axis ONNX (opset 17) and verify PyTorch/ORT parity + CPU latency."""
    import onnxruntime as ort  # type: ignore

    model_cpu = model.to("cpu").eval()
    out_onnx.parent.mkdir(parents=True, exist_ok=True)
    dummy = torch.randn(1, 300, 28, dtype=torch.float32)

    torch.onnx.export(
        model_cpu,
        dummy,
        str(out_onnx),
        input_names=["features"],
        output_names=["active_logits", "rep_density"],
        dynamic_axes={
            "features": {0: "batch", 1: "time"},
            "active_logits": {0: "batch", 1: "time"},
            "rep_density": {0: "batch", 1: "time"},
        },
        opset_version=17,
        dynamo=False,
    )

    size_mb = out_onnx.stat().st_size / (1024.0 * 1024.0)
    sess = ort.InferenceSession(str(out_onnx), providers=["CPUExecutionProvider"])

    # Parity check across multiple lengths
    max_diff = 0.0
    for t_len in (50, 300, 600):
        arr = np.random.randn(1, t_len, 28).astype(np.float32)
        with torch.no_grad():
            pt_l, pt_r = model_cpu(torch.from_numpy(arr))
        ort_l, ort_r = sess.run(None, {"features": arr})
        d1 = float(np.max(np.abs(pt_l.numpy() - ort_l)))
        d2 = float(np.max(np.abs(pt_r.numpy() - ort_r)))
        max_diff = max(max_diff, d1, d2)

    # CPU latency benchmark at T=300 (60s @ 5 Hz)
    bench_in = np.random.randn(1, 300, 28).astype(np.float32)
    for _ in range(10):
        sess.run(None, {"features": bench_in})
    times_ms: list[float] = []
    for _ in range(100):
        t0 = time.perf_counter()
        sess.run(None, {"features": bench_in})
        times_ms.append((time.perf_counter() - t0) * 1000.0)
    p50 = float(np.percentile(times_ms, 50))
    p95 = float(np.percentile(times_ms, 95))

    return {
        "onnx_path": str(out_onnx),
        "onnx_size_mb": round(size_mb, 4),
        "max_abs_diff": round(max_diff, 8),
        "cpu_latency_p50_ms": round(p50, 3),
        "cpu_latency_p95_ms": round(p95, 3),
        "bench_T": 300,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Train LiftTemporalNet with 5-fold GroupKFold CV and export ONNX")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--out-onnx", type=Path, default=DEFAULT_OUT_ONNX)
    parser.add_argument("--out-meta", type=Path, default=DEFAULT_OUT_META)
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--steps-per-epoch", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-3)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    samples = load_dataset(args.dataset)
    if len(samples) < 20:
        raise RuntimeError(f"Too few training samples: {len(samples)}")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(
        f"[train] Loaded {len(samples)} clips | device={device} "
        f"margin_clips={sum(1 for s in samples if s['has_margin'])} "
        f"neg_clips={sum(1 for s in samples if s['is_negative'])} "
        f"unique_dates={len(set(s['group'] for s in samples))}"
    )

    groups = np.array([s["group"] for s in samples])
    n_splits = min(5, len(set(groups.tolist())))
    gkf = GroupKFold(n_splits=n_splits)

    t0 = time.time()
    oof_y: list[np.ndarray] = []
    oof_p: list[np.ndarray] = []
    oof_start_errs: list[float] = []
    oof_end_errs: list[float] = []
    oof_rep_errs: list[float] = []
    oof_neg_rej = 0
    oof_neg_tot = 0
    oof_conf_neg_rej = 0
    oof_conf_neg_tot = 0
    oof_mined_neg_rej = 0
    oof_mined_neg_tot = 0
    oof_missed_margin = 0
    oof_idle_rej = 0
    oof_idle_tot = 0
    fold_reports: list[dict[str, Any]] = []

    for fold, (tr_idx, va_idx) in enumerate(gkf.split(np.arange(len(samples)), groups=groups), 1):
        tr = [samples[i] for i in tr_idx]
        va = [samples[i] for i in va_idx]
        model = train_one_model(
            tr,
            device=device,
            epochs=args.epochs,
            steps_per_epoch=args.steps_per_epoch,
            batch_size=args.batch_size,
            lr=args.lr,
            seed=args.seed + fold,
            val_samples=va,
        )
        m = evaluate_samples(model, va, device)
        va_idle = harvest_idle_snippets(va, min_len=8)
        idle_m = evaluate_idle_snippet_rejection(model, va_idle, device)
        m["idle_rejected"] = idle_m["idle_rejected"]
        m["idle_clips"] = idle_m["idle_clips"]
        fold_reports.append({"fold": fold, "val_clips": len(va), **m})
        print(
            f"[train] fold {fold}/{n_splits} (n={len(va)}): f1={m['frame_f1']} auc={m['roc_auc']} "
            f"start_mae={m['start_mae_sec']}s end_mae={m['end_mae_sec']}s rep_mae={m['rep_mae']} "
            f"conf_neg={m['confirmed_neg_rejected']}/{m['confirmed_neg_total']} "
            f"mined_neg={m['mined_neg_rejected']}/{m['mined_neg_total']} "
            f"idle={idle_m['idle_rejected']}/{idle_m['idle_clips']}"
        )

        # Accumulate exact out-of-fold predictions
        for s in va:
            probs, rd = predict_sample(model, s["features"], device)
            oof_y.append(s["labels"])
            oof_p.append(probs)
            span = decode_active_span(probs, s["times"])
            if s["is_negative"]:
                oof_neg_tot += 1
                if span is None:
                    oof_neg_rej += 1
                if s.get("is_confirmed_negative"):
                    oof_conf_neg_tot += 1
                    if span is None:
                        oof_conf_neg_rej += 1
                elif s.get("is_mined_negative"):
                    oof_mined_neg_tot += 1
                    if span is None:
                        oof_mined_neg_rej += 1
                continue
            if s["has_margin"]:
                if span is not None:
                    oof_start_errs.append(abs(span[0] - s["trim_start"]))
                    oof_end_errs.append(abs(span[1] - s["trim_end"]))
                else:
                    oof_missed_margin += 1
                    dur_set = max(1.0, s["trim_end"] - s["trim_start"])
                    oof_start_errs.append(dur_set * 0.5)
                    oof_end_errs.append(dur_set * 0.5)
            if s["gt_reps"] > 0:
                oof_rep_errs.append(abs(float(np.sum(rd * probs)) - s["gt_reps"]))
        oof_idle_rej += idle_m["idle_rejected"]
        oof_idle_tot += idle_m["idle_clips"]

    yy = np.concatenate(oof_y)
    pp = np.concatenate(oof_p)
    oof_metrics = {
        "n_splits": n_splits,
        "frame_f1": round(float(f1_score(yy.astype(np.int32), (pp >= 0.5).astype(np.int32), zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(yy.astype(np.int32), pp)), 4) if len(set(yy.astype(np.int32).tolist())) > 1 else None,
        "start_mae_sec": round(float(np.mean(oof_start_errs)), 3) if oof_start_errs else None,
        "end_mae_sec": round(float(np.mean(oof_end_errs)), 3) if oof_end_errs else None,
        "margin_clips": len(oof_start_errs),
        "missed_margin_clips": oof_missed_margin,
        "rep_mae": round(float(np.mean(oof_rep_errs)), 3) if oof_rep_errs else None,
        "rep_clips": len(oof_rep_errs),
        "neg_rejected": oof_neg_rej,
        "neg_total": oof_neg_tot,
        "confirmed_neg_rejected": oof_conf_neg_rej,
        "confirmed_neg_total": oof_conf_neg_tot,
        "mined_neg_rejected": oof_mined_neg_rej,
        "mined_neg_total": oof_mined_neg_tot,
        "idle_rejected": oof_idle_rej,
        "idle_clips": oof_idle_tot,
        "idle_rejection_rate": round(oof_idle_rej / oof_idle_tot, 4) if oof_idle_tot else None,
    }

    # Apples-to-apples baseline comparison on the exact same clips
    baseline_metrics = evaluate_baseline_detector(samples)

    # Final full-data model training & ONNX export
    print(f"[train] Training final full-data model on {len(samples)} clips...")
    final_model = train_one_model(
        samples,
        device=device,
        epochs=args.epochs,
        steps_per_epoch=args.steps_per_epoch,
        batch_size=args.batch_size,
        lr=args.lr,
        seed=args.seed,
        val_samples=None,
    )
    onnx_info = export_and_verify_onnx(final_model, args.out_onnx)
    elapsed = time.time() - t0

    meta = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "dataset_path": str(args.dataset),
        "num_clips": len(samples),
        "feature_dim": 28,
        "feature_names": list(etd.FEATURE_NAMES),
        "sample_hz": etd.SAMPLE_HZ,
        "hyperparams": {
            "hidden": 64,
            "dilations": [1, 2, 4, 8, 16],
            "kernel_size": 5,
            "dropout": 0.15,
            "epochs": args.epochs,
            "steps_per_epoch": args.steps_per_epoch,
            "batch_size": args.batch_size,
            "lr": args.lr,
        },
        "cv_oof_metrics": oof_metrics,
        "baseline_lift_detector_metrics": baseline_metrics,
        "fold_reports": fold_reports,
        "onnx": onnx_info,
        "elapsed_sec": round(elapsed, 2),
    }
    args.out_meta.parent.mkdir(parents=True, exist_ok=True)
    args.out_meta.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print("[train] OOF CV:", json.dumps(oof_metrics))
    print("[train] BASELINE lift_detector:", json.dumps(baseline_metrics))
    print("[train] ONNX:", json.dumps(onnx_info))
    print(f"[train] Elapsed: {elapsed:.1f}s | Meta: {args.out_meta}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
