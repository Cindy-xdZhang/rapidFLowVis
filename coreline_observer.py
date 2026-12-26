"""Read-only adapters for a provider of instantaneous relative velocity."""
from coreline_flow import Field
import numpy as np


class Pending(Exception):
    """A snapshot is being built. Clients can retry without blocking raw requests."""


class ObservedField(Field):
    """Share grid, time indexing, interpolation and LRU with the raw field."""
    def __init__(self, provider, flow, raw, options, source):
        self.accelerated = raw.accelerated
        self.provider, self.flow, self.raw = provider, flow, raw
        self.shape, self.bounds = raw.shape, raw.bounds
        self.spacing, self.times = raw.spacing, raw.times
        self.options, self.source = options, source

    @property
    def radius(self):
        """Backwards-compatible radius for clients of the original GGT17 field."""
        return getattr(self.options,'radius',self.options)

    def sample_sparse(self, i, points):
        if self.source == 'relative':
            return self.sample(i,points)
        # Trilinear interpolation is linear. Query only requested positions,
        # avoiding a full extra 3-component u volume for a sparse glyph grid.
        relative = self.provider.field(self.flow, self.raw, self.options, 'relative')
        w = relative.sample(i,points)
        return self.raw.sample(i,points) - w

    def _read_snapshot(self, i):
        if self.source == 'relative':
            return self.provider.snapshot(self, i)
        relative = self.provider.field(self.flow, self.raw, self.options, 'relative')
        w = relative.snapshot(i)
        components = tuple(np.subtract(v, r, dtype=np.float32)
                           for v, r in zip(self.raw.snapshot(i), w))
        for a in components:
            a.flags.writeable = False
        return components

    def interval_available(self, a, b):
        return 0 <= b < len(self.times)
