"""Example external package. It only needs the host's public velocity service."""
import numpy as np


class Plugin:
    def __init__(self, host):
        self.flow = host.flow

    def handle(self, descriptor, action, body):
        if action != 'run':
            raise ValueError('未知操作')
        options = body['params']
        count = options['samples']
        if type(count) is not int or not 3 <= count <= 128:
            raise ValueError('采样点应为 3 至 128 个')
        axis = ('x', 'y', 'z').index(options['axis'])
        field, index = self.flow.velocity(body['key'])
        points = np.tile(field.bounds.mean(axis=1), (count, 1))
        points[:, axis] = np.linspace(*field.bounds[axis], count)
        speed = np.linalg.norm(field.sample(index, points), axis=1)
        return dict(points=points.tolist(), speed=speed.tolist(),
                    stats={'平均速度大小': float(speed.mean()), '最大速度大小': float(speed.max())})
