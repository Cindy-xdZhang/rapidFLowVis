"""Train a smooth velocity-only coordinate MLP on the public Tornado grid."""

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).resolve().parent
REVISION = "eebd13098c2ad90807c22506a41a07a08ee57e5b"
SOURCE = f"https://huggingface.co/datasets/SciVisAgentBench/SciVisAgentBench-tasks/resolve/{REVISION}/main/tornado/data/tornado.raw"
DIGEST = "06445bb861bfe3f46f14fc5569010c3ab23362425eff816b829a9063a69998df"
SEED = 20261210


def read_grid():
    raw = (ROOT / "tornado.raw").read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Tornado grid checksum mismatch")
    # Three interleaved velocity components; file order (z,y,x), x fastest.
    return np.frombuffer(raw, dtype="<f4").reshape(64, 64, 64, 3).transpose(2, 1, 0, 3).copy()


class VelocityINR(nn.Module):
    def __init__(self):
        super().__init__()
        widths = (3, 80, 80, 80, 80, 3)
        self.layers = nn.ModuleList(nn.Linear(a, b) for a, b in zip(widths, widths[1:]))
        self.register_buffer("mean", torch.zeros(3))
        self.register_buffer("scale", torch.ones(3))
        with torch.no_grad():
            for i, layer in enumerate(self.layers):
                bound = 7.0 if i == 0 else math.sqrt(6 / layer.in_features)
                layer.weight.uniform_(-bound, bound)
                layer.bias.zero_()

    def normalized(self, x):
        x = x * (2 / 63) - 1
        for layer in self.layers[:-1]:
            x = torch.sin(layer(x))
        return self.layers[-1](x)

    def forward(self, x):
        return self.normalized(x) * self.scale + self.mean


def load_model():
    model = VelocityINR()
    model.load_state_dict(torch.load(ROOT / "velocity_inr.pt", map_location="cpu", weights_only=True))
    return model.eval()


def main():
    torch.set_num_threads(3)
    torch.manual_seed(SEED)
    raw = torch.from_numpy(read_grid()).reshape(-1, 3)
    coords = torch.from_numpy(np.indices((64, 64, 64)).reshape(3, -1).T.copy()).float()
    order = torch.from_numpy(np.random.default_rng(SEED).permutation(len(raw)))
    ntrain, nval = int(0.8 * len(raw)), int(0.1 * len(raw))
    train, val, test = order.split([ntrain, nval, len(raw) - ntrain - nval])
    model = VelocityINR()
    model.mean.copy_(raw[train].mean(0))
    model.scale.copy_(raw[train].std(0))
    target = (raw - model.mean) / model.scale
    optimizer = torch.optim.Adam(model.parameters(), lr=8e-4)
    steps, batch = 4500, 1536
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps, eta_min=6e-5)
    best = float("inf")
    for step in range(1, steps + 1):
        ids = train[torch.randint(len(train), (batch,))]
        loss = (model.normalized(coords[ids]) - target[ids]).square().mean()
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        scheduler.step()
        if step % 500 == 0:
            with torch.no_grad():
                mse = (model.normalized(coords[val]) - target[val]).square().mean().item()
            print(f"step {step}, validation standardized MSE {mse:.6f}", flush=True)
            if mse < best:
                best, best_step = mse, step
                torch.save(model.state_dict(), ROOT / "velocity_inr.pt")
    model = load_model()
    with torch.no_grad():
        err = model(coords[test]) - raw[test]
    metrics = dict(source=SOURCE, sha256=DIGEST, seed=SEED, grid=[64]*3, train_nodes=ntrain,
                   val_nodes=nval, test_nodes=len(test), steps=steps, batch=batch, selected_step=best_step,
                   val_standardized_mse=best, test_vector_relative_l2=(err.norm()/raw[test].norm()).item(),
                   test_component_rmse=err.square().mean(0).sqrt().tolist(),
                   test_component_relative_l2=(err.norm(dim=0)/raw[test].norm(dim=0)).tolist())
    (ROOT / "training.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
