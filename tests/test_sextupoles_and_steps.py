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

    def __init__(self, values, lag=0, stuck=(), off=None, unreadable=()):
        self.sextupoles = list(values)
        self.bdes = dict(values)
        self.bact = dict(values)
        self.lag, self.stuck, self.reads = lag, set(stuck), 0
        self.off = dict(off or {})          # {name: what the readback shows}: supply off, whatever the setpoint
        self.unreadable = set(unreadable)   # readback gives no value
        self.writes = []

    def get_sextupoles(self, names=None):
        self.reads += 1
        if self.reads > self.lag:
            for n in self.sextupoles:
                if n not in self.stuck:
                    self.bact[n] = self.bdes[n]
        names = self.sextupoles if names is None else names
        bact = [np.nan if n in self.unreadable else self.off.get(n, self.bact[n]) for n in names]
        return {"names": list(names), "bdes": np.array([self.bdes[n] for n in names]), "bact": np.array(bact)}

    def set_sextupoles(self, names, values):
        self.reads = 0
        self.writes.append(dict(zip(names, [float(v) for v in values])))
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
    switch, zero, unread = sx.plan({"SF6FF": (1.0, 1.0), "SD4FF": (np.nan, np.nan), "SK1FF": (0.0, 0.3)},
                                   names=["SF6FF", "SD4FF", "SK1FF", "SK2FF"])
    assert list(switch) == ["SF6FF"] and zero == ["SK1FF"] and unread == ["SD4FF", "SK2FF"]
    with pytest.raises(sx.SextupoleError, match="SD4FF"):
        sx.set_and_wait(itf, {"SF6FF": 0.0, "SD4FF": np.nan}, sleep=lambda s: None)
    assert itf.bdes == NOMINAL  # nothing written, not even SF6FF


def quiet(*_a, **_k):
    pass


def fast():
    """sleep and clock for the waits: every poll is one second, no real waiting."""
    ticks = iter(range(1000000))
    return {"sleep": lambda s: None, "clock": lambda: float(next(ticks))}


def test_set_0_and_supplies_off_are_left_alone_and_do_not_stop():
    """12/11 on the machine: every sextupole at set 0 (file 0) and the readback, I(A), not 0: the run stopped after
    60 s waiting for 0. Now nothing is written, nothing is waited for, nothing is set back."""
    zeros = {n: 0.0 for n in NOMINAL}
    itf = FakeSextupoles(zeros, off={"SF6FF": 0.31, "SD4FF": -0.05}, unreadable={"SK1FF"})
    switched, record = sx.switch_off(itf, list(NOMINAL), log=quiet, **fast())
    assert switched == {} and itf.writes == [] and record["left_as_they_are"] == list(NOMINAL)
    assert sx.set_back(itf, switched) == (True, 0.0, "") and itf.writes == []


def test_only_the_sextupoles_that_are_on_are_switched_and_set_back():
    values = {"SF6FF": 15.794, "SD4FF": 0.0, "SK1FF": -0.116}
    itf = FakeSextupoles(values, lag=2)
    switched, record = sx.switch_off(itf, list(values), log=quiet, **fast())
    assert set(switched) == {"SF6FF", "SK1FF"} and itf.writes == [{"SF6FF": 0.0, "SK1FF": 0.0}]
    assert record["before"] == {"SF6FF": 15.794, "SK1FF": -0.116} and record["left_as_they_are"] == ["SD4FF"]
    assert itf.bdes == {"SF6FF": 0.0, "SD4FF": 0.0, "SK1FF": 0.0}
    ok, _waited, problem = sx.set_back(itf, switched, **fast())
    assert ok and problem == "" and itf.bdes == values


def test_a_supply_that_is_off_or_unreadable_does_not_stop_the_run():
    """Setpoint on but the supply off (readback 0, or an offset), or no readback: switched off and set back without
    a stop; the readback is expected where it was at START."""
    values = {"SF6FF": 15.794, "SD4FF": 29.014, "SK1FF": -0.116}
    itf = FakeSextupoles(values, off={"SF6FF": 0.0, "SD4FF": 0.04}, unreadable={"SK1FF"})
    switched, record = sx.switch_off(itf, list(values), log=quiet, **fast())
    assert set(switched) == set(values) and "readback_not_at_0" in record   # SD4FF reads 0.04: a warning only
    assert set(record["readback_not_at_0"]) == {"SD4FF"}
    ok, _waited, problem = sx.set_back(itf, switched, **fast())
    assert ok and itf.bdes == values   # readbacks back where they were at START (0, 0.04, none)


def test_a_sextupole_that_does_not_follow_is_a_warning_at_the_end():
    values = {"SF6FF": 15.794}
    itf = FakeSextupoles(values, stuck={"SF6FF"})
    switched, record = sx.switch_off(itf, ["SF6FF"], log=quiet, **fast())
    assert switched and record["readback_not_at_0"] == {"SF6FF": 15.794}
    itf.bact["SF6FF"] = 3.0   # not where it was at START
    clock = iter(range(1000)).__next__
    ok, _now, waited, off = sx.set_and_wait(itf, {"SF6FF": 15.794}, expect={"SF6FF": 15.794}, sleep=lambda s: None,
                                            clock=clock, wait_s=5)
    assert off == {"SF6FF": 3.0}
    assert not ok and "SF6FF expected +15.79, readback +3" in sx.off_text({"SF6FF": 15.794}, {"SF6FF": 3.0})


def test_left_off_note_is_information_only():
    earlier = {"before": NOMINAL, "off_at": "2026-11-19T16:54", "restored_at": None}
    note = sx.left_off_note(list(NOMINAL), earlier)
    assert "SF6FF" in note and "set them by hand" in note
    assert sx.left_off_note(list(NOMINAL), dict(earlier, restored_at="t")) == ""
    itf = FakeSextupoles({n: 0.0 for n in NOMINAL})
    switched, record = sx.switch_off(itf, list(NOMINAL), earlier=earlier, log=quiet, **fast())
    assert switched == {} and itf.writes == [] and "note" in record   # nothing written from the record
