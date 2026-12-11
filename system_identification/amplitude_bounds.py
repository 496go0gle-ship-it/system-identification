"""Excitation amplitude of the combined SysID from a lower and an upper bound of the response (2026-12-09).

Used by SysID_corrector_and_mover_GUI.py when "Use response bounds" is on. Everything here is plain numpy,
so it can be checked without Qt or a machine (tests/test_amplitude_bounds.py).

Definitions (corrector-mover-bba-notes/snr-definition.md):
    dO_i   = (O+_i - O-_i) / 2         orbit change at BPM i for one +/- pair (mean over the shots of each state)
    sigma_i                            noise of BPM i: RMS of its reading with nothing changed (measured on the day)
    S/N_i  = |dO_i| / sigma_i          one number per BPM and plane, not divided by the number of shots

One actuator (a corrector, or one plane of a quadrupole mover) is measured in attempts. After each +/- pair:
    1. beam      every state must have beam (enough BPMs read, the shots are not all the same reading)
    2. limit     no reading |O+/-_i| above the reading limit (2 mm) at a BPM that was inside it before
    3. jump      upstream BPMs (true response 0) must not move: median upstream S/N <= 0.5, and no shot whose
                 orbit is far (5 sigma) from the rest of its state at many BPMs
    4. lower     criterion "snr" (2026-12-09): accept when at least `fraction_min` of the downstream BPMs in the
                 plane the actuator moves reach S/N >= snr_min (the mover's own BPM is not counted: it moves with
                 the quadrupole).
                 criterion "change" (2026-12-10, used from 12/11): accept when the largest |dO_i| over the same
                 BPMs (downstream, moved plane, with a noise value, not the mover's own BPM) reaches change_min
                 (1 mm). snr_min is then only drawn and counted (the BBA keeps the responses above it).
    5. raise     otherwise compute the amplitude that reaches the lower bound and take the next attempt with
                     A_next = min(A_need * raise_safety, A * max_raise, A_cap)
                 ("change": change_safety and change_max_raise instead of raise_safety and max_raise)
                 where A_cap = min(A_up, A_hw):
                     A_up = margin * min_i (U - |O0_i|) / g_i,   g_i = |dO_i| / A,  O0_i = (O+_i + O-_i) / 2
                     A_hw = hardware limit - |setting before|   (both sides of +/- inside the limit)
                 If even A_cap cannot reach the lower bound (predicted), or A_next is not larger than A, the
                 actuator is skipped and the bound that stopped it is recorded.
A pair that fails 1-3 is not used: it is moved out of the data folder (rejected_pairs/) and taken again.

No beam (2026-12-09, from the experimenter's expectation, not yet seen on the machine): without beam the BPM
readings are expected to jump around from shot to shot rather than read 0. A state (or the probe) therefore
also counts as "no beam" when the median over the BPMs of |shot k+1 - shot k| / (sqrt(2) sigma) is above
beam_scatter_max (noise only: about 0.7) for most successive shot pairs, and the noise measurement at START
is not used when the median sigma is above noise_max.
With ict_check on (off by default), a state also counts as "no beam" when one charge monitor (ict_name, the DR
ICT on ATF2) reads below ict_min. Either way the pair is taken again beam_retakes times, 1 s apart, before the
run pauses (dips of the beam of a few shots are common).

First amplitude (2026-12-09): with a reference SysID folder, the first attempt of each actuator starts from the
amplitude that the reference response predicts for the lower bound, inside the upper bounds (start_amplitude).

Every judged pair also adds one row per BPM and plane to bpm_readings.csv in the data folder (append_bpm_table):
the orbit before, the + and - readings, dO, sigma and S/N, with the decision of the pair (2026-12-10).
"""

import csv
import math
import os
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime

import numpy as np

REJECTED_FOLDER = "rejected_pairs"
NOISE_STATE_PREFIX = "NOISE_"      # raw shots of the noise measurement (must not start with DATA)
NOISE_TABLE_PREFIX = "bpm_noise_"  # sigma table, same columns as corrector-mover-bba-notes/bpm-noise/*.csv
UNIT_PER_UM = {"mm": 1e-3, "um": 1.0, "m": 1e-6}

# Decisions written to the record and the log
ACCEPT = "accepted"
ACCEPT_AT_LIMIT = "accepted: below the target, kept"  # "change" with keep_at_limit (2026-12-10)
RETRY_LOW = "retry: below the lower bound"
RETRY_JUMP = "retry: jump"
RETRY_LIMIT = "retry: reading above the limit"
RETRY_BEAM = "retry: no beam"
SKIP_READING = "skipped: reading limit"
SKIP_HARDWARE = "skipped: hardware limit"
SKIP_ATTEMPTS = "skipped: attempts used up"
SKIP_NO_DOWNSTREAM = "skipped: no downstream BPM with a noise value"
SKIP_UNREAD = "skipped: setting not read"  # the setting before the move gave no value: nothing is written (2026-12-11)

# What the BPM limit is applied to (2026-12-10 evening, the user's request: a switch)
LIMIT_READING = "reading"    # the reading itself, |O0 +/- dO| <= limit (a BPM already beyond it is left out)
LIMIT_CHANGE = "change"      # the change from the orbit before the actuator is moved, |dO| <= limit (every BPM)

CRITERION_SNR = "snr"        # share of the downstream BPMs at S/N >= snr_min (2026-12-09)
CRITERION_CHANGE = "change"  # largest downstream |dO| >= change_min (2026-12-10, used from 12/11)
BPM_TABLE = "bpm_readings.csv"  # one row per BPM and plane for every judged pair (append_bpm_table)


