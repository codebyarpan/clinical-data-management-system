"""Train the autoencoder (Section 4.2.6) and compute q_j and both thresholds.

Outputs in artifacts/: scaler.json, ae.pt, ae_weights.npz, thresholds.json, training_log.csv
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
import torch

from _common import ART, load_split, write_json
from app.constants import FEATURE_NAMES
from app.ml.autoencoder import pick_device, to_numpy, train
from app.ml.scoring import Scaler, feature_errors, percentile_threshold, score_panels


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=150)
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--lr", type=float, default=1e-3)
    args = ap.parse_args()

    _, Xtr, _ = load_split("train")
    _, Xva, _ = load_split("val")
    scaler = Scaler.fit(Xtr)              # fitted on training patients only
    ztr, zva = scaler.transform(Xtr), scaler.transform(Xva)
    print(f"Training on {len(ztr):,} panels, validating on {len(zva):,} panels, device={pick_device()}")

    model, history, best_epoch, best_val = train(ztr, zva, args.epochs, args.batch_size, args.lr)
    n_params = sum(p.numel() for p in model.parameters())
    np_model = to_numpy(model)

    # q_j: 99th percentile of each feature's validation error (Eq. 3.5)
    err_val = feature_errors(np_model, zva)
    q = np.percentile(err_val, 99, axis=0)
    q[q <= 0] = 1e-9
    s_avg, s_max, _ = score_panels(np_model, zva, q)
    meta = {
        "version": "ae-v1",
        "features": FEATURE_NAMES,
        "q": q.tolist(),
        "threshold_avg": percentile_threshold(s_avg),
        "threshold_max": percentile_threshold(s_max),
        "best_epoch": best_epoch,
        "best_val_loss": best_val,
        "train_loss_at_best": history[best_epoch - 1]["train_loss"],
        "n_params": n_params,
        "epochs": args.epochs, "batch_size": args.batch_size, "lr": args.lr,
    }

    scaler.save(ART / "scaler.json")
    torch.save(model.state_dict(), ART / "ae.pt")
    np_model.save(ART / "ae_weights.npz")
    pd.DataFrame(history).to_csv(ART / "training_log.csv", index=False)
    write_json(ART / "thresholds.json", meta)

    print(f"\nTrainable parameters: {n_params:,}")
    print(f"Best epoch {best_epoch}: val loss {best_val:.4f}, train loss {meta['train_loss_at_best']:.4f}")
    print(f"Thresholds: average-error {meta['threshold_avg']:.4f}, feature-max {meta['threshold_max']:.4f}")


if __name__ == "__main__":
    main()
