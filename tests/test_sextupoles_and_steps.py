"""1 mA steps of the corrector supplies and the sextupole switch of SysID (2026-12-11)."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from system_identification import amplitude_bounds as ab  # noqa: E402
from system_identification import sextupoles as sx  # noqa: E402


def test_on_grid_and_quantize():
    assert ab.on_grid(0.03233, 1e-3) == 0.032
    assert ab.on_grid(-0.0085, 1e-3) in (-0.008, -0.009)
    assert ab.on_grid(0.4397, 0.0) == 0.4397
    assert ab.quantize_amplitude(0.03233, 1e-3, 5.0) == 0.032
    assert ab.quantize_amplitude(0.0002, 1e-3, 5.0) == 0.001            # at least one step
    assert ab.quantize_amplitude(0.0479, 1e-3, 0.0474) == 0.047         # not above the room: rounded down
    assert ab.quantize_amplitude(0.01, 1e-3, 0.0004) == 0.0             # less than one step of room
    assert ab.quantize_amplitude(123.4, 0.0, 50.0) == 123.4             # no step: unchanged


class FakeSextupoles:
    """Readback follows the setpoint after `lag` reads (a slow supply), or never (`stuck`)."""

    def __init__(self, values, lag=0, stuck=()):
        self.sextupoles = list(values)
        self.bdes = dict(values)
        self.bact = dict(values)
        self.lag, self.stuck, self.reads = lag, set(stuck), 0

    def get_sextupoles(self, names=None):
        self.reads += 1
        if self.reads > self.lag:
            for n in self.sextupoles:
                if n not in self.stuck:
                    self.bact[n] = self.bdes[n]
        names = self.sextupoles if names is None else names
        return {"names": list(names), "bdes": np.array([self.bdes[n] for n in names]),
                "bact": np.array([self.bact[n] for n in names])}

    def set_sextupoles(self, names, values):
        self.reads = 0
        for n, v in zip(names, values):
            self.bdes[n] = float(v)


NOMINAL = {"SF6FF": 15.794, "SD4FF": 29.014, "SK1FF": -0.116}


def test_set_and_wait_slow_and_stuck():
    itf = FakeSextupoles(NOMINAL, lag=3)
    ok, now, waited, off = sx.set_and_wait(itf, {n: 0.0 for n in NOMINAL}, sleep=lambda s: None, poll_s=0.5)
    assert ok and not off and all(v == (0.0, 0.0) for v in now.values())
    clock = iter(range(1000)).__next__
    itf = FakeSextupoles(NOMINAL, stuck={"SD4FF"})
    ok, now, waited, off = sx.set_and_wait(itf, {n: 0.0 for n in NOMINAL}, sleep=lambda s: None, clock=clock,
                                           wait_s=5)
    assert not ok and list(off) == ["SD4FF"] and abs(off["SD4FF"] - 29.014) < 1e-9


def test_values_to_restore():
    now = {n: 0.0 for n in NOMINAL}
    # a run of this folder switched them off and did not set them back (11/19): the recorded values
    values, source = sx.values_to_restore(now, {"before": NOMINAL, "off_at": "t", "restored_at": None})
    assert values == NOMINAL and "record" in source
    # set back then: what is read now
    values, source = sx.values_to_restore(now, {"before": NOMINAL, "restored_at": "t2"})
    assert values == now and source == "read at START"
    # on now: what is read now, whatever the record says
    values, source = sx.values_to_restore(dict(NOMINAL), {"before": {n: 1.0 for n in NOMINAL}})
    assert values == NOMINAL
    assert sx.all_zero(now.values()) and not sx.all_zero(NOMINAL.values()) and not sx.all_zero([])


def test_difference_error_matches_the_spread_of_d_o():
    """The error bar of dO = (O+ - O-) / 2 is the spread dO has when the pair is read again (2026-12-11)."""
    rng = np.random.default_rng(1)
    sigma, n, bpms, repeats = np.array([0.01, 0.05, 0.2]), 10, 3, 4000

    def orbit(shots):  # as State.get_orbit: mean and population spread over the shots
        return {"x": shots.mean(axis=0), "y": shots.mean(axis=0), "stdx": shots.std(axis=0),
                "stdy": shots.std(axis=0), "nshots": shots.shape[0]}

    d_o, bars = [], []
    for _ in range(repeats):
        plus, minus = orbit(rng.normal(0, sigma, (n, bpms))), orbit(rng.normal(0, sigma, (n, bpms)))
        d_o.append((plus["x"] - minus["x"]) / 2.0)
        bars.append(ab.difference_error(plus, minus)[0])
    spread, bar = np.std(d_o, axis=0), np.sqrt(np.mean(np.square(bars), axis=0))
    assert np.allclose(spread, sigma / np.sqrt(2 * n), rtol=0.05)
    assert np.allclose(bar, spread * np.sqrt((n - 1) / n), rtol=0.05)   # get_orbit's spread has no n-1
    x, y = ab.difference_error({"stdx": [0.0], "stdy": [0.02], "nshots": 4}, {"stdx": [0.0], "stdy": [0.02], "nshots": 4})
    assert x[0] == 0.0 and abs(y[0] - 0.02 / np.sqrt(8)) < 1e-12


def test_an_unread_sextupole_is_never_written():
    """A value the PV did not give (NaN) is never written (2026-12-11)."""
    import pytest
    itf = FakeSextupoles(NOMINAL)
    assert sx.unread({"SF6FF": 1.0, "SD4FF": np.nan}) == ["SD4FF"] and sx.unread(NOMINAL) == []
    with pytest.raises(sx.SextupoleError, match="SD4FF"):
        sx.set_and_wait(itf, {"SF6FF": 0.0, "SD4FF": np.nan}, sleep=lambda s: None)
    assert itf.bdes == NOMINAL  # nothing written, not even SF6FF
