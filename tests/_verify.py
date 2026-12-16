"""Test helper: verify a link the way a technician would under the v0.12 policy (synthetic fixture reading, named reviewer)."""
from pcb_studio import core


def verify(p, cid, ohms=0.1, reviewer='test reviewer'):
    e = core.find_connection(p, cid)
    mid = core.add_measurement(p, e['a'], e['b'], 'resistance', ohms, 'Ω', 'synthetic test fixture, unpowered, probes on pads', 'unpowered', 'fixture')
    core.set_connection_state(p, cid, 'electrical', f'{ohms} Ω unpowered (synthetic fixture), path inspected', [mid],
                              reviewer=reviewer, path_inspected=True)
    return cid


def add_verified(p, a, b, evidence='trace', ohms=0.1):
    return verify(p, core.add_connection(p, a, b, 'visual', evidence), ohms)
