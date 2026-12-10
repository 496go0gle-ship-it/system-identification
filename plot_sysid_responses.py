"""Figures of the response of every BPM to every actuator of one SysID folder (2026-12-09). Moves nothing.

One PNG per actuator (and one PDF with all of them), like corrector-mover-bba-notes/analysis-1119-1120/response_per_bpm
but for any folder of SysID_corrector_and_mover_GUI.py, from the machine or from the simulation:
  top     R = (orbit(+) - orbit(-)) / step at every BPM, x and y; error bar = sigma * sqrt(1/n+ + 1/n-) / |step|
  bottom  S/N = |dO| / sigma (linear scale since 2026-12-10), dO = (orbit(+) - orbit(-)) / 2, with the lower bound
          the run used (S/N 1 when the folder has no record)
  upper right: the amplitude +/-A that was set (step = 2A, from the readbacks of the two states), the decision of
          the response bounds, the time of the pair
  grey: BPMs upstream of the actuator (true response 0); light orange: the mover's own BPM (moves with it)
sigma is the noise table of the folder (bpm_noise_*.csv written at START, or the table the run was given); without
one, the shot scatter of the two states is used and the figure says so. --noise TABLE.csv uses that table instead.

    ../venv/bin/python plot_sysid_responses.py FOLDER [--out DIR] [--iteration N] [--noise TABLE.csv]

Writes FOLDER/response_plots/NN_<actuator>.png, all_actuators.pdf and responses.csv (every number of the figures).
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
import warnings

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from machine_interfaces.Backend.State import State  # noqa: E402
from system_identification import amplitude_bounds as ab  # noqa: E402

FILE = re.compile(r"^DATA_(?P<name>.+?)(?:_(?P<axis>[xy]))?_(?P<sign>[pm])(?P<it>\d{4})\.pkl$")
BLUE, ORANGE, TEXT, GREY = "#257de0", "#f47230", "#191919", "#666666"
UP_FILL, OWN_FILL = "#eeeeee", "#fbe9dc"


def pairs(folder, iteration):
    """{(name, axis): {"+": path, "-": path}} of the complete pairs of one iteration."""
    found = {}
    for path in glob.glob(os.path.join(folder, "DATA_*.pkl")):
        m = FILE.match(os.path.basename(path))
        if m and int(m.group("it")) == iteration:
            key = (m.group("name"), m.group("axis"))
            found.setdefault(key, {})["+" if m.group("sign") == "p" else "-"] = path
    return {k: v for k, v in found.items() if len(v) == 2}


def read_names(path):
    with open(path) as file:
        return [line.strip() for line in file if line.strip()]


def load_record(folder):
    path = os.path.join(folder, "sysid_settings.json")
    if os.path.isfile(path):
        with open(path) as file:
            return json.load(file)
    return {}


def noise_table(folder, record, bpm_unit, given=""):
    candidates = [given] if given else [ab.newest_noise_table(folder), (record.get("settings") or {}).get("noise_table_file")]
    for path in candidates:
        if path and os.path.isfile(path):
            return ab.NoiseTable.from_csv(path, bpm_unit), path
    return None, None


def setting_step(plus, minus, name, axis):
    """(step, value before) from the readbacks of the two states: bact for a corrector, xdes/ydes for a mover."""
    if axis is None:
        p, m = plus.get_correctors([name]), minus.get_correctors([name])
        key = "bact" if np.size(p.get("bact", [])) else "bdes"
        a, b = float(np.ravel(p[key])[0]), float(np.ravel(m[key])[0])
    else:
        key = "xdes" if axis == "x" else "ydes"
        a, b = float(np.ravel(plus.get_quadrupoles([name])[key])[0]), float(np.ravel(minus.get_quadrupoles([name])[key])[0])
    return a - b, (a + b) / 2.0


def last_bounds(record, label, iteration):
    """The bounds view of the last recorded pair of this actuator (S/N lower bound of that pair), or {}."""
    for entry in reversed(record.get("excitations") or []):
        axis = entry.get("axis")
        if f"{entry.get('actuator')}" + (f":{axis}" if axis else "") == label and entry.get("iteration") == iteration:
            return entry.get("bounds") or {}
    return {}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder")
    parser.add_argument("--out", default="", help="output folder (default FOLDER/response_plots)")
    parser.add_argument("--iteration", type=int, default=0)
    parser.add_argument("--noise", default="", help="noise table (CSV) to use instead of the folder's own")
    args = parser.parse_args(argv)
    folder = os.path.abspath(os.path.expanduser(args.folder))
    out = os.path.abspath(args.out or os.path.join(folder, "response_plots"))
    record = load_record(folder)
    settings = record.get("settings") or {}
    bpm_unit = settings.get("bpm_unit") or "mm"
    corrector_unit = settings.get("corrector_unit") or "A"
    bpm_file = os.path.join(folder, "bpms.txt")
    bpms = read_names(bpm_file) if os.path.isfile(bpm_file) else list(settings.get("bpms") or [])
    if not bpms:
        sys.exit(f"no bpms.txt in {folder}")
    found = pairs(folder, args.iteration)
    if not found:
        sys.exit(f"no complete DATA pair of iteration {args.iteration} in {folder}")
    status = os.path.join(folder, "machine_status.pkl")
    sequence = list(State(filename=status).get_sequence()) if os.path.isfile(status) else []
    order = {name: i for i, name in enumerate(sequence)}

    def position(name):  # a quadrupole is split in the sequence (QD4BFF_1, QD4BFF_2) or, in the machine's
        if name in order:  # sequence, only the BPM on it is there (MQD4BFF), as amplitude_bounds.bpm_sides
            return order[name]
        split = next((i for i, element in enumerate(sequence) if element.startswith(name + "_")), None)
        return split if split is not None else order.get(f"M{name}", 10 ** 6)

    keys = sorted(found, key=lambda k: (position(k[0]), k[0], k[1] or ""))
    noise_given = os.path.abspath(os.path.expanduser(args.noise)) if args.noise else ""
    if noise_given and not os.path.isfile(noise_given):
        sys.exit(f"no noise table {noise_given}")
    table, table_path = noise_table(folder, record, bpm_unit, noise_given)
    default_snr = (settings.get("response_bounds") or {}).get("snr_min")
    os.makedirs(out, exist_ok=True)
    warnings.filterwarnings("ignore")
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
                         "axes.titlesize": 11})
    nb = len(bpms)
    xb = np.arange(nb)
    rows = []
    pdf = PdfPages(os.path.join(out, "all_actuators.pdf"))
    for number, (name, axis) in enumerate(keys, 1):
        label = f"{name}:{axis}" if axis else name
        plus, minus = State(filename=found[(name, axis)]["+"]), State(filename=found[(name, axis)]["-"])
        step, before = setting_step(plus, minus, name, axis)
        mover = axis is not None
        unit = "um" if mover else corrector_unit
        amplitude = abs(step) / 2.0
        scale = 1e3 * ab.UNIT_PER_UM.get(bpm_unit, 1e-3) if mover else 1.0  # movers in um/um
        r_unit = "um/um" if mover else f"{bpm_unit}/{corrector_unit}"
        moved = axis or ("x" if name.upper().startswith(("ZH", "ZX")) else "y")  # ZX: H, as the interface
        if sequence and position(name) < 10 ** 6:
            upstream, downstream, own = ab.bpm_sides(name, bpms, sequence, mover=mover)
        else:
            upstream = own = np.zeros(nb, bool)
        orbit = {"+": ab.state_orbit(plus, bpms), "-": ab.state_orbit(minus, bpms)}
        shots = {"+": ab.state_shots(plus, bpms), "-": ab.state_shots(minus, bpms)}
        decision = (record.get("decisions") or {}).get(f"{label}#{args.iteration}") or {}
        bounds = last_bounds(record, label, args.iteration)
        snr_min = bounds.get("snr_min", default_snr)
        fig, axes = plt.subplots(2, 2, figsize=(14, 8.6), sharex="col", gridspec_kw={"height_ratios": [1.15, 1]})
        n_up = int(np.sum(upstream))
        own_idx = np.nonzero(own)[0]
        sigma_note = f"sigma from {os.path.basename(table_path)}" if table is not None else \
            "no noise table in the folder: sigma = shot scatter of the two states"
        for col, p in enumerate("xy"):
            a_r, a_s = axes[0, col], axes[1, col]
            n_plus = np.sum(np.isfinite(shots["+"][0 if p == "x" else 1]), axis=0)
            n_minus = np.sum(np.isfinite(shots["-"][0 if p == "x" else 1]), axis=0)
            diff = np.asarray(orbit["+"][p]) - np.asarray(orbit["-"][p])
            if table is not None:
                sigma = table.sigma(bpms, p)
            else:
                sigma = np.sqrt((np.nanvar(shots["+"][0 if p == "x" else 1], axis=0, ddof=1)
                                 + np.nanvar(shots["-"][0 if p == "x" else 1], axis=0, ddof=1)) / 2.0)
            with np.errstate(divide="ignore", invalid="ignore"):
                r = diff / step * scale
                err = sigma * np.sqrt(1.0 / n_plus + 1.0 / n_minus) / abs(step) * scale
                snr = np.abs(diff / 2.0) / sigma
            for a in (a_r, a_s):
                if n_up:
                    a.axvspan(-0.5, n_up - 0.5, color=UP_FILL, zorder=0, lw=0)
                for i in own_idx:
                    a.axvspan(i - 0.5, i + 0.5, color=OWN_FILL, zorder=0, lw=0)
                a.grid(axis="y", color="#ececec", lw=0.8)
                a.set_axisbelow(True)
            color = BLUE if p == "x" else ORANGE
            a_r.axhline(0, color=GREY, lw=0.8)
            a_r.errorbar(xb, r, yerr=err, fmt="o", ms=5, color=color, mec="white", mew=0.8, elinewidth=1.2, zorder=3)
            a_s.plot(xb, snr, "o", ms=5.5, color=color, mec="white", mew=0.8, zorder=3)
            line = snr_min or 1.0  # the lower bound of the run; S/N 1 (the noise) when the folder has no record
            a_s.axhline(line, color=GREY, lw=1, ls=(0, (4, 3)))
            a_s.text(-0.45, line, f"lower bound S/N {snr_min:g}" if snr_min else "S/N 1 (the noise)", fontsize=8.5,
                     color=GREY, va="bottom")
            top = np.nanmax(snr) if np.isfinite(snr).any() else 0.0
            a_s.set_ylim(0.0, max(3.0 * line, 1.08 * top))  # linear (2026-12-10): small S/N sit on the axis
            dimmed = p != moved
            a_r.set_title(f"{p}: response R [{r_unit}]" + ("  (moved plane)" if not dimmed else "  (other plane)"),
                          loc="left", color=GREY if dimmed else TEXT)
            a_s.set_title(f"{p}: S/N = |dO| / sigma", loc="left", color=GREY if dimmed else TEXT)
            a_r.set_ylabel(r_unit)
            a_s.set_ylabel("|dO| / sigma")
            a_s.set_xticks(xb)
            a_s.set_xticklabels(bpms, rotation=90, fontsize=8)
            a_s.set_xlim(-0.6, nb - 0.4)
            if n_up:
                a_r.text(0.0, 1.0, " upstream (true 0)", transform=a_r.get_xaxis_transform(), fontsize=8.5, color=GREY,
                         va="top")
            for i in range(nb):
                region = "upstream" if upstream[i] else ("own" if own[i] else "downstream")
                rows.append({"actuator": label, "bpm": bpms[i], "plane": p, "region": region,
                             "R": r[i], "R_unit": r_unit, "err": err[i], "dO": diff[i] / 2.0, "bpm_unit": bpm_unit,
                             "sigma": sigma[i], "SN": snr[i], "n_plus": int(n_plus[i]), "n_minus": int(n_minus[i]),
                             "amplitude": amplitude, "amplitude_unit": unit, "setting_before": before,
                             "decision": decision.get("decision", ""), "snr_min": snr_min})
        kind = f"mover, moved in {axis}" if mover else ("H corrector" if moved == "x" else "V corrector")
        fig.suptitle(f"{label} ({kind}): response of each BPM to +/-", x=0.01, ha="left", fontsize=14, color=TEXT,
                     y=0.995)
        when = str(getattr(plus, "timestamp", "") or "")[:16]
        fig.text(0.99, 0.995, f"+/-{amplitude:.4g} {unit}", ha="right", va="top", fontsize=17, fontweight="bold",
                 color=TEXT, bbox={"boxstyle": "round,pad=0.3", "fc": "white", "ec": "0.6"})
        detail = [f"step {abs(step):.4g} {unit} around {before:+.4g} {unit}"]
        if decision:
            counts = f", {decision.get('n_ok')}/{decision.get('n_downstream')} downstream at S/N >= {snr_min:g}" \
                if decision.get("n_downstream") and snr_min else ""
            detail.append(f"{decision.get('decision', '')} (try {decision.get('attempts', '-')}){counts}")
        if when:
            detail.append(f"pair taken {when}")
        fig.text(0.99, 0.94, "\n".join(detail), ha="right", va="top", fontsize=9, color="#444444")
        fig.text(0.01, 0.955, f"{os.path.basename(folder)}, iteration {args.iteration}. {sigma_note}. Error bar = R +/- "
                 f"1 sigma from the noise. Grey = upstream of the actuator (true 0)"
                 + ("; light orange = the mover's own BPM (moves with it)." if mover else "."),
                 fontsize=8.5, color="#444444", ha="left", va="top")
        fig.tight_layout(rect=(0, 0, 1, 0.9))
        filename = os.path.join(out, f"{number:02d}_{label.replace(':', '_')}.png")
        fig.savefig(filename, dpi=110)
        pdf.savefig(fig)
        plt.close(fig)
    pdf.close()
    with open(os.path.join(out, "responses.csv"), "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in row.items()})
    print(f"{len(keys)} actuators: {out} (NN_<actuator>.png, all_actuators.pdf, responses.csv)")


if __name__ == "__main__":
    main()
