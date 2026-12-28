#!/usr/bin/env python3
"""Software PMUs: IEEE C37.118 servers on this computer that send simulated phasors (C4).

    python federates/pmu/software_pmu.py --registry my-pmus.yaml

One TCP server per PMU of the registry, on the address given there. Addresses other than this
computer are refused, so it cannot be mistaken for a device of the lab's network."""
import argparse
import asyncio
import json
import os
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "pmu"
    import pmu  # noqa: F401

from . import c37118
from .sources import Simulated, only_this_computer


class SoftwarePmu:
    def __init__(self, pmu, registry, integer=False, polar=False):
        self.pmu, self.clients, self.server = pmu, {}, None
        # with integer values one count is 1/20000 of the largest value to expect
        units = [10.0 / 32767] * len(pmu.channels) if integer else [1.0] * len(pmu.channels)
        self.cfg = c37118.Config(pmu.id, [c37118.Station(
            pmu.name[:16], pmu.id, [c.name for c in pmu.channels], [c.kind for c in pmu.channels], phasor_float=not integer,
            polar=polar, freq_float=not integer, analog_float=not integer, units=units, nominal_hz=registry.nominal_hz)], registry.rate)
        if integer:                 # the units travel as 1e-5 steps; use the same rounding here
            self.cfg.stations[0].units = [round(u * 1e5) * 1e-5 for u in units]

    async def start(self):
        host, port = self.pmu.address.rsplit(":", 1)
        only_this_computer(host)
        self.server = await asyncio.start_server(self._client, host.strip("[]"), int(port))

    async def _client(self, reader, writer):
        try:
            while True:
                _, code = c37118.parse_command(await c37118.read_frame(reader))
                if code == c37118.SEND_CFG2:
                    writer.write(c37118.config_frame(self.cfg, time.time()))
                elif code == c37118.START:
                    self.clients[writer] = True
                elif code == c37118.STOP:
                    self.clients.pop(writer, None)
                await writer.drain()
        except (OSError, asyncio.IncompleteReadError, c37118.FrameError):
            pass
        finally:
            self.clients.pop(writer, None)
            writer.close()

    def send(self, frame):
        raw_scale = {c.name: c.scale for c in self.pmu.channels}
        f = type(frame)(frame.pmu, frame.t, {k: v / raw_scale[k] for k, v in frame.phasors.items()}, frame.freq, frame.rocof, frame.quality)
        raw = c37118.data_frame(self.cfg, [f])
        for w in list(self.clients):
            if w.transport.get_write_buffer_size() < 1 << 20:       # a client that does not read loses frames
                w.write(raw)


async def serve(registry, topology, integer=False, polar=False, seed=1, ready=None):
    servers = {p.id: SoftwarePmu(p, registry, integer, polar) for p in registry.pmus}
    await asyncio.gather(*(s.start() for s in servers.values()))
    if ready:
        ready()
    await Simulated(registry, topology, seed).run(lambda f: servers[f.pmu].send(f))


def main():
    from cpslib import grids
    from .registry import parse
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--registry", required=True)
    a.add_argument("--integer", action="store_true", help="16-bit integer values instead of floating point")
    a.add_argument("--polar", action="store_true", help="magnitude and angle instead of real and imaginary part")
    a.add_argument("--seed", type=int, default=1)
    args = a.parse_args()
    registry = parse(open(args.registry).read())
    if not registry.grid:
        a.error("the registry needs a grid, from which the phasors are computed")
    topology = json.load(open(os.path.join(grids.grid_dir(registry.grid), "topology.json")))
    try:
        asyncio.run(serve(registry, topology, args.integer, args.polar, args.seed,
                          lambda: print(f"[PMU] {len(registry.pmus)} software PMUs on this computer, {registry.rate} frames/s", flush=True)))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
