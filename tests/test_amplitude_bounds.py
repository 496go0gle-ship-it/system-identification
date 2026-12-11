"""Unit tests of system_identification/amplitude_bounds.py (no Qt, no machine).

Run:  ../venv/bin/python -m pytest tests/test_amplitude_bounds.py -q   (from system-identification/)
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from system_identification import amplitude_bounds as ab  # noqa: E402

NAMES = ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8"]
SEQUENCE = ["B1", "B2", "B3", "ACT", "B4", "B5", "B6", "B7", "B8"]
SIGMA = np.full(len(NAMES), 0.01)  # 10 um in mm


def pair(d_o_y, o0_y=None, d_o_x=None, o0_x=None, n=10):
    o0_y = np.zeros(len(NAMES)) if o0_y is None else np.asarray(o0_y, float)
    o0_x = np.zeros(len(NAMES)) if o0_x is None else np.asarray(o0_x, float)
    d_o_x = np.zeros(len(NAMES)) if d_o_x is None else np.asarray(d_o_x, float)
    d_o_y = np.asarray(d_o_y, float)
    plus = {"x": o0_x + d_o_x, "y": o0_y + d_o_y, "nshots": n}
    minus = {"x": o0_x - d_o_x, "y": o0_y - d_o_y, "nshots": n}
    return plus, minus


def judge(d_o_y, amplitude=0.01, hw_room=5.0, settings=None, shots=None, **kwargs):
    up, down, own = ab.bpm_sides("ACT", NAMES, SEQUENCE)
    plus, minus = pair(d_o_y, **kwargs)
    return ab.evaluate_pair(names=NAMES, plus=plus, minus=minus, sigma_x=SIGMA, sigma_y=SIGMA, upstream=up,
                            downstream=down, own=own, planes=("y",), amplitude=amplitude, hw_room=hw_room,
                            settings=settings or ab.BoundsSettings(), shots=shots)


def test_sides():
    up, down, own = ab.bpm_sides("ACT", NAMES, SEQUENCE)
    assert list(up) == [True, True, True, False, False, False, False, False]
    assert list(down) == [False, False, False, True, True, True, True, True]
    assert not own.any()
    up, down, own = ab.bpm_sides("QB5", ["B4", "MQB5", "B6"], ["B4", "QB5", "MQB5", "B6"], mover=True)
    assert list(own) == [False, True, False] and list(up) == [True, False, False] and list(down) == [False, False, True]
    up, down, own = ab.bpm_sides("NOT_THERE", NAMES, SEQUENCE)
    assert not up.any() and down.all()


def test_accept_when_half_of_downstream_reach_the_lower_bound():
    # downstream S/N: 3, 2, 1.5, 0.2, 0.1 -> 3 of 5 >= 1
    r = judge([0, 0, 0, 0.03, 0.02, 0.015, 0.002, 0.001])
    assert r["decision"] == ab.ACCEPT and r["n_ok"] == 3 and r["n_downstream"] == 5


def test_raise_to_the_amplitude_that_reaches_the_lower_bound():
    # downstream S/N 0.5, 0.4, 0.3, 0.2, 0.1: the 3rd largest (0.3) must reach 1 -> x3.33, capped by max_raise 3
    r = judge([0, 0, 0, 0.005, 0.004, 0.003, 0.002, 0.001])
    assert r["decision"] == ab.RETRY_LOW
    assert r["next_amplitude"] == pytest.approx(0.03)
    assert r["a_need"] == pytest.approx(0.01 / 0.3)


def test_skip_when_the_reading_limit_comes_first():
    # B4 already at 1.9 mm and moves 0.05 mm per 0.01: room 0.1 mm -> A_up = 0.8 * 0.02 = 0.016 < A_need
    o0 = [0, 0, 0, 1.9, 0, 0, 0, 0]
    r = judge([0, 0, 0, 0.05, 0.004, 0.003, 0.002, 0.001], o0_y=o0)
    assert r["decision"] == ab.SKIP_READING
    assert r["limiting_bpm"] == "B4:y"
    assert r["a_up"] == pytest.approx(0.8 * 0.1 / 0.05 * 0.01, rel=0.1)


def test_skip_when_the_hardware_limit_comes_first():
    r = judge([0, 0, 0, 0.005, 0.004, 0.003, 0.002, 0.001], hw_room=0.012)
    assert r["decision"] == ab.SKIP_HARDWARE


def test_hardware_limit_reached_but_lower_bound_met_is_accepted():
    r = judge([0, 0, 0, 0.03, 0.02, 0.015, 0.002, 0.001], hw_room=0.01)
    assert r["decision"] == ab.ACCEPT


def test_reading_above_the_limit_is_taken_again_smaller():
    o0 = [0, 0, 0, 1.5, 0, 0, 0, 0]
    r = judge([0, 0, 0, 0.8, 0.02, 0.015, 0.002, 0.001], o0_y=o0)
    assert r["decision"] == ab.RETRY_LIMIT
    assert r["next_amplitude"] < 0.01


def test_bpm_outside_the_limit_before_is_left_out():
    o0 = [0, 0, 0, 2.5, 0, 0, 0, 0]
    r = judge([0, 0, 0, 0.03, 0.02, 0.015, 0.002, 0.001], o0_y=o0)
    assert r["decision"] == ab.ACCEPT
    assert "B4:y" in r["outside_before"]


def test_upstream_movement_is_a_jump():
    r = judge([0.02, 0.03, 0.02, 0.03, 0.02, 0.015, 0.002, 0.001])
    assert r["decision"] == ab.RETRY_JUMP
    assert r["upstream_median_snr"] > 0.5


def test_window_of_12_11_has_no_jump_or_beam_checks():
    """2026-12-10 evening: the window turns the jump / no-beam checks off; the pair is judged by the |dO| target only."""
    off = ab.BoundsSettings(criterion=ab.CRITERION_CHANGE, jump_and_beam_checks=False)
    r = judge([0.02, 0.03, 0.02, 0.03, 0.02, 0.015, 0.002, 0.001], settings=off)
    assert r["decision"] == ab.RETRY_LOW  # an upstream movement is not a jump any more
    z = np.zeros((10, 8))
    r = judge([0, 0, 0, 1.2, 0.3, 0, 0, 0], settings=off, shots={"+": (z, z), "-": (z, z)})
    assert r["decision"] == ab.ACCEPT  # shots without beam are not looked at
    assert ab.probe_beam_check(z, z, SIGMA, SIGMA, None, None, np.zeros(8, bool), off) == (True, "")
    table = ab.NoiseTable(sigma_x=dict(zip(NAMES, [5.0] * 8)), sigma_y=dict(zip(NAMES, [5.0] * 8)), source="test")
    assert ab.noise_check(table, NAMES, off) == (True, "")
    assert not ab.noise_check(table, NAMES, ab.BoundsSettings())[0]


def test_jump_shots_and_beam():
    rng = np.random.default_rng(1)
    s = ab.BoundsSettings()
    x = rng.normal(0, 0.01, (10, 8))
    y = rng.normal(0, 0.01, (10, 8))
    assert ab.jump_shots(x, y, SIGMA, SIGMA, s) == []
    y[6:] += 0.5  # 4 shots 50 sigma away at every BPM
    assert ab.jump_shots(x, y, SIGMA, SIGMA, s) == [6, 7, 8, 9]
    y2 = rng.normal(0, 0.01, (10, 8))
    y2[0] += 0.5  # only the first shot: not a jump (skip_first_shots), but the first-shot lag is seen
    assert ab.jump_shots(x, y2, SIGMA, SIGMA, s) == []
    assert ab.first_shot_lag(x, y2, SIGMA, SIGMA, s)
    assert ab.beam_check(x, y, s)[0]
    z = np.zeros((10, 8))
    assert not ab.beam_check(z, z, s)[0]
    frozen = np.tile(x[0], (10, 1))
    assert not ab.beam_check(frozen, frozen, s)[0]
    assert ab.beam_check(frozen, frozen, ab.BoundsSettings(check_frozen=False))[0]


def test_noise_table_leaves_out_jumps_and_beam_off_shots(tmp_path):
    rng = np.random.default_rng(2)
    n = 2000
    x = rng.normal(0.1, 0.02, (n, 3))
    y = rng.normal(-0.2, 0.05, (n, 3))
    x[::200] += 3.0          # 0.5 % jumps of 3 mm
    x[100:120] = 0.0          # beam off
    y[100:120] = 0.0
    table = ab.NoiseTable.from_shots(["A", "B", "C"], x, y, source="test")
    assert table.sigma_x["A"] == pytest.approx(0.02, rel=0.08)
    assert table.sigma_y["B"] == pytest.approx(0.05, rel=0.08)
    path = tmp_path / "bpm_noise_20261209_120000.csv"
    table.to_csv(path)
    back = ab.NoiseTable.from_csv(path)
    assert back.sigma_x["A"] == pytest.approx(table.sigma_x["A"], rel=1e-5)
    assert ab.newest_noise_table(str(tmp_path)) == str(path)


def test_reads_the_noise_table_of_the_notes():
    path = os.path.join(os.path.dirname(__file__), "..", "..", "corrector-mover-bba-notes", "bpm-noise", "bpm-1450-1500.csv")
    if not os.path.isfile(path):
        pytest.skip("notes folder not next to this repository")
    table = ab.NoiseTable.from_csv(path)
    assert table.sigma_y["MQD4BFF"] == pytest.approx(0.1004, rel=0.01)  # 100.4 um, snr-definition.md
    assert table.sigma_x["MQD2X"] == pytest.approx(0.0283, rel=0.01)


def test_probe_and_hardware_room():
    ok, reason, safe = ab.probe_check(["A", "B"], [0.1, 2.4], [0, 0], [0.1, 1.6], [0, 0], 0.01, ab.BoundsSettings())
    assert not ok and "B:x" in reason
    assert safe == pytest.approx(0.8 * 0.01 * 0.4 / 0.8)
    assert ab.hardware_room(-4.2, 5.0) == pytest.approx(0.8)
    assert ab.hardware_room(300, 1000, 1000) == pytest.approx(700)
    assert ab.hardware_room(0.1, 0.0) == np.inf


def test_move_pair_out(tmp_path):
    a, b = tmp_path / "DATA_ZH1X_p0000.pkl", tmp_path / "DATA_ZH1X_m0000.pkl"
    a.write_text("p")
    b.write_text("m")
    moved = ab.move_pair_out(str(tmp_path), [str(a), str(b)], "retry: jump", "try1")
    assert len(moved) == 2 and not a.exists() and all(os.path.isfile(m) for m in moved)
    assert "rejected_pairs" in moved[0] and "try1_jump" in moved[0]


# --- 2026-12-09: no beam = readings that jump around; first amplitude from a reference -------------------
def beam_shots(n=10, sigma=0.01, offset=0.5, seed=1):
    rng = np.random.default_rng(seed)
    x = offset + rng.normal(0.0, sigma, (n, len(NAMES)))
    y = -offset + rng.normal(0.0, sigma, (n, len(NAMES)))
    return x, y


def test_readings_that_jump_around_are_no_beam():
    s = ab.BoundsSettings()
    x, y = beam_shots()
    assert ab.beam_check(x, y, s, SIGMA, SIGMA) == (True, "")
    assert np.median(ab.shot_scatter(x, y, SIGMA, SIGMA)) < 1.5      # noise only: about 0.7
    rng = np.random.default_rng(2)
    wild_x, wild_y = rng.uniform(-3, 3, x.shape), rng.uniform(-3, 3, y.shape)
    ok, reason = ab.beam_check(wild_x, wild_y, s, SIGMA, SIGMA)
    assert not ok and "jump around" in reason
    # beam off for the last 6 of 10 shots: most pairs are wild -> no beam
    mixed_x, mixed_y = x.copy(), y.copy()
    mixed_x[4:], mixed_y[4:] = wild_x[4:], wild_y[4:]
    assert not ab.beam_check(mixed_x, mixed_y, s, SIGMA, SIGMA)[0]
    # one orbit jump (a step) is not "no beam": only one pair changes; the jump check takes it
    step_x = x.copy()
    step_x[5:] += 1.5
    assert ab.beam_check(step_x, y, s, SIGMA, SIGMA)[0]
    assert ab.jump_shots(step_x, y, SIGMA, SIGMA, s)


def test_probe_beam_check():
    s = ab.BoundsSettings()
    up, down, own = ab.bpm_sides("ACT", NAMES, SEQUENCE)
    base_x, base_y = np.full(len(NAMES), 0.5), np.full(len(NAMES), -0.5)
    x, y = beam_shots(n=3)
    # the actuator moves the downstream BPMs by 1 mm; the first probe shot is still the old pulse
    y[1:, 3:] += 1.0
    assert ab.probe_beam_check(x, y, SIGMA, SIGMA, base_x, base_y, up, s) == (True, "")
    rng = np.random.default_rng(3)
    wild_x, wild_y = rng.uniform(-3, 3, x.shape), rng.uniform(-3, 3, y.shape)
    assert not ab.probe_beam_check(wild_x, wild_y, SIGMA, SIGMA, base_x, base_y, up, s)[0]
    # two shots only: the pair test is not used (first shot may be old); the upstream test still finds it
    ok, reason = ab.probe_beam_check(wild_x[:2], wild_y[:2], SIGMA, SIGMA, base_x, base_y, up, s)
    assert not ok and "upstream" in reason
    zeros = np.zeros_like(x)
    assert ab.probe_beam_check(zeros, zeros, SIGMA, SIGMA, base_x, base_y, up, s) == (False, "no beam on the probe")


def test_noise_check():
    s = ab.BoundsSettings(noise_max=0.2)
    good = ab.NoiseTable({n: 0.02 for n in NAMES}, {n: 0.01 for n in NAMES}, source="t")
    bad = ab.NoiseTable({n: 1.5 for n in NAMES}, {n: 0.01 for n in NAMES}, source="t")
    assert ab.noise_check(good, NAMES, s)[0]
    ok, reason = ab.noise_check(bad, NAMES, s)
    assert not ok and "in x" in reason


def test_noise_file_that_does_not_match_the_bpms_now():
    """2026-12-09: the real-machine noise file used in the simulation made every pair a jump (0 of 63 accepted)."""
    s = ab.BoundsSettings()
    rng = np.random.default_rng(3)
    x = rng.normal(0, 0.01, (10, len(NAMES)))
    y = rng.normal(0, 0.01, (10, len(NAMES)))
    assert ab.noise_file_check(x, y, SIGMA, SIGMA, NAMES, s) == (True, "")
    small = SIGMA.copy()
    small[:3] = 0.001   # 3 of 8 BPMs: the file says 1 um, they spread 10 um
    ok, reason = ab.noise_file_check(x, y, SIGMA, small, NAMES, s)
    assert not ok and "in y" in reason and "B1" in reason
    small[:2] = 0.01    # 1 of 8 (below 30%): still used
    assert ab.noise_file_check(x, y, SIGMA, small, NAMES, s)[0]


def test_scatter_message_names_the_limit():
    # successive shots 0.016 apart: 1.1 x the noise; ordinary beam, but above a limit of 1 (the screenshots of 12/9)
    x = np.array([[0.008 * (-1) ** k] * len(NAMES) for k in range(10)])
    ok, reason = ab.scatter_check(x, x, SIGMA, SIGMA, ab.BoundsSettings(beam_scatter_max=1.0))
    assert not ok and "No beam: shot-to-shot" in reason and "above 1 x the noise" in reason
    assert ab.scatter_check(x, x, SIGMA, SIGMA, ab.BoundsSettings())[0]   # the default 5 keeps it


class FakeState:
    def __init__(self, setting, y, name="ACT", n=10):
        self.setting, self.y, self.name, self.n = setting, np.asarray(y, float), name, n

    def get_correctors(self, names):
        return {"names": names, "bdes": [self.setting]}

    def get_orbit(self, names):
        return {"names": NAMES, "x": np.zeros(len(NAMES)), "y": self.y, "nshots": self.n}


def test_reference_from_folder_and_first_amplitude(tmp_path):
    g = np.array([0, 0, 0, 5.0, 4.0, 3.0, 2.0, 1.0])  # mm per unit at the downstream BPMs (S/N 5..1 at 0.01)
    states = {}
    for sign, value in (("p", 0.01), ("m", -0.01)):
        path = tmp_path / f"DATA_ACT_{sign}0000.pkl"
        path.write_text("")
        states[str(path)] = FakeState(value, g * value)
    (tmp_path / "DATA_ACT_p0001.pkl").write_text("")  # a half pair of a later iteration is not used
    ref = ab.ReferenceResponse.from_folder(str(tmp_path), NAMES, ["ACT", "OTHER"], load_state=lambda p: states[p])
    assert sorted(ref.gains) == ["ACT"]
    gain = ref.get("ACT")
    assert gain["amplitude"] == pytest.approx(0.01)
    np.testing.assert_allclose(gain["y"], g)
    up, down, own = ab.bpm_sides("ACT", NAMES, SEQUENCE)
    s = ab.BoundsSettings()
    base = np.zeros(len(NAMES))
    r = ab.start_amplitude(gain, sigma_x=SIGMA, sigma_y=SIGMA, base_x=base, base_y=base, downstream=down,
                           planes=("y",), hw_room=5.0, settings=s)
    # noise of g: 0.01 * sqrt(2/10) / 2 / 0.01 = 0.2236 per unit; 3rd largest of (g - 2 x 0.2236) / sigma
    noise = 0.01 * np.sqrt(0.2) / 2 / 0.01
    s3 = (3.0 - 2 * noise) / 0.01
    assert r["a_low"] == pytest.approx(1.2 / s3)
    assert r["a_up"] == pytest.approx(0.8 * 2.0 / (5.0 - 2 * noise))
    assert r["amplitude"] == pytest.approx(min(r["a_low"], r["a_up"], 10 * 0.01))
    assert r["capped_by"] == "lower bound" and r["reachable"]
    # the orbit is already at -1.999 mm at the strongest BPM: the reading limit sets the first amplitude
    base_y = base.copy()
    base_y[3] = -1.999
    r = ab.start_amplitude(gain, sigma_x=SIGMA, sigma_y=SIGMA, base_x=base, base_y=base_y, downstream=down,
                           planes=("y",), hw_room=5.0, settings=ab.BoundsSettings(start_max_factor=1000))
    assert r["capped_by"] == "reading" and r["limiting"] == (3, "y") and not r["reachable"]
    # a reference response inside its noise: the amplitude needed at least, from |dO| + 2 delta
    weak = dict(gain, y=g * 0.02)  # 0.1 ... 0.02 mm per unit: below 2 x 0.2236 everywhere
    r = ab.start_amplitude(weak, sigma_x=SIGMA, sigma_y=SIGMA, base_x=base, base_y=base, downstream=down,
                           planes=("y",), hw_room=5.0, settings=ab.BoundsSettings(start_max_factor=1e9))
    assert r["at_least"] and r["a_low"] == pytest.approx(1.2 / ((0.06 + 2 * noise) / 0.01))
    # no response at all and no downstream BPM with a noise value: no amplitude (the initial value is used)
    flat = dict(gain, y=np.zeros(len(NAMES)))
    r = ab.start_amplitude(flat, sigma_x=SIGMA, sigma_y=SIGMA, base_x=base, base_y=base, downstream=down,
                           planes=("y",), hw_room=5.0, settings=s)
    assert r["at_least"] and r["amplitude"] == pytest.approx(min(1.2 / (2 * noise / 0.01), 10 * 0.01))
    nan = np.full(len(NAMES), np.nan)
    assert ab.start_amplitude(gain, sigma_x=nan, sigma_y=nan, base_x=base, base_y=base, downstream=down,
                              planes=("y",), hw_room=5.0, settings=s)["amplitude"] is None


def test_ict_check():
    icts = {"names": ["ext:EXTcharge", "BIM:DR:nparticles"], "charge": np.array([0.36, 0.29])}
    off = ab.BoundsSettings()
    assert ab.ict_check({"names": [], "charge": []}, off) == (True, "")   # off by default: never judges
    on = ab.BoundsSettings(ict_check=True, ict_min=0.05)
    assert ab.ict_check(icts, on)[0]
    low = {"names": icts["names"], "charge": np.array([0.36, -0.003])}   # 11/19 18:06: one read near 0
    ok, reason = ab.ict_check(low, on)
    assert not ok and "BIM:DR:nparticles" in reason and "below 0.05" in reason
    ok, reason = ab.ict_check({"names": ["BIM:DR:nparticles"], "charge": [None]}, on)  # PV without a value
    assert not ok and "no value" in reason
    assert np.isnan(ab.ict_value(icts, "not there"))


def test_noise_shots_csv_round_trip(tmp_path):
    rng = np.random.default_rng(3)
    x = rng.normal(0.0, 0.01, (6, 3))
    y = rng.normal(0.5, 0.002, (6, 3))
    x[2, 1] = np.nan  # a BPM that did not read in one shot
    path = tmp_path / "NOISE_20261209_120000_shots.csv"
    ab.write_shots_csv(path, ["MQF1X", "MQD2X", "MQF3X"], x, y, "mm", taken_at="2026-12-09T12:00:00",
                       icts={"names": ["BIM:DR:nparticles"], "charge": [0.29]})
    header = open(path).readline().strip().split(",")
    assert header[:4] == ["shot", "measurement start", "MQF1X X (um)", "MQF1X Y (um)"]
    assert header[-1] == "BIM:DR:nparticles (one read)"
    names, x2, y2 = ab.read_shots_csv(path, "mm")
    assert names == ["MQF1X", "MQD2X", "MQF3X"]
    assert np.isnan(x2[2, 1])
    ok = np.isfinite(x)
    assert np.allclose(x2[ok], x[ok], rtol=1e-5) and np.allclose(y2, y, rtol=1e-5)
    assert ab.shots_csv_name("/a/NOISE_20261209_120000.pkl") == "/a/NOISE_20261209_120000_shots.csv"


# --- criterion "change": largest downstream |dO| >= change_min (2026-12-10) ---------------------------------
CHANGE = ab.BoundsSettings(criterion=ab.CRITERION_CHANGE, change_min=1.0)
CHANGE_SKIP = ab.BoundsSettings(criterion=ab.CRITERION_CHANGE, change_min=1.0, keep_at_limit=False)


def test_change_keeps_the_pair_below_the_target_by_default():
    assert ab.BoundsSettings().keep_at_limit is True


def test_change_accepts_when_the_largest_downstream_change_reaches_the_target():
    # upstream B2 moves more (it is not counted); downstream largest 1.2 mm at B5
    r = judge([0, 0.0, 0, 0.3, -1.2, 0.01, 0.001, 0.0], settings=CHANGE)
    assert r["decision"] == ab.ACCEPT
    assert r["max_change"] == pytest.approx(1.2) and r["max_change_at"] == "B5:y"


def test_change_raises_in_proportion_with_its_own_factor_limit():
    # largest 0.05 mm -> needs x20; one step at most change_max_raise (10)
    r = judge([0, 0, 0, 0.05, 0.01, 0.001, 0, 0], settings=CHANGE)
    assert r["decision"] == ab.RETRY_LOW
    assert r["a_need"] == pytest.approx(0.01 * 20)
    assert r["next_amplitude"] == pytest.approx(0.1)
    # largest 0.5 mm -> needs x2, aims at x2.2 (change_safety 1.1)
    r = judge([0, 0, 0, 0.5, 0.01, 0.001, 0, 0], settings=CHANGE)
    assert r["next_amplitude"] == pytest.approx(0.022)


def test_change_skips_when_the_reading_limit_comes_first():
    # B4 at 1.5 mm, moves 0.4 mm: room 0.5 mm -> A_up = 0.8 * 0.5 / 0.4 * A = A, below the 2.5 A needed
    r = judge([0, 0, 0, 0.4, 0.01, 0.001, 0, 0], o0_y=[0, 0, 0, 1.5, 0, 0, 0, 0], settings=CHANGE_SKIP)
    assert r["decision"] == ab.SKIP_READING and r["limiting_bpm"] == "B4:y"
    # by default (keep on) the same pair is at the limit and kept
    r = judge([0, 0, 0, 0.4, 0.01, 0.001, 0, 0], o0_y=[0, 0, 0, 1.5, 0, 0, 0, 0], settings=CHANGE)
    assert r["decision"] == ab.ACCEPT_AT_LIMIT and r["limiting_bpm"] == "B4:y"


def test_change_leaves_out_bpms_without_sigma_and_the_other_plane():
    sigma = SIGMA.copy()
    sigma[3] = np.nan  # B4 has no noise value
    up, down, own = ab.bpm_sides("ACT", NAMES, SEQUENCE)
    plus, minus = pair([0, 0, 0, 2.0, 0.3, 0, 0, 0], d_o_x=[0, 0, 0, 0, 0.5, 0, 0, 0])
    r = ab.evaluate_pair(names=NAMES, plus=plus, minus=minus, sigma_x=SIGMA, sigma_y=sigma, upstream=up,
                         downstream=down, own=own, planes=("y",), amplitude=0.01, hw_room=5.0,
                         settings=dataclasses_replace(CHANGE, reading_limit=10.0))
    assert r["max_change"] == pytest.approx(0.3) and r["max_change_at"] == "B5:y"
    assert r["decision"] == ab.RETRY_LOW


def dataclasses_replace(settings, **changes):
    import dataclasses
    return dataclasses.replace(settings, **changes)


def test_change_first_amplitude_from_the_reference():
    up, down, own = ab.bpm_sides("ACT", NAMES, SEQUENCE)
    gain = {"x": np.zeros(len(NAMES)), "y": np.array([0, 0, 0, 5.0, 2.0, 1.0, 0, 0]), "amplitude": 0.01,
            "nshots": (10, 10)}
    r = ab.start_amplitude(gain, sigma_x=SIGMA, sigma_y=SIGMA, base_x=np.zeros(len(NAMES)), base_y=np.zeros(len(NAMES)),
                           downstream=down, planes=("y",), hw_room=5.0, settings=CHANGE)
    # largest gain 5 mm per unit less 2 x its noise (0.01 x sqrt(1/10 + 1/10) / 2 / 0.01 = 0.224): 1.1 mm needs 0.242
    assert r["a_low"] == pytest.approx(1.1 / (5.0 - 2 * 0.01 * np.sqrt(0.2) / 2 / 0.01), rel=1e-6)


def test_bpm_table_has_one_row_per_bpm_and_plane(tmp_path):
    import csv
    r = judge([0, 0, 0, 1.2, 0.3, 0, 0, 0], settings=CHANGE)
    plus, minus = pair([0, 0, 0, 1.2, 0.3, 0, 0, 0])
    path = tmp_path / ab.BPM_TABLE
    for attempt in (1, 2):
        ab.append_bpm_table(str(path), r, label="ACT", iteration=0, attempt=attempt, unit="A", bpm_unit="mm",
                            plus=plus, minus=minus, before={"x": np.zeros(8), "y": np.full(8, 0.1)})
    rows = list(csv.DictReader(open(path)))
    assert len(rows) == 2 * 2 * len(NAMES)
    row = next(r for r in rows if r["BPM"] == "B4" and r["plane"] == "y")
    assert row["side"] == "downstream" and row["judged"] == "1" and row["decision"] == ab.ACCEPT
    assert float(row["plus [mm]"]) == pytest.approx(1.2) and float(row["minus [mm]"]) == pytest.approx(-1.2)
    assert float(row["S/N"]) == pytest.approx(120) and float(row["before [mm]"]) == pytest.approx(0.1)
    assert next(r for r in rows if r["BPM"] == "B1")["side"] == "upstream"


def test_change_keep_at_limit_takes_the_pair_at_the_limit_and_keeps_it():
    keep = dataclasses_replace(CHANGE, keep_at_limit=True)
    o0 = [0, 0, 0, 1.5, 0, 0, 0, 0]
    # A = 0.01 moves B4 by 0.1 mm: room 0.5 mm -> cap 0.8 * 0.5 / 0.1 * 0.01 = 0.04; 1 mm needs 0.1
    r = judge([0, 0, 0, 0.1, 0.01, 0, 0, 0], o0_y=o0, settings=keep)
    assert r["decision"] == ab.RETRY_LOW and r["next_amplitude"] == pytest.approx(0.04, rel=0.05)
    # at the cap: kept
    r = judge([0, 0, 0, 0.4, 0.04, 0, 0, 0], o0_y=o0, amplitude=0.04, settings=keep)
    assert r["decision"] == ab.ACCEPT_AT_LIMIT and r["accepted"] and ab.is_accepted(r["decision"])
    # without the option the same pair is skipped
    r = judge([0, 0, 0, 0.4, 0.04, 0, 0, 0], o0_y=o0, amplitude=0.04, settings=CHANGE_SKIP)
    assert r["decision"] == ab.SKIP_READING and not r["accepted"]


def test_change_keeps_the_last_attempt_below_the_target():
    up, down, own = ab.bpm_sides("ACT", NAMES, SEQUENCE)
    plus, minus = pair([0, 0, 0, 0.5, 0.01, 0, 0, 0])
    common = dict(names=NAMES, plus=plus, minus=minus, sigma_x=SIGMA, sigma_y=SIGMA, upstream=up, downstream=down,
                  own=own, planes=("y",), amplitude=0.01, hw_room=5.0)
    r = ab.evaluate_pair(**common, settings=CHANGE, last_attempt=True)
    assert r["decision"] == ab.ACCEPT_AT_LIMIT and r["max_change"] == pytest.approx(0.5)
    r = ab.evaluate_pair(**common, settings=CHANGE, last_attempt=False)
    assert r["decision"] == ab.RETRY_LOW
    r = ab.evaluate_pair(**common, settings=CHANGE_SKIP, last_attempt=True)
    assert r["decision"] == ab.RETRY_LOW


# --- the BPM limit on the change from the orbit before (2026-12-10 evening) ------------------------------
CHANGE_ON_CHANGE = dataclasses_replace(CHANGE, limit_on=ab.LIMIT_CHANGE)


def test_limit_on_the_reading_by_default():
    assert ab.BoundsSettings().limit_on == ab.LIMIT_READING


def test_limit_on_change_lets_an_offset_bpm_move():
    # B4 already at 1.5 mm moves 0.8 mm: the reading 2.3 mm is over 2 mm, the change 0.8 mm is not
    d_o = [0, 0, 0, 0.8, 0.01, 0.001, 0, 0]
    offset = [0, 0, 0, 1.5, 0, 0, 0, 0]
    on_reading = judge(d_o, o0_y=offset, settings=CHANGE)
    assert on_reading["decision"] == ab.RETRY_LIMIT and "read 2.3" in on_reading["reason"]
    on_change = judge(d_o, o0_y=offset, settings=CHANGE_ON_CHANGE)
    assert on_change["decision"] == ab.RETRY_LOW and on_change["limit_on"] == ab.LIMIT_CHANGE
    # room is the whole limit: A_up = 0.8 * 2 / g, g = (0.8 - 2 x the noise of dO) / 0.01; next 0.01 * 1.1 / 0.8
    gain = (0.8 - 2.0 * 0.01 * np.sqrt(2.0 / 10) / 2.0) / 0.01
    assert on_change["a_up"] == pytest.approx(0.8 * 2.0 / gain)
    assert on_change["next_amplitude"] == pytest.approx(0.01 * 1.1 / 0.8)


def test_limit_on_change_still_limits():
    # a change of 2.5 mm is over a 2 mm change limit, whatever the orbit before
    r = judge([0, 0, 0, 2.5, 0.01, 0.001, 0, 0], settings=CHANGE_ON_CHANGE)
    assert r["decision"] == ab.RETRY_LIMIT and "changed 2.5" in r["reason"]
    # a BPM beyond the limit before is left out with the reading itself, and limited with the change
    r = judge([0, 0, 0, 0.5, 0.01, 0.001, 0, 0], o0_y=[0, 0, 0, 2.5, 0, 0, 0, 0], settings=CHANGE)
    assert "B4:y" in r["outside_before"]
    r = judge([0, 0, 0, 0.5, 0.01, 0.001, 0, 0], o0_y=[0, 0, 0, 2.5, 0, 0, 0, 0], settings=CHANGE_ON_CHANGE)
    assert not r["outside_before"] and r["limiting_bpm"] == "B4:y"


def test_probe_with_the_limit_on_change():
    s = dataclasses_replace(ab.BoundsSettings(), limit_on=ab.LIMIT_CHANGE)
    # B was at 2.5 mm before (left out with the reading itself): 2.6 mm is a change of 0.1 mm -> fine
    ok, reason, safe = ab.probe_check(["A", "B"], [0.1, 2.6], [0, 0], [0.1, 2.5], [0, 0], 0.01, s)
    assert ok
    # a change of 2.5 mm is over: safe amplitude 0.8 * 0.01 * 2 / 2.5
    ok, reason, safe = ab.probe_check(["A", "B"], [0.1, 5.0], [0, 0], [0.1, 2.5], [0, 0], 0.01, s)
    assert not ok and "B:x changed 2.5" in reason and safe == pytest.approx(0.8 * 0.01 * 2.0 / 2.5)
    # the same probe with the reading itself: B is left out (it was beyond the limit before)
    ok, _, _ = ab.probe_check(["A", "B"], [0.1, 5.0], [0, 0], [0.1, 2.5], [0, 0], 0.01, ab.BoundsSettings())
    assert ok



# --- no sigma in a plane stops the run (2026-12-10 evening) ----------------------------------------------
def test_no_sigma_in_a_plane_raises():
    same = np.ones((100, 3))  # every shot reads the same value (frozen BPMs or a noise-free model)
    table = ab.NoiseTable.from_shots(["A", "B", "C"], same, same, source="test", settings=ab.BoundsSettings())
    with pytest.raises(ab.NoNoiseError, match="no BPM noise in x"):
        ab.require_sigma(table, ["A", "B", "C"])
    # one BPM with a sigma in each plane is enough to go on (the others are left out of the S/N, as before)
    ok = ab.NoiseTable({"A": 0.01}, {"B": 0.02}, source="test")
    ab.require_sigma(ok, ["A", "B", "C"])
    # sigma 0 counts as no sigma
    with pytest.raises(ab.NoNoiseError, match="no BPM noise in y"):
        ab.require_sigma(ab.NoiseTable({"A": 0.01}, {"B": 0.0}, source="test"), ["A", "B"])
