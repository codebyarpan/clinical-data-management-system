"""PyTorch autoencoder 8–64–32–4–32–64–8 (Section 3.2.4, Listing 4.3). Training only."""
from __future__ import annotations

import numpy as np
import torch
from torch import nn

from .scoring import NumpyAutoencoder


class PanelAutoencoder(nn.Module):
    def __init__(self, n_features: int = 8, bottleneck: int = 4):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Linear(n_features, 64), nn.ReLU(),
            nn.Linear(64, 32), nn.ReLU(),
            nn.Linear(32, bottleneck))
        self.decoder = nn.Sequential(
            nn.Linear(bottleneck, 32), nn.ReLU(),
            nn.Linear(32, 64), nn.ReLU(),
            nn.Linear(64, n_features))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.decoder(self.encoder(x))


def pick_device() -> torch.device:
    if torch.backends.mps.is_available():
        return torch.device("mps")
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def train(z_train: np.ndarray, z_val: np.ndarray, epochs: int = 150, batch_size: int = 256,
          lr: float = 1e-3, seed: int = 42, log=print):
    """Train with Adam on MSE; keep the weights with the lowest validation loss."""
    torch.manual_seed(seed)
    np.random.seed(seed)
    device = pick_device()
    model = PanelAutoencoder(z_train.shape[1]).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    loss_fn = nn.MSELoss()
    xt = torch.tensor(z_train, dtype=torch.float32, device=device)
    xv = torch.tensor(z_val, dtype=torch.float32, device=device)
    history, best, best_state, best_epoch = [], float("inf"), None, 0
    for epoch in range(1, epochs + 1):
        model.train()
        perm = torch.randperm(len(xt), device=device)
        total = 0.0
        for i in range(0, len(xt), batch_size):
            batch = xt[perm[i:i + batch_size]]
            opt.zero_grad()
            loss = loss_fn(model(batch), batch)
            loss.backward()
            opt.step()
            total += loss.item() * len(batch)
        train_loss = total / len(xt)
        model.eval()
        with torch.no_grad():
            val_loss = loss_fn(model(xv), xv).item()
        history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})
        if val_loss < best:
            best, best_epoch = val_loss, epoch
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        if epoch == 1 or epoch % 10 == 0:
            log(f"epoch {epoch:3d}  train {train_loss:.4f}  val {val_loss:.4f}")
    model.load_state_dict(best_state)
    model.to("cpu").eval()
    return model, history, best_epoch, best


def to_numpy(model: PanelAutoencoder) -> NumpyAutoencoder:
    layers = []
    for seq in (model.encoder, model.decoder):
        mods = list(seq)
        for i, m in enumerate(mods):
            if isinstance(m, nn.Linear):
                nxt = mods[i + 1] if i + 1 < len(mods) else None
                act = "relu" if isinstance(nxt, nn.ReLU) else "linear"
                layers.append((m.weight.detach().numpy().astype(np.float64),
                               m.bias.detach().numpy().astype(np.float64), act))
    return NumpyAutoencoder(layers)