@dataclass
class BoundsSettings:
    """Every number the bounded SysID uses. snr_min and fraction_min may be changed while it runs."""
    criterion: str = CRITERION_SNR    # "snr" or "change" (the window starts with "change", 2026-12-10)
    snr_min: float = 1.0              # lower bound, S/N per BPM ("change": only drawn and counted)
    fraction_min: float = 0.5         # share of the downstream BPMs that must reach snr_min ("snr" only)
    change_min: float = 1.0           # "change": accept when the largest downstream |dO| reaches this [BPM unit]
    change_safety: float = 1.1        # "change": aim this far above change_min when raising
    change_max_raise: float = 10.0    # "change": largest factor from one attempt to the next (the largest |dO|
                                      # is far above the noise, so its proportional estimate is good)
    keep_at_limit: bool = True        # "change": when the reading / hardware limit stops the raise below the target,
                                      # take the pair at the limit and keep it (ACCEPT_AT_LIMIT) instead of skipping;
                                      # a pair below the target at the last attempt is kept too. On by default
                                      # (decision of 2026-12-10 evening); off skips such an actuator (no column in R)
    reading_limit: float = 2.0        # upper bound while an actuator is moved [BPM unit]: of |reading| or of |change|
    limit_on: str = LIMIT_READING     # LIMIT_READING: |reading| = |O0 +/- dO|; LIMIT_CHANGE: |dO| from the orbit before
    margin: float = 0.8               # A_up is computed with this share of the room to the limit
    corrector_limit: float = 5.0      # |corrector setting| limit [corrector unit]; 0 = none
    mover_limit_um: float = 1000.0    # |mover position| limit [um]; 0 = none
    max_attempts: int = 3             # pairs per actuator (accepted or not)
    max_raise: float = 3.0            # largest factor from one attempt to the next
    raise_safety: float = 1.2         # aim this far above the lower bound when raising
    jump_upstream_median: float = 0.5 # median upstream S/N above this = jump (noise only: about 0.16)
    min_upstream_bpms: int = 3        # the upstream check needs at least this many BPMs
    jump_shot_sigma: float = 5.0      # a shot is off at a BPM when it is this many sigma from the state median
    jump_shot_fraction: float = 0.3   # ... at this share of the BPMs of one plane
    skip_first_shots: int = 1         # shots left out of the shot checks (first shot may be the old orbit)
    beam_min_fraction: float = 0.5    # a shot has beam when this share of the BPMs read (finite, not 0)
    check_frozen: bool = True         # all shots of a state equal = no new pulse = no beam
    beam_scatter_max: float = 5.0     # readings jump around (no beam) when |shot-to-shot change| / (sqrt2 sigma) is above this
    beam_scatter_pairs: float = 0.5   # ... in this share of the successive shot pairs of a state (median over the BPMs)
    beam_retakes: int = 3             # on no beam: put the actuator back, wait beam_retake_wait_s and take the pair
    beam_retake_wait_s: float = 1.0   # again this many times before pausing (dips of 1-5 shots are common, 11/20)
    noise_max: float = 0.2            # median sigma above this [BPM unit] at START = no beam or unstable beam
    probe_shots: int = 3              # shots read after setting, before recording (0 = no probe); the last two
                                      # (both after the change) are also compared for the no-beam check
    start_max_factor: float = 10.0    # first amplitude from a reference: at most this many times its amplitude
    pair_max_gap_s: float = 60.0      # a half pair older than this is taken again with its other half
    retry_skipped: bool = False       # on resume, measure again actuators that an earlier run skipped
    noise_shots: int = 100            # shots of the noise measurement at START (32 s at 3.12 Hz; 2026-12-10 evening: 100)
    noise_at_end: bool = False        # measure the noise again when the run ends
    ict_check: bool = False           # also judge the beam from one charge monitor (ICT) of the state (2026-12-09)
    ict_name: str = "BIM:DR:nparticles"  # the DR ICT on ATF2 (11/19-20: median 0.29, lowest with beam 0.115)
    ict_min: float = 0.05             # no beam when the ICT reads below this (in the unit of the PV)
    jump_and_beam_checks: bool = True # the jump checks, the no-beam checks (shots, probe, ICT) and the noise check at
                                      # START; the window of 12/11 turns them off (only the 1 mm acceptance and the
                                      # limits are used, decision of 2026-12-10 evening)

    def as_record(self):
        return asdict(self)


# --- noise table -----------------------------------------------------------------------------------
class NoNoiseError(RuntimeError):
    """No selected BPM has a sigma in a plane: every actuator would be skipped (2026-12-10 evening)."""


def require_sigma(table, names):
    """Raise NoNoiseError when, in x or in y, none of the selected BPMs has a sigma (finite and > 0) in the table.

    Then every pair would be skipped as "no downstream BPM with a noise value". This happens when the BPMs read the
    same value at every shot (frozen BPMs, no beam, or a noise-free simulation) or no shot is usable. The run is
    stopped with this error instead (the user's decision of 2026-12-10 evening).
    """
    names = [str(n) for n in names]
    for plane in "xy":
        sigma = table.sigma(names, plane)
        if not np.any(np.isfinite(sigma) & (sigma > 0)):
            used = [table.shots_used.get(n, (0, 0))[0 if plane == "x" else 1] for n in names]
            left = [table.shots_excluded.get(n, (0, 0))[0 if plane == "x" else 1] for n in names]
            detail = (f"; about {int(np.median(left))} of {int(np.median(used) + np.median(left))} shots per BPM were "
                      f"left out (no beam, repeated readings or far off)") if any(used) or any(left) else ""
            raise NoNoiseError(
                f"no BPM noise in {plane}: none of the {len(names)} selected BPMs has a sigma in {table.source}"
                f"{detail}. Every actuator would be skipped, so SysID stops here. Check that the beam is on and the "
                f"BPMs update shot by shot, then START again in a new folder (a noise-free simulation reads the same "
                f"value at every shot: use tests/sim_gui_launcher.py, which gives the model the BPM noise)")


@dataclass
class NoiseTable:
    """sigma of each BPM and plane in the BPM unit, with where it came from."""
    sigma_x: dict
    sigma_y: dict
    source: str
    taken_at: str = ""
    shots_used: dict = field(default_factory=dict)      # {bpm: (n_x, n_y)}
    shots_excluded: dict = field(default_factory=dict)  # {bpm: (n_x, n_y)}

    def sigma(self, names, plane):
        table = self.sigma_x if plane == "x" else self.sigma_y
        return np.array([table.get(str(name), np.nan) for name in names], dtype=float)

    @classmethod
    def from_csv(cls, path, bpm_unit="mm", kind="raw"):
        """Read a table with the columns of corrector-mover-bba-notes/bpm-noise/bpm-1450-1500.csv (um).

        kind "raw" uses raw_um_X/Y. A BPM whose status is neither "ok" nor "reference" has no sigma.
        """
        column = {"raw": "raw_um", "sub": "sub_um", "sub_21ext": "sub_21ext_um"}[kind]
        factor = UNIT_PER_UM[bpm_unit]
        sx, sy = {}, {}
        with open(path, newline="") as file:
            for row in csv.DictReader(file):
                for plane, out in (("X", sx), ("Y", sy)):
                    status = row.get(f"status_{plane}", "ok") or "ok"
                    value = row.get(f"{column}_{plane}", "") or row.get(f"raw_um_{plane}", "")
                    if status in ("ok", "reference") and value not in ("", None):
                        out[row["BPM"]] = float(value) * factor
        if not sx and not sy:
            raise ValueError(f"no sigma in {path} (columns {column}_X/Y, status ok)")
        return cls(sx, sy, source=os.path.abspath(path), taken_at=_time_from_name(path))

    @classmethod
    def from_shots(cls, names, x, y, source, taken_at="", settings=None):
        """sigma from shots taken with nothing changed: the RMS (standard deviation) of the clean shots.

        Left out before the RMS: shots without beam (fewer than beam_min_fraction of the BPMs read), a shot
        that repeats the one before at every BPM (the same pulse read again), and, per BPM, readings more than
        10 robust widths (1.4826 x median absolute deviation) from the median (beam jumps). The definition
        (RMS) is unchanged; the jumps would otherwise add tens of um to it.
        """
        settings = settings or BoundsSettings()
        x, y = np.asarray(x, float), np.asarray(y, float)
        keep = beam_per_shot(x, y, settings.beam_min_fraction)
        repeat = np.zeros(len(x), dtype=bool)
        repeat[1:] = np.all((x[1:] == x[:-1]) & (y[1:] == y[:-1]), axis=1)
        keep &= ~repeat
        sx, sy, used, excluded = {}, {}, {}, {}
        for j, name in enumerate(names):
            counts = []
            for values, out in ((x[keep, j], sx), (y[keep, j], sy)):
                values = values[np.isfinite(values) & (values != 0.0)]
                if values.size >= 3:
                    median = np.median(values)
                    width = 1.4826 * np.median(np.abs(values - median))
                    if width > 0:
                        values = values[np.abs(values - median) <= 10.0 * width]
                if values.size >= 3:
                    out[str(name)] = float(np.std(values, ddof=1))
                counts.append((values.size, len(x) - values.size))
            used[str(name)] = (counts[0][0], counts[1][0])
            excluded[str(name)] = (counts[0][1], counts[1][1])
        return cls(sx, sy, source=source, taken_at=taken_at, shots_used=used, shots_excluded=excluded)

    def to_csv(self, path, bpm_unit="mm"):
        """Write the table in the um columns of bpm-noise/bpm-1450-1500.csv (raw only), plus excluded shots."""
        factor = UNIT_PER_UM[bpm_unit]
        names = list(dict.fromkeys(list(self.sigma_x) + list(self.sigma_y) + list(self.shots_used)))
        with open(path, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["BPM", "raw_um_X", "raw_um_Y", "status_X", "status_Y", "N_X", "N_Y",
                             "excluded_X", "excluded_Y"])
            for name in names:
                cells = [name]
                for table in (self.sigma_x, self.sigma_y):
                    cells.append(f"{table[name] / factor:.6g}" if name in table else "")
                for table in (self.sigma_x, self.sigma_y):
                    cells.append("ok" if name in table else "no_valid_data")
                used = self.shots_used.get(name, ("", ""))
                excluded = self.shots_excluded.get(name, ("", ""))
                writer.writerow(cells + list(used) + list(excluded))

    def summary(self, names, bpm_unit="mm"):
        factor = UNIT_PER_UM[bpm_unit]
        parts = []
        for name in names:
            sx, sy = self.sigma_x.get(str(name)), self.sigma_y.get(str(name))
            text = "/".join("-" if v is None else f"{v / factor:.1f}" for v in (sx, sy))
            parts.append(f"{name} {text}")
        return "sigma x/y [um]: " + ", ".join(parts)


