"""The shared wide-area network: which regional router each bus connects to.

private : every PMU and generator has its own link to the control center (the default).
shared  : PMUs and generators connect to regional routers; the regions share one backbone link
          to the control center. Traffic can congest there, and one attacker on a regional line
          sees the traffic of the whole region.
"""
from collections import deque


def _hops(net, start):
    near = {}
    for f, t in zip(net.f, net.t):
        near.setdefault(int(f), []).append(int(t)); near.setdefault(int(t), []).append(int(f))
    d, q = {start: 0}, deque([start])
    while q:
        i = q.popleft()
        for j in near.get(i, []):
            if j not in d:
                d[j] = d[i] + 1; q.append(j)
    return [d.get(i, net.n) for i in range(net.n)]


def regions(net, count):
    """{bus id: region number}: buses close to each other in the grid share a region."""
    count = min(count, net.n)
    far = _hops(net, 0)
    dist = []
    for _ in range(count):              # centres as far apart from each other as possible
        centre = max(range(net.n), key=lambda i: (far[i] if not dist else min(d[i] for d in dist), -i))
        dist.append(_hops(net, centre))
    return {b: min(range(count), key=lambda r: (dist[r][i], r)) for i, b in enumerate(net.bus_ids)}
