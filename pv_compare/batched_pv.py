"""Batched, seeded v || Jv intersections with a shared implicit backward pass.

Positions and spacing are physical coordinates in the same units, with grid
origin at zero. Gradients are local to a regular branch and a fixed grid cell.
"""
import torch


def spatial_derivative(values, points, create_graph):
    # Each row of values is a function of just the corresponding row of points.
    return torch.stack([
        torch.autograd.grad(component.sum(), points, create_graph=create_graph,
                            retain_graph=True)[0]
        for component in values.unbind(1)
    ], dim=1)


class GridField:
    """Direct nodal velocities, with either interpolated central differences or a cubic interpolant."""

    def __init__(self, grid, spacing, cubic=False):
        self.grid = grid
        self.spacing = spacing
        self.cubic = cubic
        self.high = torch.tensor(grid.shape[:3],device=grid.device)-1
        offsets = torch.arange(-1,3,device=grid.device) if cubic else torch.arange(2,device=grid.device)
        self.stencil = torch.cartesian_prod(offsets,offsets,offsets)
        if not cubic:
            grads = torch.gradient(grid, spacing=spacing.tolist(), dim=(0,1,2), edge_order=2)
            self.jacobian = torch.stack(grads,dim=-1)

    def sample(self, points):
        pos = points/self.spacing
        cell = torch.minimum(pos.detach().floor().long().clamp_min(0),self.high-1)
        t = pos-cell
        if self.cubic:
            # Interpolating Catmull–Rom basis. Replicate end nodes at the boundary.
            weights = torch.stack((-.5*t*(1-t)**2, 1-2.5*t**2+1.5*t**3,
                                   .5*t+2*t**2-1.5*t**3, -.5*t**2*(1-t)),dim=-1)
        else:
            weights = torch.stack((1-t,t),dim=-1)
        wx,wy,wz = weights.unbind(1)
        coeff = (wx[:,:,None,None]*wy[:,None,:,None]*wz[:,None,None,:]).flatten(1)
        ids = torch.minimum((cell[:,None]+self.stencil).clamp_min(0),self.high)
        index = tuple(ids.unbind(2))
        v = (coeff[:,:,None]*self.grid[index]).sum(1)
        if self.cubic:
            return v, spatial_derivative(v,points,True)
        return v, (coeff[:,:,None,None]*self.jacobian[index]).sum(1)


def residual(field, points):
    if isinstance(field,GridField):
        v, jac = field.sample(points)
    else:
        v = field(points)
        jac = spatial_derivative(v,points,True)
    eig = torch.linalg.eigvals(jac.detach())
    swirl = eig.imag.abs().amax(1)
    rotating = swirl > 1.e-7 * jac.detach().abs().amax((1,2)).clamp_min(1.e-14)
    # Avoid differentiating repeated eigenvalues in discarded rows.
    safe = jac.new_tensor([[0,-1,0],[1,0,0],[0,0,0]])
    jac = torch.where(rotating[:,None,None],jac,safe)
    spectrum = torch.linalg.eigvals(jac)
    index = spectrum.imag.abs().argmin(1,keepdim=True)
    lam = spectrum.real.gather(1,index)
    return (jac @ v.unsqueeze(-1)).squeeze(-1)-lam*v,rotating


def linearize(field, positions, anchor, normal, tolerance):
    points = positions.detach().requires_grad_()
    r, rotating = residual(field,points)
    derivative = spatial_derivative(r,points,False)
    r = r.detach()
    # Select the two equations giving the best-conditioned transverse chart.
    row_cross = torch.linalg.cross(derivative,derivative.roll(-1,1),dim=2)
    area = (row_cross * normal[:,None,:]).sum(-1).abs()
    best, first = area.max(1)
    chart = torch.stack((first,(first+1)%3),dim=1)
    selected = derivative.gather(1,chart[:,:,None].expand(-1,-1,3))
    plane = ((positions-anchor)*normal).sum(1,keepdim=True)
    matrix = torch.cat((selected,normal[:,None,:]),1)
    rhs = torch.cat((r.gather(1,chart),plane),1)
    regular = rotating & (best > 1.e-8*derivative.square().sum((1,2)))
    safe = torch.where(regular[:,None,None],matrix,torch.eye(3,dtype=matrix.dtype,device=matrix.device))
    correction = torch.linalg.solve(safe,rhs.unsqueeze(-1)).squeeze(-1)
    converged = ((correction.norm(dim=1)<tolerance)
                 & (r.norm(dim=1)<tolerance*derivative.flatten(1).norm(dim=1)))
    return regular, converged, correction, chart, safe


@torch.enable_grad()
def intersections(field, seeds, normals, upper, *, backward=False, iterations=18, tolerance=1.e-8, radius=4.):
    """Return positions and validity mask. Failed intersections are NaN.

    During training, index the returned coordinates with the mask before
    computing a loss. The numerical iteration is detached. At a root the
    implicit derivative is -[D r_i; D r_j; n]^(-1) times the parameter residual.
    """
    anchor = seeds.detach()
    normal = torch.nn.functional.normalize(normals.detach(),dim=1)
    positions = anchor.clone()
    active = torch.ones(len(seeds),device=seeds.device,dtype=torch.bool)
    valid = torch.zeros_like(active)
    charts = torch.zeros((len(seeds),2),dtype=torch.long,device=seeds.device)
    matrices = seeds.new_zeros((len(seeds),3,3))
    for _ in range(iterations):
        active &= ((positions>=0)&(positions<=upper)).all(1)
        active &= (positions-anchor).norm(dim=1) <= radius
        ids = torch.where(active)[0]
        if not len(ids):
            break
        regular, done, step, chart, matrix = linearize(field,positions[ids],anchor[ids],normal[ids],tolerance)
        keep = regular & done
        valid[ids] = keep
        charts[ids] = chart
        matrices[ids] = matrix
        active[ids] = regular & ~done
        positions[ids[~keep]] -= (step/step.norm(dim=1,keepdim=True).clamp_min(1.))[~keep]
    result = torch.full_like(positions,float("nan"))
    root = positions[valid]
    if backward and valid.any():
        r, _ = residual(field,root.detach().requires_grad_())
        plane = ((root-seeds[valid])*torch.nn.functional.normalize(normals[valid],dim=1)).sum(1,keepdim=True)
        g = torch.cat((r.gather(1,charts[valid]),plane),1)
        root = root - torch.linalg.solve(matrices[valid],(g-g.detach()).unsqueeze(-1)).squeeze(-1)
    result[valid] = root
    return result, valid
