"""Actuators whose response was buried in the BPM noise, from the response figures of one SysID folder (2026-12-10).

Uses FOLDER/response_plots/responses.csv of plot_sysid_responses.py (made here first when it is missing or when
--noise is given). For every actuator it takes the downstream BPMs in the plane it moves (the corrector's own plane,
the mover's moved axis; upstream BPMs and the mover's own BPM left out), as the window's Response bounds does:
  buried   fewer than --fraction of them reach S/N >= --snr      (S/N = |dO| / sigma)
and writes the buried ones to FOLDER/response_plots/low_snr_actuators.txt, one name per line, for "Load actuators"
of the SysID window. A mover is written by its name: the window measures both planes of a selected mover.
The table also gives the factor the amplitude would need (as the window's first-amplitude rule:
snr x 1.2 / k-th largest S/N, k = fraction of the BPMs). The new amplitude itself is left to the window:
set "First amplitudes from" to FOLDER and it is computed from this response with that day's noise and orbit.

Run from system-identification/:
    ../venv/bin/python pick_low_snr_actuators.py FOLDER [--snr 1] [--fraction 0.5] [--noise TABLE.csv]
        [--plots DIR] [--out FILE]
"""
import argparse
import csv
import math
import os
import sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DEFAULT_SNR = 1.0       # the lower bound decided on 2026-12-08 (provisional)
DEFAULT_FRACTION = 0.5  # as the window's "Fraction of downstream"
RAISE_SAFETY = 1.2      # as BoundsSettings.raise_safety


def moved_plane(label):
    name, _, axis = label.partition(":")
    return axis or ("x" if name.upper().startswith(("ZH", "ZX")) else "y")  # ZX is horizontal (hcorrs)


def read_rows(path):
    with open(path, newline="") as file:
        return list(csv.DictReader(file))


def number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return math.nan
    return value


def judge(rows, snr, fraction):
    """{label: summary} in the order of the figures."""
    out = OrderedDict()
    for row in rows:
        label = row["actuator"]
        entry = out.setdefault(label, {"plane": moved_plane(label), "values": [], "amplitude": number(row.get("amplitude")),
                                       "unit": row.get("amplitude_unit", ""), "decision": row.get("decision", ""),
                                       "run_snr_min": number(row.get("snr_min"))})
        if row.get("plane") == entry["plane"] and row.get("region") == "downstream":
            value = number(row.get("SN"))
            if math.isfinite(value):
                entry["values"].append(value)
    for label, entry in out.items():
        values = sorted(entry["values"], reverse=True)
        n = len(values)
        entry["n_down"] = n
        entry["n_ok"] = sum(v >= snr for v in values)
        entry["median"] = (values[(n - 1) // 2] + values[n // 2]) / 2.0 if n else math.nan
        if not n:
            entry.update(status="no downstream BPM", factor=math.nan)
            continue
        k = max(1, math.ceil(fraction * n - 1e-9))
        s_k = values[k - 1]
        entry["factor"] = snr * RAISE_SAFETY / s_k if s_k > 0 else math.inf
        entry["status"] = "ok" if entry["n_ok"] >= fraction * n - 1e-9 else "buried"
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", help="SysID folder (DATA_*_p0000.pkl / _m0000.pkl pairs)")
    parser.add_argument("--snr", type=float, default=DEFAULT_SNR, help=f"S/N a BPM must reach (default {DEFAULT_SNR:g})")
    parser.add_argument("--fraction", type=float, default=DEFAULT_FRACTION,
                        help=f"share of the downstream BPMs that must reach it (default {DEFAULT_FRACTION:g})")
    parser.add_argument("--noise", default="", help="noise table (CSV); the figures are made again with it")
    parser.add_argument("--iteration", type=int, default=0)
    parser.add_argument("--plots", default="", help="folder of the figures (default FOLDER/response_plots)")
    parser.add_argument("--out", default="", help="selection file (default <plots>/low_snr_actuators.txt)")
    args = parser.parse_args(argv)
    folder = os.path.abspath(os.path.expanduser(args.folder))
    plots = os.path.abspath(os.path.expanduser(args.plots)) if args.plots else os.path.join(folder, "response_plots")
    table = os.path.join(plots, "responses.csv")
    if args.noise or args.iteration or not os.path.isfile(table):
        import plot_sysid_responses
        print("Making the response figures first (plot_sysid_responses.py)...")
        plot_sysid_responses.main([folder, "--out", plots, "--iteration", str(args.iteration)]
                                  + (["--noise", args.noise] if args.noise else []))
    rows = read_rows(table)
    if not rows:
        sys.exit(f"{table} is empty")
    found = judge(rows, args.snr, args.fraction)
    run_snr = sorted({e["run_snr_min"] for e in found.values() if math.isfinite(e["run_snr_min"])})

    print(f"\n{folder}")
    print(f"buried = fewer than {args.fraction:.0%} of the downstream BPMs (moved plane) at S/N >= {args.snr:g}"
          + (f"   (the run itself used the lower bound S/N {', '.join(f'{v:g}' for v in run_snr)})" if run_snr else ""))
    print(f"{'actuator':<12} {'plane':>5} {'S/N>=':>7} {'median':>7} {'amplitude':>16} {'needs x':>8}  status / run decision")
    for label, e in found.items():
        amp = f"{e['amplitude']:.4g} {e['unit']}" if math.isfinite(e["amplitude"]) else "-"
        factor = f"{e['factor']:.2f}" if math.isfinite(e["factor"]) else ("-" if math.isnan(e["factor"]) else "inf")
        median = f"{e['median']:.2f}" if math.isfinite(e["median"]) else "-"
        mark = "BURIED" if e["status"] == "buried" else e["status"]
        print(f"{label:<12} {e['plane']:>5} {e['n_ok']:>3}/{e['n_down']:<3} {median:>7} {amp:>16} {factor:>8}  {mark}"
              + (f" / {e['decision']}" if e["decision"] else ""))

    buried = [label for label, e in found.items() if e["status"] == "buried"]
    names = list(OrderedDict.fromkeys(label.split(":")[0] for label in buried))
    unjudged = [label for label, e in found.items() if e["status"] == "no downstream BPM"]
    out = os.path.abspath(os.path.expanduser(args.out)) if args.out else os.path.join(plots, "low_snr_actuators.txt")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as file:
        file.write(f"# buried in the noise: fewer than {args.fraction:.0%} of the downstream BPMs at S/N >= {args.snr:g}\n")
        file.write(f"# from {folder} ({table})\n")
        file.write("# planes: " + (", ".join(buried) if buried else "none") + "\n")
        file.write("# a mover is measured in both planes when it is selected\n")
        file.writelines(f"{name}\n" for name in names)
    print(f"\n{len(buried)} of {len(found)} buried ({len(names)} actuators): {', '.join(buried) if buried else 'none'}")
    if unjudged:
        print(f"Not judged (no selected BPM downstream): {', '.join(unjudged)}")
    print(f"Selection file: {out}")
    print("Next: SysID window -> Load actuators (this file), First amplitudes from = this folder, "
          "Use response bounds on, a new data folder, START.")
    return buried


if __name__ == "__main__":
    main()
