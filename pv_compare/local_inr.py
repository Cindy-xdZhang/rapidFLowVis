"""In-memory A/A_low velocity fit, shared by offline experiments and the viewer."""
import torch
from tornado_experiment.train import VelocityINR, SEED


class Field(VelocityINR):
    def __init__(self, axes):
        super().__init__()
        self.register_buffer("scale_input", torch.tensor([63./a[-1] for a in axes],dtype=torch.float32))

    def normalized(self,x):
        return super().normalized(x*self.scale_input)


def train(axes, coords, obs, train, low, steps, batch_size):
    torch.random.default_generator.manual_seed(SEED)
    model = Field(axes)
    if low:
        with torch.no_grad():
            model.layers[0].weight.mul_(1.5/7.)
    data = obs.reshape(-1,3).float()
    coords = coords.float()
    # Use the exact value for a constant component, avoiding roundoff amplification.
    std = data[train].std(0)
    model.mean.copy_(torch.where(std==0,data[train[0]],data[train].mean(0)))
    model.scale.copy_(std.clamp_min(1e-9))
    target = (data-model.mean)/model.scale
    opt = torch.optim.Adam(model.parameters(),lr=8e-4)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt,steps,eta_min=6e-5)
    for _ in range(steps):
        batch = train[torch.randint(len(train),(batch_size,))]
        loss = (model.normalized(coords[batch])-target[batch]).square().mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        schedule.step()
    return model, loss.detach()