def _time_from_name(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    digits = "".join(ch for ch in stem if ch.isdigit())
    return digits[-14:] if len(digits) >= 12 else ""


def newest_noise_table(folder):
    """Newest bpm_noise_*.csv in a SysID folder (written by an earlier START), or None."""
    try:
        names = sorted(n for n in os.listdir(folder) if n.startswith(NOISE_TABLE_PREFIX) and n.endswith(".csv"))
    except OSError:
        return None
    return os.path.join(folder, names[-1]) if names else None


def noise_file_names(folder, when=None):
    stamp = (when or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return (os.path.join(folder, f"{NOISE_STATE_PREFIX}{stamp}.pkl"),
            os.path.join(folder, f"{NOISE_TABLE_PREFIX}{stamp}.csv"))


def shots_csv_name(state_file):
    """NOISE_<stamp>.pkl -> NOISE_<stamp>_shots.csv (the raw shots of the noise measurement)."""
    return os.path.splitext(state_file)[0] + "_shots.csv"


def write_shots_csv(path, names, x, y, bpm_unit="mm", taken_at="", icts=None):
    """Raw shots in the layout of the BPM export ATF2_BPM_<date>_<from>-<to>.xlsx: one row per shot, columns
    "<BPM> X (um)" and "<BPM> Y (um)" next to each other (empty = no reading), so that the sigma can be
    computed again in any way later (corrector-mover-bba-notes/bpm-noise/read_bpm_xlsx.py reads the same
    columns). The first columns are the shot number and the time the measurement started; the charge monitors
    read with the state (one read for all the shots) are in the last columns of the first row."""
    factor = UNIT_PER_UM[bpm_unit]
    x, y = np.atleast_2d(np.asarray(x, float)), np.atleast_2d(np.asarray(y, float))
    ict_names = [str(n) for n in (icts or {}).get("names", [])]
    header = ["shot", "measurement start"]
    for name in names:
        header += [f"{name} X (um)", f"{name} Y (um)"]
    header += [f"{n} (one read)" for n in ict_names]

    def cell(value):
        return f"{value / factor:.6g}" if np.isfinite(value) else ""

    with open(path, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        for k in range(x.shape[0]):
            row = [k + 1, taken_at if k == 0 else ""]
            for j in range(len(names)):
                row += [cell(x[k, j]), cell(y[k, j])]
            if k == 0 and ict_names:
                row += [f"{ict_value(icts, n):.6g}" for n in ict_names]
            writer.writerow(row)


def read_shots_csv(path, bpm_unit="mm"):
    """(names, x, y) in the BPM unit from a file of write_shots_csv (NaN = no reading)."""
    factor = UNIT_PER_UM[bpm_unit]
    with open(path, newline="") as file:
        rows = list(csv.reader(file))
    header = rows[0]
    names, columns = [], []
    for i, title in enumerate(header):
        if title.endswith(" X (um)") and i + 1 < len(header) and header[i + 1] == title[:-7] + " Y (um)":
            names.append(title[:-7])
            columns.append(i)

    def number(text):
        try:
            return float(text) * factor
        except ValueError:
            return np.nan

    x = np.array([[number(r[i]) if i < len(r) else np.nan for i in columns] for r in rows[1:]])
    y = np.array([[number(r[i + 1]) if i + 1 < len(r) else np.nan for i in columns] for r in rows[1:]])
    return names, x, y


# --- where the BPMs are with respect to the actuator ----------------------------------------------
def bpm_sides(actuator, bpm_names, sequence, mover=False):
    """(upstream, downstream, own) boolean masks over bpm_names.

    The actuator is found in the sequence by its name, NAME_1 (a split quadrupole of RF-Track) or MNAME (the
    BPM on a quadrupole). own marks the BPM mounted on a mover's quadrupole (MQM15FF for QM15FF); it is
    neither upstream nor downstream. If the actuator is not in the sequence, every BPM counts as downstream.
    """
    names = [str(n) for n in bpm_names]
    n = len(names)
    own = np.array([mover and name.upper() == f"M{actuator}".upper() for name in names], dtype=bool)
    sequence = [str(s) for s in (sequence or [])]
    index = {name: i for i, name in enumerate(sequence)}
    position = next((index[c] for c in (actuator, f"{actuator}_1", f"M{actuator}") if c in index), None)
    if position is None:
        return np.zeros(n, bool), ~own, own
    where = np.array([index.get(name, -1) for name in names])
    known = where >= 0
    upstream = known & (where < position) & ~own
    downstream = ~upstream & ~own  # BPMs missing from the sequence count as downstream (safe for the lower bound)
    return upstream, downstream, own


# --- shots ----------------------------------------------------------------------------------------
def state_shots(state, names):
    """Shots of one state as arrays (shots x BPMs) in the order of names; NaN where a BPM was not recorded."""
    bpms = state.get_bpms(list(names))
    order = {str(name): i for i, name in enumerate(bpms["names"])}
    x_raw, y_raw = np.atleast_2d(np.asarray(bpms["x"], float)), np.atleast_2d(np.asarray(bpms["y"], float))
    x = np.full((x_raw.shape[0], len(names)), np.nan)
    y = np.full_like(x, np.nan)
    for j, name in enumerate(names):
        i = order.get(str(name))
        if i is not None:
            x[:, j], y[:, j] = x_raw[:, i], y_raw[:, i]
    return x, y


def state_orbit(state, names):
    """Mean orbit of one state (State.get_orbit, the same average the response matrix uses), in names order."""
    orbit = state.get_orbit(list(names))
    order = {str(name): i for i, name in enumerate(orbit["names"])}
    out = {}
    for plane in ("x", "y"):
        values = np.asarray(orbit[plane], float)
        out[plane] = np.array([values[order[str(n)]] if str(n) in order else np.nan for n in names])
    out["nshots"] = int(orbit.get("nshots", 1) or 1)
    return out


def difference_error(plus, minus):
    """Error bar of dO = (O+ - O-) / 2 at each BPM (2026-12-11): sqrt(s+^2 / N+ + s-^2 / N-) / 2.

    plus / minus: State.get_orbit of the two states; s = stdx / stdy, the spread of the shots of the state at each
    BPM; N = nshots, the shots read in the state. Before, the windows divided by the square root of the number of
    BPMs (the size of stdx) and left out the 1/2. N counts every shot read, also those get_orbit left out (no beam,
    outliers), so with left-out shots the bar is a little small. Only the plot uses it, not S/N or R.
    """
    bars = []
    for spread in ("stdx", "stdy"):
        variance = 0.0
        for orbit in (plus, minus):
            n = max(1, int(orbit.get("nshots", 1) or 1))
            variance = variance + np.square(np.asarray(orbit[spread], float)) / n
        bars.append(np.sqrt(variance) / 2.0)
    return bars[0], bars[1]


def beam_per_shot(x, y, min_fraction):
    """True for each shot in which at least min_fraction of the BPMs read (finite and not both 0)."""
    x, y = np.atleast_2d(x), np.atleast_2d(y)
    reads = np.isfinite(x) & np.isfinite(y) & ~((x == 0.0) & (y == 0.0))
    return reads.mean(axis=1) >= min_fraction


def beam_check(x, y, settings, sigma_x=None, sigma_y=None):
    """(ok, reason) for the shots of one state: beam in at least half of the shots, not frozen, and (with
    sigma) the readings do not jump around from shot to shot."""
    x, y = np.atleast_2d(x), np.atleast_2d(y)
    has_beam = beam_per_shot(x, y, settings.beam_min_fraction)
    if has_beam.mean() < 0.5:
        return False, f"no beam in {int(np.sum(~has_beam))} of {len(has_beam)} shots"
    if settings.check_frozen and len(x) >= 3:
        same = np.all(np.isclose(x, x[0], rtol=0, atol=0, equal_nan=True)
                      & np.isclose(y, y[0], rtol=0, atol=0, equal_nan=True))
        if same:
            return False, f"all {len(x)} shots are the same reading (no new pulse)"
    if sigma_x is not None and sigma_y is not None:
        return scatter_check(x, y, sigma_x, sigma_y, settings)
    return True, ""


def ict_value(icts, name):
    """Reading of the charge monitor `name` in an icts dict ({"names": [...], "charge": [...]}), NaN if absent."""
    if not icts:
        return float("nan")
    names = [str(n) for n in icts.get("names", [])]
    if name not in names:
        return float("nan")
    try:
        value = float(np.ravel(np.asarray(icts.get("charge"), dtype=object))[names.index(name)])
    except (TypeError, ValueError, IndexError):
        return float("nan")
    return value


def ict_check(icts, settings):
    """(ok, reason) from one charge monitor: not ok when it reads below ict_min or gives no number.

    One read can drop for a moment with the beam there (11/19 18:06 the DR ICT read -0.003 while the BPMs read
    the beam): the caller takes the pair again (beam_retakes, 1 s apart) before pausing, as advised for the
    discharges upstream."""
    if not settings.ict_check:
        return True, ""
    value = ict_value(icts, settings.ict_name)
    if not math.isfinite(value):
        return False, f"ICT {settings.ict_name} gave no value"
    if value < settings.ict_min:
        return False, f"ICT {settings.ict_name} reads {value:.3g} (below {settings.ict_min:g})"
    return True, ""


def shot_scatter(x, y, sigma_x, sigma_y, skip=0):
    """For each successive pair of shots (from shot `skip` on): the median over the BPMs (x and y) of
    |shot k+1 - shot k| / (sqrt(2) sigma). About 0.7 with beam and noise only; large when the readings jump
    around from shot to shot (no beam). A single beam jump makes one pair large, not most of them."""
    x, y = np.atleast_2d(np.asarray(x, float)), np.atleast_2d(np.asarray(y, float))
    sx, sy = np.asarray(sigma_x, float), np.asarray(sigma_y, float)
    out = []
    for k in range(max(int(skip), 0), x.shape[0] - 1):
        ratios = []
        for values, sigma in ((x, sx), (y, sy)):
            use = np.isfinite(sigma) & (sigma > 0) & np.isfinite(values[k]) & np.isfinite(values[k + 1])
            ratios.append(np.abs(values[k + 1, use] - values[k, use]) / (math.sqrt(2.0) * sigma[use]))
        ratios = np.concatenate(ratios)
        if ratios.size:
            out.append(float(np.median(ratios)))
    return np.array(out)


def scatter_check(x, y, sigma_x, sigma_y, settings, skip=None):
    """(ok, reason): not ok when the readings jump around from shot to shot in most successive pairs."""
    ratios = shot_scatter(x, y, sigma_x, sigma_y, settings.skip_first_shots if skip is None else skip)
    if ratios.size == 0:
        return True, ""
    wild = ratios > settings.beam_scatter_max
    if wild.mean() >= settings.beam_scatter_pairs:
        return False, (f"readings jump around from shot to shot: {int(wild.sum())} of {ratios.size} shot pairs above "
                       f"{settings.beam_scatter_max:g} x the noise (the 'No beam: shot-to-shot' limit; median "
                       f"{np.median(ratios):.1f}, about 0.7 with beam): no beam or unstable beam")
    return True, ""


def probe_beam_check(x, y, sigma_x, sigma_y, base_x, base_y, upstream, settings):
    """(ok, reason) for the probe shots (shots x BPMs) right after a setting.

    1. the last shot has beam (finite, not 0 readings);
    2. with 3 or more shots, the last two (both after the change; the first may still be the old pulse) do not
       jump around (scatter_check on that pair);
    3. with a baseline and enough upstream BPMs, the upstream BPMs of the last shot (they do not move with the
       actuator) are not far from the baseline: median |reading - baseline| / sigma <= beam_scatter_max.
    """
    if not settings.jump_and_beam_checks:
        return True, ""
    s = settings
    x, y = np.atleast_2d(np.asarray(x, float)), np.atleast_2d(np.asarray(y, float))
    if not beam_per_shot(x[-1:], y[-1:], s.beam_min_fraction)[0]:
        return False, "no beam on the probe"
    if x.shape[0] >= 3:
        ok, reason = scatter_check(x[-2:], y[-2:], sigma_x, sigma_y, s, skip=0)
        if not ok:
            return False, "probe: " + reason
    if base_x is not None and upstream is not None and np.sum(upstream) >= s.min_upstream_bpms:
        up = np.asarray(upstream, bool)
        ratios = []
        for values, base, sigma in ((x[-1], base_x, sigma_x), (y[-1], base_y, sigma_y)):
            values, base, sigma = (np.asarray(v, float)[up] for v in (values, base, sigma))
            use = np.isfinite(values) & np.isfinite(base) & np.isfinite(sigma) & (sigma > 0)
            ratios.append(np.abs(values[use] - base[use]) / sigma[use])
        ratios = np.concatenate(ratios)
        if ratios.size >= s.min_upstream_bpms and np.median(ratios) > s.beam_scatter_max:
            return False, (f"probe: upstream BPMs {np.median(ratios):.1f} sigma from the orbit before "
                           f"(they do not move with the actuator): no beam or unstable beam")
    return True, ""


def noise_check(table, names, settings):
    """(ok, reason) for a noise table measured at START: the median sigma must be below noise_max."""
    if not settings.jump_and_beam_checks:
        return True, ""
    for plane in "xy":
        values = table.sigma(names, plane)
        values = values[np.isfinite(values)]
        if values.size and np.median(values) > settings.noise_max:
            return False, (f"median sigma in {plane} is {np.median(values):.3g} > {settings.noise_max:g} "
                           f"(BPM unit): no beam or unstable beam while the noise was measured")
    return True, ""


NOISE_FILE_RATIO = 3.0   # a BPM is "noisier than the file" when its spread now is above this x its file sigma


def noise_file_check(x, y, sigma_x, sigma_y, names, settings):
    """(ok, reason) for a sigma table read from a file, against shots taken now with nothing changed.

    Not ok when, in x or in y, at least jump_shot_fraction of the BPMs spread (1.4826 x the median absolute deviation,
    so that a jump among the shots does not count) more than NOISE_FILE_RATIO x their file sigma: then most shots would be taken for orbit jumps and every pair would be retried (as with the noise of
    another day, or of the real machine used in the simulation).
    """
    x, y = np.atleast_2d(np.asarray(x, float)), np.atleast_2d(np.asarray(y, float))
    if x.shape[0] < 3:
        return True, ""
    names = [str(n) for n in names]
    for plane, values, sigma in (("x", x, np.asarray(sigma_x, float)), ("y", y, np.asarray(sigma_y, float))):
        usable = np.isfinite(sigma) & (sigma > 0) & (np.sum(np.isfinite(values), axis=0) >= 3)
        if not np.any(usable):
            continue
        # robust spread (1.4826 x the median absolute deviation): one jump among the shots does not change it
        v = values[:, usable]
        spread = 1.4826 * np.nanmedian(np.abs(v - np.nanmedian(v, axis=0)), axis=0)
        ratio = spread / sigma[usable]
        noisy = ratio > NOISE_FILE_RATIO
        if noisy.mean() >= settings.jump_shot_fraction:
            worst = sorted(zip(ratio[noisy], np.asarray(names)[usable][noisy]), reverse=True)[:5]
            listed = ", ".join(f"{name} {r:.0f}x" for r, name in worst)
            return False, (f"the noise file does not match the BPMs now: in {plane}, {int(noisy.sum())} of "
                           f"{int(usable.sum())} BPMs spread more than {NOISE_FILE_RATIO:g} x their file sigma "
                           f"({listed}). The beam may be off or unstable now: wait for it and start again (a sigma table "
                           f"of another day does not fit either; measure the noise at START in a new folder)")
    return True, ""


def jump_shots(x, y, sigma_x, sigma_y, settings):
    """Indices of shots whose orbit is far from the rest of their state at many BPMs (a beam jump).

    A shot is a jump when, in x or in y, at least jump_shot_fraction of the BPMs with a sigma read more than
    jump_shot_sigma sigma away from the state median. The first skip_first_shots shots are not judged.
    """
    flagged = []
    for values, sigma in ((np.atleast_2d(x), sigma_x), (np.atleast_2d(y), sigma_y)):
        usable = np.isfinite(sigma) & (sigma > 0)
        if not np.any(usable) or values.shape[0] < 3:
            continue
        median = np.nanmedian(values[:, usable], axis=0)
        off = np.abs(values[:, usable] - median) / sigma[usable] > settings.jump_shot_sigma
        share = off.mean(axis=1)
        for shot in np.nonzero(share >= settings.jump_shot_fraction)[0]:
            if shot >= settings.skip_first_shots:
                flagged.append(int(shot))
    return sorted(set(flagged))


def first_shot_lag(x_plus, y_plus, sigma_x, sigma_y, settings):
    """True when the first shot of a state is far from the rest (the old orbit read before the new pulse)."""
    if settings.skip_first_shots <= 0:
        return False
    for values, sigma in ((np.atleast_2d(x_plus), sigma_x), (np.atleast_2d(y_plus), sigma_y)):
        usable = np.isfinite(sigma) & (sigma > 0)
        if values.shape[0] < 3 or not np.any(usable):
            continue
        rest = np.nanmedian(values[1:, usable], axis=0)
        if np.mean(np.abs(values[0, usable] - rest) / sigma[usable] > settings.jump_shot_sigma) >= settings.jump_shot_fraction:
            return True
    return False


# --- one +/- pair -----------------------------------------------------------------------------------
def response_planes(kind, axis=None, corrector_plane=None):
    """Plane(s) in which the lower bound is counted: the corrector's own plane, the mover's moved plane."""
    if kind == "mover":
        return (axis,)
    return (corrector_plane,)


def hardware_room(setting_before, limit, cap=0.0):
    """Largest amplitude whose + and - settings both stay inside |setting| <= limit (and below cap if > 0)."""
    room = math.inf
    if limit and limit > 0:
        room = limit - abs(float(setting_before))
    if cap and cap > 0:
        room = min(room, cap)
    return room


def on_grid(value, step):
    """value on the grid of a supply that is set in steps of step (0: unchanged); "+0.0" so that no "-0" is shown."""
    if not step or step <= 0:
        return float(value)
    return float(round(float(value) / step) * step) + 0.0


def quantize_amplitude(amplitude, step, room):
    """Amplitude a supply set in steps of step can give (2026-12-11; ATF2 correctors in A read back in 1 mA steps):
    the nearest multiple of step, at least one step, and not above room (rounded down then). 0 when the room is
    below one step. step 0: the amplitude unchanged."""
    if not step or step <= 0:
        return float(amplitude)
    q = max(step, on_grid(amplitude, step))
    if q > room + 1e-12:
        q = math.floor(room / step + 1e-9) * step
    return float(max(q, 0.0)) + 0.0


def evaluate_pair(*, names, plus, minus, sigma_x, sigma_y, upstream, downstream, own, planes, amplitude,
                  hw_room, settings, outside_before=None, shots=None, last_attempt=False):
    """Judge one +/- pair. Returns a dict with the decision, the numbers behind it and the next amplitude.

    plus / minus: {"x": mean orbit, "y": mean orbit, "nshots": n} in names order (state_orbit).
    shots: optional {"+": (x, y), "-": (x, y)} raw shots for the jump and beam checks.
    outside_before: names of BPMs whose reading was already beyond the limit before this actuator was moved;
        they are left out of the limit (and listed).
    last_attempt: no attempt is left after this pair ("change" with keep_at_limit keeps it instead of a retry).
    """
    names = [str(n) for n in names]
    s = settings
    sigma = {"x": np.asarray(sigma_x, float), "y": np.asarray(sigma_y, float)}
    d_o = {p: (np.asarray(plus[p], float) - np.asarray(minus[p], float)) / 2.0 for p in "xy"}
    o0 = {p: (np.asarray(plus[p], float) + np.asarray(minus[p], float)) / 2.0 for p in "xy"}
    reading = {p: np.fmax(np.abs(np.asarray(plus[p], float)), np.abs(np.asarray(minus[p], float))) for p in "xy"}
    on_change = s.limit_on == LIMIT_CHANGE
    # what the limit is checked on: the reading itself, or the change |O+/- - O0| = |dO| (2026-12-10 evening)
    limited = {p: np.abs(d_o[p]) for p in "xy"} if on_change else reading
    with np.errstate(divide="ignore", invalid="ignore"):
        snr = {p: np.abs(d_o[p]) / sigma[p] for p in "xy"}
    out = {"amplitude": float(amplitude), "snr_min": float(s.snr_min), "fraction_min": float(s.fraction_min),
           "planes": list(planes), "names": names,
           "snr": {p: snr[p] for p in "xy"}, "d_o": d_o, "reading": reading, "sigma": sigma,
           "upstream": np.asarray(upstream, bool), "downstream": np.asarray(downstream, bool),
           "own": np.asarray(own, bool), "reading_limit": float(s.reading_limit), "limit_on": s.limit_on}

    # beam: checked by the caller before saving; repeated here for pairs read back from files
    if shots is not None and s.jump_and_beam_checks:
        for sign in "+-":
            ok, reason = beam_check(*shots[sign], s, sigma["x"], sigma["y"])
            if not ok:
                out.update(decision=RETRY_BEAM, reason=f"'{sign}' state: {reason}", next_amplitude=float(amplitude))
                return _finish(out)

    # upper bound: readings while moved, and the largest amplitude that keeps them inside
    outside = set() if on_change else set(outside_before or ())
    for p in "xy":
        for i, name in enumerate(names):
            if not on_change and np.isfinite(o0[p][i]) and abs(o0[p][i]) >= s.reading_limit:
                outside.add(f"{name}:{p}")
    # g_i: change per unit amplitude. Where the change is not above its own noise (2 x the noise of dO from
    # sigma and the shots), the noise would make g look large and stop the raise for nothing; there the
    # significant part only is used. The probe before each recording catches a reading that still goes over.
    n_plus, n_minus = int(plus.get("nshots", 1) or 1), int(minus.get("nshots", 1) or 1)
    d_noise = {p: sigma[p] * math.sqrt(1.0 / n_plus + 1.0 / n_minus) / 2.0 for p in "xy"}
    a_up, limiting, over = math.inf, None, []
    for p in "xy":
        for i, name in enumerate(names):
            label = f"{name}:{p}"
            if label in outside or not np.isfinite(limited[p][i]):
                continue
            if limited[p][i] > s.reading_limit:
                over.append((label, float(limited[p][i])))
            change = abs(d_o[p][i])
            if np.isfinite(d_noise[p][i]):
                change = max(change - 2.0 * d_noise[p][i], 0.0)
            gain = change / amplitude if amplitude > 0 else np.nan
            room = s.reading_limit if on_change else s.reading_limit - abs(o0[p][i])
            if np.isfinite(gain) and gain > 0 and room > 0 and room / gain < a_up:
                a_up, limiting = room / gain, label
    a_up *= s.margin
    a_cap = min(a_up, hw_room)
    cap_by = "reading" if a_up <= hw_room else "hardware"
    out.update(a_up=a_up, a_hw=hw_room, a_cap=a_cap, cap_by=cap_by, limiting_bpm=limiting if cap_by == "reading" else None,
               outside_before=sorted(outside), over_limit=over,
               max_reading=_max_reading(names, reading))

    # jump: upstream BPMs should not move; no shot far from the rest of its state
    up_values = np.concatenate([snr[p][np.asarray(upstream, bool)] for p in "xy"])
    up_values = up_values[np.isfinite(up_values)]
    out["upstream_median_snr"] = float(np.median(up_values)) if up_values.size else None
    out["upstream_bpms"] = int(up_values.size)
    jump_reason = ""
    if (s.jump_and_beam_checks and up_values.size >= s.min_upstream_bpms
            and np.median(up_values) > s.jump_upstream_median):
        jump_reason = f"upstream median S/N {np.median(up_values):.2f} > {s.jump_upstream_median:g}"
    if shots is not None and s.jump_and_beam_checks:
        jumped = {sign: jump_shots(*shots[sign], sigma["x"], sigma["y"], s) for sign in "+-"}
        out["jump_shots"] = jumped
        if jumped["+"] or jumped["-"]:
            text = ", ".join(f"'{sign}' shots {v}" for sign, v in jumped.items() if v)
            jump_reason = (jump_reason + "; " if jump_reason else "") + f"orbit jump in {text}"
        out["first_shot_lag"] = bool(first_shot_lag(*shots["+"], sigma["x"], sigma["y"], s)
                                     or first_shot_lag(*shots["-"], sigma["x"], sigma["y"], s))

    # lower bound in the plane(s) the actuator moves, over the downstream BPMs (not the mover's own BPM)
    counted, changes = [], []
    for p in planes:
        down = np.asarray(downstream, bool)
        values = snr[p][down]
        usable = np.isfinite(values)
        counted.append(values[usable])
        changes += [(abs(float(d)), f"{name}:{p}") for d, name, ok in
                    zip(d_o[p][down], np.asarray(names)[down], usable) if ok]
    counted = np.concatenate(counted) if counted else np.array([])
    n_down = int(counted.size)
    n_ok = int(np.sum(counted >= s.snr_min))
    biggest = max(changes) if changes else (None, None)
    change_mode = s.criterion == CRITERION_CHANGE
    out.update(n_downstream=n_down, n_ok=n_ok, fraction=(n_ok / n_down) if n_down else None,
               median_snr=float(np.median(counted)) if n_down else None, criterion=s.criterion,
               change_min=float(s.change_min), max_change=biggest[0], max_change_at=biggest[1])

    if over:
        worst = max(over, key=lambda item: item[1])
        verb = "changed" if on_change else "read"
        out.update(decision=RETRY_LIMIT, reason=f"{worst[0]} {verb} {worst[1]:.3g} > {s.reading_limit:g}",
                   next_amplitude=float(min(a_cap, amplitude * s.margin)))
        return _finish(out)
    if jump_reason:
        out.update(decision=RETRY_JUMP, reason=jump_reason, next_amplitude=float(amplitude))
        return _finish(out)
    if n_down == 0:
        out.update(decision=SKIP_NO_DOWNSTREAM, reason="no downstream BPM with a noise value in the moved plane",
                   next_amplitude=float(amplitude))
        return _finish(out)
    if change_mode:
        status = f"max |dO| {biggest[0]:.3g} at {biggest[1]}"
        if biggest[0] >= s.change_min - 1e-12:
            out.update(decision=ACCEPT, reason=f"{status} >= {s.change_min:g}", next_amplitude=float(amplitude))
            return _finish(out)
        # below the target: the change grows in proportion to the amplitude
        a_need = amplitude * s.change_min / biggest[0] if biggest[0] > 0 else math.inf
        safety, max_raise = s.change_safety, s.change_max_raise
        status += f" < {s.change_min:g}"
    else:
        status = f"{n_ok}/{n_down} at S/N >= {s.snr_min:g}"
        if n_ok >= s.fraction_min * n_down - 1e-9:
            out.update(decision=ACCEPT, reason=f"{n_ok}/{n_down} downstream at S/N >= {s.snr_min:g}",
                       next_amplitude=float(amplitude))
            return _finish(out)
        # below the lower bound: how far must it go up? S/N grows in proportion to the amplitude.
        k = max(1, math.ceil(s.fraction_min * n_down - 1e-9))
        s_k = float(np.sort(counted)[::-1][k - 1])  # the k-th largest S/N must reach snr_min
        a_need = amplitude * s.snr_min / s_k if s_k > 0 else math.inf
        safety, max_raise = s.raise_safety, s.max_raise
    out["a_need"] = a_need
    bound = (("change limit" if on_change else "reading limit") + (f" at {limiting}" if limiting else "")
             if cap_by == "reading" else "hardware limit")
    keep = change_mode and s.keep_at_limit
    if a_need > a_cap:
        if keep and amplitude < 0.9 * a_cap and not last_attempt:
            a_next = min(a_cap, amplitude * max_raise)
            out.update(decision=RETRY_LOW, reason=f"{status}; needs about {a_need:.4g}, {bound} allows {a_cap:.4g}: "
                                                  f"next {a_next:.4g}, to be kept at the limit", next_amplitude=float(a_next))
            return _finish(out)
        if keep:
            out.update(decision=ACCEPT_AT_LIMIT, reason=f"{status}; needs about {a_need:.4g}, {bound} allows "
                                                        f"{a_cap:.4g}: kept at the limit", next_amplitude=float(amplitude))
            return _finish(out)
        decision = SKIP_READING if cap_by == "reading" else SKIP_HARDWARE
        out.update(decision=decision, reason=f"{status}; needs about {a_need:.4g}, {bound} allows {a_cap:.4g}",
                   next_amplitude=float(amplitude))
        return _finish(out)
    a_next = min(a_need * safety, amplitude * max_raise, a_cap)
    if a_next <= amplitude * 1.02:
        if keep:
            out.update(decision=ACCEPT_AT_LIMIT, reason=f"{status}; {bound} does not allow more: kept at the limit",
                       next_amplitude=float(amplitude))
            return _finish(out)
        decision = SKIP_READING if cap_by == "reading" else SKIP_HARDWARE
        out.update(decision=decision, reason=f"{status}; {bound} does not allow more", next_amplitude=float(amplitude))
        return _finish(out)
    if keep and last_attempt:
        out.update(decision=ACCEPT_AT_LIMIT, reason=f"{status}; last attempt: kept", next_amplitude=float(amplitude))
        return _finish(out)
    out.update(decision=RETRY_LOW, reason=f"{status}; next {a_next:.4g} (needs about {a_need:.4g})",
               next_amplitude=float(a_next))
    return _finish(out)


def _max_reading(names, reading):
    best = (None, 0.0)
    for p in "xy":
        values = reading[p]
        if np.any(np.isfinite(values)):
            i = int(np.nanargmax(values))
            if values[i] > best[1]:
                best = (f"{names[i]}:{p}", float(values[i]))
    return {"at": best[0], "value": best[1]}


def is_accepted(decision):
    """True for the decisions whose pair stays in the data folder (ACCEPT, ACCEPT_AT_LIMIT)."""
    return decision in (ACCEPT, ACCEPT_AT_LIMIT)


def _finish(out):
    out["accepted"] = is_accepted(out["decision"])
    out["retry"] = out["decision"].startswith("retry")
    out["skipped"] = out["decision"].startswith("skipped")
    return out


def probe_check(names, reading_x, reading_y, o0_x, o0_y, amplitude, settings):
    """Check one fresh shot right after setting the actuator, before recording.

    Returns (ok, reason, safe_amplitude). safe_amplitude is the amplitude that would keep the worst BPM at margin x
    its room. limit_on LIMIT_READING: |reading| <= limit, and a BPM counts only if it was inside the limit before
    (|O0| < limit). LIMIT_CHANGE: |reading - O0| <= limit at every BPM (2026-12-10 evening).
    """
    s = settings
    on_change = s.limit_on == LIMIT_CHANGE
    worst, safe = None, math.inf
    for plane, values, base in (("x", reading_x, o0_x), ("y", reading_y, o0_y)):
        values, base = np.asarray(values, float), np.asarray(base, float)
        for i, name in enumerate(names):
            if not (np.isfinite(values[i]) and np.isfinite(base[i])):
                continue
            if not on_change and abs(base[i]) >= s.reading_limit:
                continue
            change = abs(values[i] - base[i])
            checked = change if on_change else abs(values[i])
            if checked > s.reading_limit:
                room = s.reading_limit if on_change else s.reading_limit - abs(base[i])
                if change > 0:
                    safe = min(safe, s.margin * amplitude * room / change)
                if worst is None or checked > worst[1]:
                    worst = (f"{name}:{plane}", checked)
    if worst is None:
        return True, "", amplitude
    verb = "changed" if on_change else "read"
    return False, f"{worst[0]} {verb} {worst[1]:.3g} > {s.reading_limit:g} on the probe", safe


# --- first amplitude from a reference SysID ----------------------------------------------------------
@dataclass
class ReferenceResponse:
    """Orbit change per unit amplitude of each actuator, from the +/- pairs of an earlier SysID folder.

    gains[label] = {"x": array, "y": array (names order, orbit unit per actuator unit), "amplitude": A,
    "nshots": (n+, n-), "file": the + file}. label is "ZH1X" or "QF9AFF:x".
    """
    gains: dict
    names: list
    source: str
    unit: str = ""

    def get(self, label):
        return self.gains.get(label)

    @classmethod
    def from_folder(cls, folder, names, actuators, movers=(), load_state=None):
        """Read the pairs in the folder (not rejected_pairs/); the latest iteration with both halves is used.
        The amplitude is half the difference of the settings recorded in the two states (bdes for a corrector,
        xdes / ydes for a mover), so the folder needs no record file."""
        import re
        if load_state is None:
            from machine_interfaces.Backend.State import State
            load_state = lambda path: State(filename=path)  # noqa: E731
        names = [str(n) for n in names]
        files = set(os.listdir(folder))
        unit = ""
        record = os.path.join(folder, "sysid_settings.json")
        if os.path.isfile(record):
            try:
                import json
                with open(record) as handle:
                    unit = str((json.load(handle).get("settings") or {}).get("corrector_unit") or "")
            except Exception:
                unit = ""
        movers = set(str(m) for m in movers)
        gains = {}
        for name in (str(a) for a in actuators):
            for axis in (("x", "y") if name in movers else (None,)):
                stem = f"DATA_{re.escape(name)}_" + (f"{axis}_" if axis else "")
                pattern = re.compile("^" + stem + r"([pm])(\d{4})\.pkl$")
                found = {}
                for f in files:
                    match = pattern.match(f)
                    if match:
                        found.setdefault(int(match.group(2)), {})[match.group(1)] = os.path.join(folder, f)
                complete = sorted(it for it, pair in found.items() if len(pair) == 2)
                if not complete:
                    continue
                pair = found[complete[-1]]
                try:
                    plus, minus = load_state(pair["p"]), load_state(pair["m"])
                    if axis is None:
                        setting = [float(np.asarray(st.get_correctors([name])["bdes"], float).ravel()[0])
                                   for st in (plus, minus)]
                    else:
                        setting = [float(np.asarray(st.get_quadrupoles([name])[f"{axis}des"], float).ravel()[0])
                                   for st in (plus, minus)]
                    amplitude = (setting[0] - setting[1]) / 2.0
                    if not np.isfinite(amplitude) or amplitude == 0.0:
                        continue
                    op, om = state_orbit(plus, names), state_orbit(minus, names)
                except Exception:
                    continue
                label = f"{name}:{axis}" if axis else name
                gains[label] = {p: (op[p] - om[p]) / 2.0 / amplitude for p in "xy"}
                gains[label].update(amplitude=abs(amplitude), nshots=(op["nshots"], om["nshots"]), file=pair["p"])
        return cls(gains, names, source=os.path.abspath(folder), unit=unit)


def start_amplitude(gain, *, sigma_x, sigma_y, base_x, base_y, downstream, planes, hw_room, settings):
    """First amplitude of an actuator from its reference response (ReferenceResponse.get) and today's noise
    and orbit. Returns a dict; "amplitude" is None when the reference does not show the response.

    g_i: the reference change per unit amplitude with its noise taken off (as in evaluate_pair:
         |dO_i| - 2 delta_i, delta_i from today's sigma and the shots of the reference states).
    lower: over the downstream BPMs in the judged plane(s), the k-th largest g_i / sigma_i (k = fraction_min of
           them) must reach snr_min x raise_safety:   A_low = snr_min x raise_safety / (g / sigma)_(k)
           criterion "change": the largest g_i over the same BPMs must reach change_min x change_safety:
           A_low = change_min x change_safety / max g_i
    upper: A_up = margin x min_i (U - |O0_i|) / g_i over the BPMs inside the limit now (both planes);
           A_hw = hardware room.
    A = min(A_low, A_up, A_hw, start_max_factor x reference amplitude). If A_low is above the upper bounds,
    the first attempt is made at the upper bound and the measurement decides (it is a prediction).
    When the reference response is inside its noise at too many downstream BPMs (g_i = 0 there), A_low is
    taken with |dO_i| + 2 delta_i instead: the amplitude needed at least ("at_least" True).
    """
    s = settings
    a_ref = float(gain["amplitude"])
    n_plus, n_minus = gain.get("nshots", (1, 1))
    sigma = {"x": np.asarray(sigma_x, float), "y": np.asarray(sigma_y, float)}
    base = {"x": np.asarray(base_x, float), "y": np.asarray(base_y, float)}
    g, g_high = {}, {}
    for p in "xy":
        noise = sigma[p] * math.sqrt(1.0 / max(n_plus, 1) + 1.0 / max(n_minus, 1)) / 2.0 / a_ref
        raw = np.abs(np.asarray(gain[p], float))
        g[p] = np.where(np.isfinite(noise), np.fmax(raw - 2.0 * noise, 0.0), raw)
        g_high[p] = np.where(np.isfinite(noise), raw + 2.0 * noise, raw)
    down = np.asarray(downstream, bool)
    out = {"reference_amplitude": a_ref, "a_low": math.inf, "a_up": math.inf, "a_hw": float(hw_room),
           "limiting": None, "amplitude": None, "capped_by": None, "at_least": False}

    def kth(values):
        per_unit = np.concatenate([(values[p] / sigma[p])[down] for p in planes])
        per_unit = per_unit[np.isfinite(per_unit)]
        if per_unit.size == 0:
            return None
        k = max(1, math.ceil(s.fraction_min * per_unit.size - 1e-9))
        return float(np.sort(per_unit)[::-1][k - 1])

    def largest(values):
        # "change": the largest change per unit amplitude over the same BPMs (downstream, judged planes, with sigma)
        per_unit = np.concatenate([np.where(np.isfinite(sigma[p]), values[p], np.nan)[down] for p in planes])
        per_unit = per_unit[np.isfinite(per_unit)]
        return float(np.max(per_unit)) if per_unit.size else None

    change_mode = s.criterion == CRITERION_CHANGE
    pick = largest if change_mode else kth
    s_k = pick(g)
    if s_k is None:
        out["reason"] = "no downstream BPM with a noise value"
        return out
    if s_k <= 0:
        # the reference amplitude was too small to show the response: what it shows is an upper estimate
        s_k = pick(g_high)
        out["at_least"] = True
        if not s_k or s_k <= 0:
            out["reason"] = "the reference shows no response at the downstream BPMs"
            return out
    a_low = s.change_min * s.change_safety / s_k if change_mode else s.snr_min * s.raise_safety / s_k
    a_up, limiting = math.inf, None
    for p in "xy":
        for i in range(len(base[p])):
            on_change = s.limit_on == LIMIT_CHANGE
            if not np.isfinite(g[p][i]) or g[p][i] <= 0:
                continue
            if not on_change and (not np.isfinite(base[p][i]) or abs(base[p][i]) >= s.reading_limit):
                continue
            room = (s.reading_limit if on_change else s.reading_limit - abs(base[p][i])) / g[p][i]
            if room < a_up:
                a_up, limiting = room, (i, p)
    a_up *= s.margin
    candidates = {"lower bound": a_low, "reading": a_up, "hardware": float(hw_room),
                  "x factor": s.start_max_factor * a_ref}
    capped_by = min(candidates, key=candidates.get)
    out.update(a_low=a_low, a_up=a_up, limiting=limiting, amplitude=float(candidates[capped_by]), capped_by=capped_by,
               reachable=a_low <= min(a_up, float(hw_room)))
    return out


def append_bpm_table(path, result, *, label, iteration, attempt, unit, bpm_unit, plus, minus, before=None,
                     when=None):
    """Add the BPM readings of one judged pair to the table at path (written with its header when new).

    One row per BPM and plane: where the BPM is (upstream / downstream / own = the BPM on the mover), whether the
    plane is the one judged, the orbit before (the last orbit with nothing moved, when known), the mean + and -
    readings, dO = (O+ - O-) / 2, sigma and S/N = |dO| / sigma, with the decision of the pair. Readings in the
    BPM unit. Rows of pairs that were not used (moved to rejected_pairs/) are kept: the decision says so."""
    names = [str(n) for n in result["names"]]
    stamp = (when or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    new = not os.path.isfile(path)
    up, down, own = (np.asarray(result[k], bool) for k in ("upstream", "downstream", "own"))

    def number(value, digits=6):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return ""
        return f"{value:.{digits}g}" if np.isfinite(value) else ""

    with open(path, "a", newline="") as file:
        writer = csv.writer(file)
        if new:
            writer.writerow(["time", "actuator", "iteration", "attempt", "amplitude", "unit", "decision", "criterion",
                             "max |dO| [" + bpm_unit + "]", "max at", "BPM", "plane", "side", "judged",
                             f"before [{bpm_unit}]", f"plus [{bpm_unit}]", f"minus [{bpm_unit}]", f"dO [{bpm_unit}]",
                             f"sigma [{bpm_unit}]", "S/N"])
        for p in "xy":
            sigma = np.asarray(result["sigma"][p], float)
            for i, name in enumerate(names):
                side = "own" if own[i] else "upstream" if up[i] else "downstream" if down[i] else ""
                base = "" if before is None else number(np.asarray(before[p], float)[i])
                writer.writerow([stamp, label, iteration, attempt, number(result["amplitude"]), unit, result["decision"],
                                 result.get("criterion", ""), number(result.get("max_change")),
                                 result.get("max_change_at") or "", name, p, side, int(p in result["planes"]), base,
                                 number(np.asarray(plus[p], float)[i]), number(np.asarray(minus[p], float)[i]),
                                 number(result["d_o"][p][i]), number(sigma[i]), number(result["snr"][p][i], 4)])


def move_pair_out(folder, files, reason, tag):
    """Move the DATA files of a pair that is not used into folder/rejected_pairs/, with the reason in the name."""
    target = os.path.join(folder, REJECTED_FOLDER)
    os.makedirs(target, exist_ok=True)
    short = "".join(ch if ch.isalnum() else "_" for ch in reason.split(":")[-1].strip())[:24].strip("_") or "rejected"
    moved = []
    for path in files:
        if path and os.path.isfile(path):
            stem, ext = os.path.splitext(os.path.basename(path))
            new = os.path.join(target, f"{stem}_{tag}_{short}{ext}")
            n = 1
            while os.path.exists(new):
                new = os.path.join(target, f"{stem}_{tag}_{short}_{n}{ext}")
                n += 1
            shutil.move(path, new)
            moved.append(new)
    return moved


def record_view(result):
    """JSON-friendly summary of evaluate_pair for sysid_settings.json (per-BPM S/N kept for the moved planes)."""
    names = result["names"]
    per_bpm = {}
    for p in "xy":
        per_bpm[p] = {name: (None if not np.isfinite(v) else round(float(v), 3)) for name, v in zip(names, result["snr"][p])}
    keys = ("decision", "reason", "amplitude", "next_amplitude", "snr_min", "fraction_min", "planes", "n_ok",
            "n_downstream", "fraction", "median_snr", "upstream_median_snr", "upstream_bpms", "a_up", "a_hw",
            "a_cap", "cap_by", "limiting_bpm", "a_need", "max_reading", "over_limit", "outside_before",
            "jump_shots", "first_shot_lag", "reading_limit", "limit_on", "criterion", "change_min", "max_change", "max_change_at")
    view = {key: result.get(key) for key in keys if key in result}
    for key in ("a_up", "a_hw", "a_cap", "a_need"):
        if key in view and view[key] is not None and not np.isfinite(view[key]):
            view[key] = None
    view["snr_per_bpm"] = per_bpm
    view["upstream_bpms_names"] = [n for n, u in zip(names, result["upstream"]) if u]
    return view
