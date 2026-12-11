"""Jitter-subtracted readings for a SysID folder, for the response matrix (moves nothing).

The beam jitter moves every BPM together, shot by shot. BPMs upstream of an actuator see the same jitter but not
the actuator's kick, so a linear fit from those "reference" BPMs predicts the jitter at the other BPMs; the
prediction is subtracted from every shot.

Method (V4 of corrector-mover-bba-notes/analysis-1119-1120/scripts/js_v4.py and js_build.py, 2026-12; validated
there on the 11/19-20 data):
  - reference BPMs of an actuator = every live BPM of the snapshots (all recorded, not only bpms.txt) upstream of it;
    x and y of the references together, each scaled by its robust sigma; references with a robust sigma below
    1 um are dropped
  - fit (ridge lam * N) on the shot-to-shot deviations of every state of the folder, each state centred on its
    own mean, so the actuator's own signal never enters the fit; shots with a jump (> 0.5 mm on any live BPM)
    are left out of the fit. The noise measurement of the folder (NOISE_*.pkl, nothing changed) is added to the
    fit in blocks of 10 shots (--no-noise-shots to leave it out)
  - the reference BPMs themselves stay raw; an actuator with no live BPM upstream stays raw
  - a shot whose reference BPMs are more than 10 robust sigma from their median over this actuator's states
    (a beam jump or a glitch) cannot be predicted linearly: it is NaN in the subtracted copy

Output: <folder>_jitter_subtracted (or --out), with the same file names. Every DATA pkl keeps the raw shots in
"bpms" (so State() and the GUIs read it as before) and gets "bpms_jitter_subtracted" (same layout) and
"jitter_subtraction_info". The other files of the folder are copied. Load that folder in the correctors + movers
BBA and tick "R from jitter-subtracted readings" to build the response matrix from the subtracted readings.

Usage (from system-identification/):
    ../venv/bin/python jitter_subtract_sysid.py <SysID folder> [--out DIR] [--lam 0.1] [--no-noise-shots]
"""
import argparse
import glob
import gzip
import os
import pickle
import re
import shutil
import warnings
from datetime import datetime

import numpy as np

JUMP_MM = 0.5  # a shot with a deviation above this on any live BPM is left out of the fit
JUMP_Z = 10.0  # robust sigma: a reference BPM this far from its median makes the shot NaN in the subtracted copy
MIN_REF_SIGMA_MM = 1e-3  # references quieter than 1 um are dropped
FIELD = "bpms_jitter_subtracted"


def load(path):
    try:
        with gzip.open(path, "rb") as file:
            return pickle.load(file)
    except OSError:
        with open(path, "rb") as file:
            return pickle.load(file)


def save(data, path):
    with gzip.open(path, "wb") as file:
        pickle.dump(data, file)


def actuator_of(path):
    """DATA_<actuator>[_x|_y]_<p|m><iteration>.pkl -> actuator (a mover is one actuator for x and y)."""
    match = re.match(r"DATA_(.+)_[pm]\d{4}\.pkl$", os.path.basename(path))
    if not match:
        return None
    tag = match.group(1)
    mover = re.match(r"(.+)_([xy])$", tag)
    return mover.group(1) if mover else tag


def robust_sigma(matrix):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return 1.4826 * np.nanmedian(np.abs(matrix - np.nanmedian(matrix, 0)), 0)


def reject_large_outliers(values, factor=10.0):
    """The rule of State.get_orbit: a reading above factor x the median |reading| of its BPM is NaN."""
    array = np.asarray(values, dtype=float).copy()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        threshold = factor * np.nanmedian(np.abs(array), axis=0)
    for j, limit in enumerate(np.atleast_1d(threshold)):
        if np.isfinite(limit) and limit > 0:
            column = array[:, j]
            column[np.isfinite(column) & (np.abs(column) > limit)] = np.nan
    return array


def centred(x, y):
    x, y = reject_large_outliers(x), reject_large_outliers(y)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return x - np.nanmean(x, axis=0), y - np.nanmean(y, axis=0)


class Model:
    """Ridge fit of all BPMs (x and y) from the standardised references (V4)."""

    def __init__(self, ref_index, X, Y, lam, live_index):
        A = np.hstack([X[:, ref_index], Y[:, ref_index]])
        scale = robust_sigma(A)
        self.keep = np.isfinite(scale) & (scale > MIN_REF_SIGMA_MM)
        self.ref_index, self.scale = list(ref_index), scale[self.keep]
        A = A[:, self.keep] / self.scale
        T = np.hstack([X, Y])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            jump = np.nanmax(np.abs(np.hstack([X[:, live_index], Y[:, live_index]])), 1) > JUMP_MM
        ok = np.all(np.isfinite(A), 1) & ~jump
        A, T = A[ok], np.nan_to_num(T[ok])
        self.shots = int(len(A))
        self.mu = A.mean(0)
        A, T = A - self.mu, T - T.mean(0)
        self.W = np.linalg.solve(A.T @ A + lam * len(A) * np.eye(A.shape[1]), A.T @ T)
        self.n = X.shape[1]

    def predict(self, X, Y):
        A = np.hstack([X[:, self.ref_index], Y[:, self.ref_index]])[:, self.keep] / self.scale
        P = np.nan_to_num(A - self.mu) @ self.W
        return P[:, :self.n], P[:, self.n:]


