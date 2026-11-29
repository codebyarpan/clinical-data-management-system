"""Model evaluation: produces Tables 5.1–5.3 and Figures 5.1–5.3 from the trained artifacts.

Outputs: artifacts/results.json, artifacts/results.md, artifacts/figures/fig5_*.png
"""
from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from _common import ART, FIG, load_split, read_json, write_json  # noqa: E402
from app.ml import experiment  # noqa: E402
from app.ml.scoring import AnomalyArtifacts  # noqa: E402

plt.rcParams.update({"font.family": "serif", "font.size": 11,
                     "axes.spines.top": False, "axes.spines.right": False})


def flag_rates(art: AnomalyArtifacts) -> pd.DataFrame:
    rows = []
    for name, label in (("val", "Validation"), ("test", "Test"), ("final", "Final population")):
        _, X, _ = load_split(name)
        s = art.score(X)
        rows.append({"Split": label,
                     "Isolation Forest": round(100 * s["flag_if"].mean(), 1),
                     "Average-error": round(100 * s["flag_avg"].mean(), 1),
                     "Feature-max": round(100 * s["flag_max"].mean(), 1)})
    return pd.DataFrame(rows).set_index("Split")


def figures(art: AnomalyArtifacts, table52: pd.DataFrame, meta: dict) -> None:
    log = pd.read_csv(ART / "training_log.csv")
    fig, ax = plt.subplots(figsize=(6.5, 3.6), dpi=300)
    ax.plot(log["epoch"], log["train_loss"], label="Training", lw=1.4, color="#1f4e79")
    ax.plot(log["epoch"], log["val_loss"], label="Validation", lw=1.4, color="#c55a11")
    be = meta["best_epoch"]
    ax.axvline(be, ls="--", lw=0.9, color="gray")
    ax.annotate(f"Best epoch {be}\nval. loss {meta['best_val_loss']:.3f}", xy=(be, meta["best_val_loss"]),
                xytext=(be * 0.62, log["val_loss"].max() * 0.4), arrowprops=dict(arrowstyle="->", lw=0.8))
    ax.set_xlabel("Epoch"); ax.set_ylabel("MSE loss (standardised units)")
    ax.legend(frameon=False); ax.grid(alpha=0.25)
    fig.tight_layout(); fig.savefig(FIG / "fig5_1_training_loss.png"); plt.close(fig)

    _, Xva, _ = load_split("val")
    s = art.score(Xva)["s_max"]
    fig, ax = plt.subplots(figsize=(6.5, 3.6), dpi=300)
    upper = np.percentile(s, 99.9) * 1.3
    ax.hist(np.clip(s, 0, upper), bins=64, color="#5b9bd5", edgecolor="white", lw=0.4)
    ax.set_yscale("log")
    ax.axvline(art.threshold_max, ls="--", color="#c00000", lw=1.2)
    ax.text(art.threshold_max * 1.03, ax.get_ylim()[1] * 0.3,
            f"Threshold = {art.threshold_max:.2f}\n(99th percentile)", color="#c00000", fontsize=9.5)
    ax.set_xlabel("Feature-max score  $S_{max}$"); ax.set_ylabel("Number of panels (log scale)")
    ax.grid(alpha=0.25, axis="y")
    fig.tight_layout(); fig.savefig(FIG / "fig5_2_score_distribution.png"); plt.close(fig)

    labels = list(table52.index)
    a, m = table52["Average-error scoring"].to_numpy(), table52["Feature-max scoring"].to_numpy()
    x, w = np.arange(len(labels)), 0.38
    fig, ax = plt.subplots(figsize=(6.8, 3.8), dpi=300)
    b1 = ax.bar(x - w / 2, a, w, label="Average-error scoring", color="#a5a5a5")
    b2 = ax.bar(x + w / 2, m, w, label="Feature-max scoring", color="#1f4e79")
    for b, v in list(zip(b1, a)) + list(zip(b2, m)):
        ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:g}", ha="center", fontsize=7)
    ax.set_xticks(x); ax.set_xticklabels(labels, rotation=25, ha="right", fontsize=9)
    ax.set_ylabel("Detection rate (%)"); ax.set_ylim(0, 112)
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(0, 1.12), ncol=2)
    ax.grid(alpha=0.25, axis="y")
    fig.tight_layout(); fig.savefig(FIG / "fig5_3_detection_rates.png"); plt.close(fig)


def main() -> None:
    art = AnomalyArtifacts.load(ART)
    meta = read_json(ART / "thresholds.json")
    _, Xf, pf = load_split("final")

    t51 = flag_rates(art)

    # Table 5.2: average-error vs feature-max, eligible = unflagged by BOTH autoencoder scores
    ae_flaggers = {
        "Average-error scoring": lambda X: art.score(X)["flag_avg"],
        "Feature-max scoring": lambda X: art.score(X)["flag_max"],
    }
    r52 = experiment.run(Xf, pf, ae_flaggers)

    # Table 5.3: Isolation Forest on panels IT did not flag initially
    r_if = experiment.run(Xf, pf, {"Isolation Forest": lambda X: art.score(X)["flag_if"]})
    t53 = pd.concat([r_if.table["Isolation Forest"], r52.table["Feature-max scoring"].rename("Feature-max (AE)")],
                    axis=1)

    tops = experiment.top_feature_accuracy(Xf, lambda X: art.score(X)["top"], lambda X: art.score(X)["flag_max"])
    figures(art, r52.table, meta)

    results = {
        "table_5_1_flag_rates": t51.reset_index().to_dict(orient="records"),
        "table_5_2_detection": r52.table.reset_index().to_dict(orient="records"),
        "table_5_2_eligible": {"panels": r52.eligible_panels, "patients": r52.eligible_patients},
        "table_5_3_if_vs_featuremax": t53.reset_index().to_dict(orient="records"),
        "top_analyte_accuracy": tops.reset_index().to_dict(orient="records"),
        "training": {k: meta[k] for k in ("best_epoch", "best_val_loss", "train_loss_at_best", "n_params")},
    }
    write_json(ART / "results.json", results)

    md = ["# Model evaluation results", "",
          f"Autoencoder: {meta['n_params']:,} parameters, best epoch {meta['best_epoch']}, "
          f"val loss {meta['best_val_loss']:.4f}, train loss {meta['train_loss_at_best']:.4f}", "",
          "## Table 5.1 – Panels flagged before corruption (%)", "", t51.to_markdown(), "",
          f"## Table 5.2 – Detection rates (%) on {r52.eligible_panels:,} eligible panels "
          f"from {r52.eligible_patients} patients", "", r52.table.to_markdown(), "",
          "## Table 5.3 – Isolation Forest vs feature-max (%)", "", t53.to_markdown(), "",
          "## Top-analyte accuracy of feature-max flags", "", tops.to_markdown(), ""]
    (ART / "results.md").write_text("\n".join(md))
    print("\n".join(md))
    print(f"Figures written to {FIG}")


if __name__ == "__main__":
    main()
