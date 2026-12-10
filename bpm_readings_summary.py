"""One line per judged pair from <SysID folder>/bpm_readings.csv (written by the SysID window, 2026-12-10).

For each pair: the decision, the amplitude, the largest downstream |dO| and where, and how many downstream BPMs in
the plane the actuator moves reach S/N >= --snr (default 3: the responses the BBA keeps). By default only the pairs
that stay in the folder (accepted) are listed; --all lists every judged pair (also the ones in rejected_pairs/).

Run from system-identification/:
    ../venv/bin/python bpm_readings_summary.py FOLDER [--snr 3] [--all]
"""
import argparse
import csv
import os
import sys


def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return float("nan")


def summarize(path, snr_min=3.0, everything=False):
    """[(actuator, iteration, attempt, decision, amplitude, unit, max change, at, n_ok, n_down)] in file order."""
    pairs = {}
    with open(path, newline="") as file:
        for row in csv.DictReader(file):
            key = (row["actuator"], row["iteration"], row["attempt"], row["time"])
            if key not in pairs:
                change_key = next((k for k in row if k.startswith("max |dO|")), None)
                pairs[key] = {"decision": row["decision"], "amplitude": number(row["amplitude"]), "unit": row["unit"],
                              "max": number(row.get(change_key)), "at": row.get("max at", ""), "ok": 0, "down": 0}
            if row["side"] == "downstream" and row["judged"] == "1" and row["S/N"] != "":
                pairs[key]["down"] += 1
                pairs[key]["ok"] += number(row["S/N"]) >= snr_min
    out = []
    for (actuator, iteration, attempt, _time), p in pairs.items():
        if everything or p["decision"].startswith("accepted"):
            out.append((actuator, iteration, attempt, p["decision"], p["amplitude"], p["unit"], p["max"], p["at"],
                        p["ok"], p["down"]))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder")
    parser.add_argument("--snr", type=float, default=3.0, help="S/N counted (default 3, as the BBA keeps)")
    parser.add_argument("--all", action="store_true", help="also the pairs that were not used")
    args = parser.parse_args(argv)
    path = os.path.join(os.path.expanduser(args.folder), "bpm_readings.csv")
    if not os.path.isfile(path):
        sys.exit(f"no {path} (it is written by the SysID window from 2026-12-10)")
    rows = summarize(path, args.snr, args.all)
    print(f"{'actuator':<12} it try  {'decision':<40} {'amplitude':>12}  {'max |dO|':>8}  {'at':<14} S/N >= {args.snr:g}")
    for actuator, iteration, attempt, decision, amplitude, unit, change, at, ok, down in rows:
        print(f"{actuator:<12} {iteration:>2} {attempt:>3}  {decision:<40} {amplitude:>8.4g} {unit:<3}  {change:>8.3g}  "
              f"{at:<14} {ok:>3} / {down:<3}")
    kept = [r for r in rows if r[3].startswith("accepted")]
    print(f"{len(kept)} accepted pair(s)" + ("" if args.all else " (--all for every judged pair)"))


if __name__ == "__main__":
    main()