def cross_validated_ratio(ref_index, target_index, blocks, lam, live_index):
    """Fit on every other block (state), test on the rest and the other way round: median over the target BPMs
    (x and y) of std(after) / std(before) on the test shots without a jump. Below 1 = the jitter is removed."""
    ratios = []
    for train, test in ((blocks[0::2], blocks[1::2]), (blocks[1::2], blocks[0::2])):
        if not train or not test:
            return np.nan
        model = Model(ref_index, np.vstack([b[0] for b in train]), np.vstack([b[1] for b in train]), lam, live_index)
        Xt, Yt = np.vstack([b[0] for b in test]), np.vstack([b[1] for b in test])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            ok = ~(np.nanmax(np.abs(np.hstack([Xt[:, live_index], Yt[:, live_index]])), 1) > JUMP_MM)
            px, py = model.predict(Xt[ok], Yt[ok])
            before = np.hstack([Xt[ok][:, target_index], Yt[ok][:, target_index]])
            after = before - np.hstack([px[:, target_index], py[:, target_index]])
            b, a = np.nanstd(before, 0), np.nanstd(after, 0)
        good = np.isfinite(b) & (b > 0)
        ratios.append(a[good] / b[good])
    return float(np.median(np.mean(ratios, 0))) if len(ratios) == 2 else np.nan


def sequence_position(order, name):
    """Position in the recorded sequence; a BPM may be recorded as MQD4BFF or QD4BFF, a quadrupole split in halves."""
    name = str(name)
    for candidate in (name, f"M{name}", name[1:] if name.startswith("M") else None):
        if candidate and candidate in order:
            return order[candidate]
    halves = [i for element, i in order.items() if element.startswith(name + "_")]
    return min(halves) if halves else None


def subtract_folder(folder, out=None, lam=0.1, noise_shots=True, log=print):
    folder = os.path.abspath(os.path.expanduser(folder.rstrip(os.sep)))
    out = os.path.abspath(os.path.expanduser(out)) if out else folder + "_jitter_subtracted"
    files = sorted(f for f in glob.glob(os.path.join(folder, "DATA_*.pkl")) if actuator_of(f))
    if not files:
        raise RuntimeError(f"No DATA_*.pkl state files in {folder}")
    data = {f: load(f) for f in files}
    first = data[files[0]]
    names = [str(n) for n in first["bpms"]["names"]]
    order = {str(element): i for i, element in enumerate(first["sequence"])}
    for f in files:
        if [str(n) for n in data[f]["bpms"]["names"]] != names:
            raise RuntimeError(f"{os.path.basename(f)} recorded other BPMs than {os.path.basename(files[0])}")

    raw_x = {f: np.asarray(data[f]["bpms"]["x"], float) for f in files}
    raw_y = {f: np.asarray(data[f]["bpms"]["y"], float) for f in files}
    X_all, Y_all = np.vstack(list(raw_x.values())), np.vstack(list(raw_y.values()))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        live = [n for i, n in enumerate(names) if sequence_position(order, n) is not None
                and np.nanstd(X_all[:, i]) > 1e-6 and np.nanstd(Y_all[:, i]) > 1e-6]
    live_index = [names.index(n) for n in live]

    # shot-to-shot deviations for the fit: every state centred on itself, and the noise shots in blocks of 10
    blocks = [centred(raw_x[f], raw_y[f]) for f in files]
    noise_used = []
    if noise_shots:
        for path in sorted(glob.glob(os.path.join(folder, "NOISE_*.pkl"))):
            try:
                noise = load(path)
                if [str(n) for n in noise["bpms"]["names"]] != names:
                    log(f"  {os.path.basename(path)}: other BPMs than the DATA files, not used")
                    continue
                nx, ny = np.asarray(noise["bpms"]["x"], float), np.asarray(noise["bpms"]["y"], float)
            except Exception as exc:  # a damaged noise file is not a reason to stop
                log(f"  {os.path.basename(path)}: not read ({exc})")
                continue
            for k in range(0, len(nx) - 9, 10):
                blocks.append(centred(nx[k:k + 10], ny[k:k + 10]))
            noise_used.append(os.path.basename(path))
    Xc = np.vstack([b[0] for b in blocks])
    Yc = np.vstack([b[1] for b in blocks])
    sigma_x, sigma_y = robust_sigma(Xc), robust_sigma(Yc)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        baseline = (np.nanmean(X_all, 0), np.nanmean(Y_all, 0))  # common baseline of every state of the folder

    actuators = sorted({actuator_of(f) for f in files}, key=lambda a: (sequence_position(order, a) or 10 ** 6, a))
    models, refs_of = {}, {}
    for actuator in actuators:
        position = sequence_position(order, actuator)
        refs = [] if position is None else [n for n in live if sequence_position(order, n) < position]
        refs_of[actuator] = refs
        models[actuator] = Model([names.index(n) for n in refs], Xc, Yc, lam, live_index) if refs else None

    os.makedirs(out, exist_ok=True)
    for path in glob.glob(os.path.join(folder, "*")):
        if os.path.isfile(path) and not os.path.basename(path).startswith("DATA_"):
            shutil.copy2(path, out)

    flagged, report = 0, []
    for actuator in actuators:
        own = [f for f in files if actuator_of(f) == actuator]
        refs = refs_of[actuator]
        ref_index = [names.index(n) for n in refs]
        model = models[actuator]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            base_x = np.nanmedian(np.vstack([raw_x[f] for f in own]), 0)
            base_y = np.nanmedian(np.vstack([raw_y[f] for f in own]), 0)
        targets = [i for i in range(len(names)) if i not in ref_index and names[i] in live]
        ratio = cross_validated_ratio(ref_index, targets, blocks, lam, live_index) if model and targets else None
        for f in own:
            x, y = raw_x[f], raw_y[f]
            if model is None:
                sx, sy = x.copy(), y.copy()
                jump = np.zeros(len(x), bool)
            else:
                px, py = model.predict(x - baseline[0], y - baseline[1])
                px[:, ref_index] = 0.0
                py[:, ref_index] = 0.0
                sx, sy = x - px, y - py
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    z = np.maximum(np.abs(x[:, ref_index] - base_x[ref_index]) / np.maximum(sigma_x[ref_index], 1e-3),
                                   np.abs(y[:, ref_index] - base_y[ref_index]) / np.maximum(sigma_y[ref_index], 1e-3))
                    jump = np.nan_to_num(np.nanmax(z, 1), nan=0.0) > JUMP_Z
                sx[jump], sy[jump] = np.nan, np.nan
            flagged += int(jump.sum())
            raw = data[f]["bpms"]
            new = dict(data[f])
            new["bpms"] = raw
            new[FIELD] = {"names": list(raw["names"]), "x": sx, "y": sy,
                          "tmit": np.asarray(raw.get("tmit", np.zeros_like(x)), float).copy()}
            new["jitter_subtraction_info"] = {
                "made_by": "system-identification/jitter_subtract_sysid.py (V4)",
                "made_at": datetime.now().isoformat(timespec="seconds"),
                "source_folder": folder,
                "actuator": actuator,
                "reference_bpms": refs,
                "references_kept": [] if model is None else [r for r, k in zip([f"{n}:x" for n in refs] + [f"{n}:y" for n in refs], model.keep) if k],
                "lam": lam,
                "fit_shots": 0 if model is None else model.shots,
                "noise_files_in_fit": noise_used,
                "jump_shots": jump,
                "jump_rule": f"a reference BPM more than {JUMP_Z:g} robust sigma from its median over this actuator's "
                             "states -> the shot is NaN in the subtracted copy (raw kept in 'bpms')",
                "left_raw": "no live BPM upstream" if model is None else "",
                "cross_validated_std_ratio": ratio,
            }
            save(new, os.path.join(out, os.path.basename(f)))
        if model is None:
            report.append(f"  {actuator:9s}  0 refs: no live BPM upstream, left raw")
        else:
            report.append(f"  {actuator:9s} {len(refs):2d} refs: shot-to-shot std after / before "
                          f"{np.nan if ratio is None else ratio:.2f} "
                          "(cross-validated, median over the live BPMs downstream)")
    log(f"{len(files)} state files of {len(actuators)} actuators; {len(live)} live BPMs; fit on {len(Xc)} shots"
        + (f" (with {', '.join(noise_used)})" if noise_used else ""))
    for line in report:
        log(line)
    log(f"Shots set to NaN as jumps: {flagged}")
    log(f"Written: {out}")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", help="SysID folder (DATA_*.pkl)")
    parser.add_argument("--out", default="", help="output folder (default <folder>_jitter_subtracted)")
    parser.add_argument("--lam", type=float, default=0.1, help="ridge, times the number of shots (default 0.1)")
    parser.add_argument("--no-noise-shots", action="store_true", help="fit on the DATA states only")
    args = parser.parse_args()
    subtract_folder(args.folder, args.out or None, args.lam, not args.no_noise_shots)


if __name__ == "__main__":
    main()
