"""First amplitude of each actuator from the S/N lower bound, before the experiment (2026-12-09).

From an earlier SysID folder (its +/- pairs give the orbit change per unit amplitude), a noise table (sigma per
BPM) and an orbit (O0, the reference's machine_status.pkl by default), this prints for every actuator:
  A_low  the amplitude at which the k-th largest downstream S/N reaches snr_min x 1.2 (k = fraction_min of them)
  A_up   margin x the amplitude at which the first BPM inside the reading limit reaches it
  A_hw   the room to the hardware limit from today's setting
  start  min(A_low, A_up, A_hw, start_max_factor x the reference amplitude): what the SysID window would use
It is the same calculation as the window's "First amplitudes from" field (amplitude_bounds.start_amplitude),
so the table can be looked at the day before; --write gives a file for the window's "Initial amplitudes file".

Run from system-identification/:
    ../venv/bin/python -m system_identification.start_amplitudes REF_FOLDER --noise NOISE.csv [--snr-min 3]
        [--orbit STATE.pkl] [--write first_amplitudes.csv]
"""
import argparse
import os
import sys
import warnings

import numpy as np

from system_identification import amplitude_bounds as ab


def read_names(folder, *files):
    for name in files:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            with open(path) as handle:
                return [t for line in handle for t in line.split("#", 1)[0].replace(",", " ").split()]
    return []


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("reference", help="earlier SysID folder (DATA_*_p0000.pkl / _m0000.pkl pairs)")
    parser.add_argument("--noise", required=True, help="noise table (bpm-noise/bpm-1450-1500.csv or a bpm_noise_*.csv)")
    parser.add_argument("--orbit", default="", help="state with the orbit before moving (default: machine_status.pkl)")
    parser.add_argument("--bpms", default="", help="BPM selection file (default: the reference's bpms.txt)")
    parser.add_argument("--snr-min", type=float, default=ab.BoundsSettings.snr_min)
    parser.add_argument("--fraction-min", type=float, default=ab.BoundsSettings.fraction_min)
    parser.add_argument("--reading-limit", type=float, default=ab.BoundsSettings.reading_limit, help="[mm]")
    parser.add_argument("--corrector-limit", type=float, default=ab.BoundsSettings.corrector_limit)
    parser.add_argument("--mover-limit", type=float, default=ab.BoundsSettings.mover_limit_um, help="[um]")
    parser.add_argument("--start-max-factor", type=float, default=ab.BoundsSettings.start_max_factor)
    parser.add_argument("--write", default="", help="CSV 'name, amplitude' for the Initial amplitudes file")
    args = parser.parse_args(argv)

    warnings.filterwarnings("ignore", message=".*tmit.*")
    from machine_interfaces.Backend.State import State

    folder = os.path.abspath(args.reference)
    bpms = read_names(os.path.dirname(args.bpms) or ".", os.path.basename(args.bpms)) if args.bpms \
        else read_names(folder, "bpms.txt")
    movers = read_names(folder, "quadrupole_movers.txt")
    correctors = read_names(folder, "correctors.txt")
    if not correctors and not movers:
        names = read_names(folder, "actuators.txt")
        correctors = [n for n in names if n.upper().startswith("Z")]
        movers = [n for n in names if n not in correctors]
    settings = ab.BoundsSettings(snr_min=args.snr_min, fraction_min=args.fraction_min, reading_limit=args.reading_limit,
                                 corrector_limit=args.corrector_limit, mover_limit_um=args.mover_limit,
                                 start_max_factor=args.start_max_factor)
    noise = ab.NoiseTable.from_csv(args.noise)
    sigma_x, sigma_y = noise.sigma(bpms, "x"), noise.sigma(bpms, "y")
    orbit_state = State(filename=args.orbit or os.path.join(folder, "machine_status.pkl"))
    base = ab.state_orbit(orbit_state, bpms)
    sequence = [str(s) for s in (orbit_state.get_sequence() or [])]
    reference = ab.ReferenceResponse.from_folder(folder, bpms, correctors + movers, movers,
                                                 load_state=lambda path: State(filename=path))
    print(f"reference {folder}: {len(reference.gains)} actuator planes; noise {args.noise}; "
          f"orbit {args.orbit or 'machine_status.pkl of the reference'}")
    print(f"S/N >= {settings.snr_min:g} at {settings.fraction_min:.0%} of the downstream BPMs (x {settings.raise_safety} "
          f"safety); reading limit {settings.reading_limit:g} mm x margin {settings.margin:g}; "
          f"start at most {settings.start_max_factor:g} x the reference amplitude")
    outside = [f"{b}:{p}" for p in "xy" for b, v in zip(bpms, base[p]) if np.isfinite(v) and abs(v) >= settings.reading_limit]
    if outside:
        print(f"BPMs outside the reading limit already (left out of A_up): {', '.join(outside)}")
    print(f"\n{'actuator':10s} {'ref':>8s} {'A_low':>9s} {'A_up':>9s} {'A_hw':>8s} {'start':>9s}  set by       "
          f"limiting BPM   note")
    rows, counts = [], {}
    for name in correctors + movers:
        mover = name in movers
        for axis in (("x", "y") if mover else (None,)):
            label = f"{name}:{axis}" if axis else name
            gain = reference.get(label)
            if gain is None:
                print(f"{label:10s} not in the reference")
                counts["missing"] = counts.get("missing", 0) + 1
                continue
            plane = axis or ("x" if name.upper().startswith(("ZH", "ZX")) else "y")  # ZX: horizontal
            _, downstream, _ = ab.bpm_sides(name, bpms, sequence, mover=mover)
            if mover:
                q = orbit_state.get_quadrupoles([name])
                before = float(np.ravel(q.get(f"{axis}des", [0.0]))[0])
                room = ab.hardware_room(before, settings.mover_limit_um)
            else:
                before = float(np.ravel(orbit_state.get_correctors([name])["bdes"])[0])
                room = ab.hardware_room(before, settings.corrector_limit)
            r = ab.start_amplitude(gain, sigma_x=sigma_x, sigma_y=sigma_y, base_x=base["x"], base_y=base["y"],
                                   downstream=downstream, planes=(plane,), hw_room=room, settings=settings)
            if r["amplitude"] is None:
                print(f"{label:10s} {gain['amplitude']:8.4g}  no amplitude ({r.get('reason')}): the common initial value")
                counts["none"] = counts.get("none", 0) + 1
                continue
            i, p = r["limiting"] or (None, None)
            where = f"{bpms[i]}:{p}" if i is not None else "-"
            note = []
            if r.get("at_least"):
                note.append("reference inside its noise: at least")
            if not r.get("reachable", True):
                note.append("lower bound not reached inside the limits")
            print(f"{label:10s} {gain['amplitude']:8.4g} {r['a_low']:9.4g} {r['a_up']:9.4g} {r['a_hw']:8.4g} "
                  f"{r['amplitude']:9.4g}  {r['capped_by']:12s} {where:14s} {'; '.join(note)}")
            counts[r["capped_by"]] = counts.get(r["capped_by"], 0) + 1
            rows.append((label, r["amplitude"]))
    print("\nset by: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    if args.write:
        with open(args.write, "w") as handle:
            handle.write(f"# first amplitudes from {folder}, S/N >= {settings.snr_min:g} at {settings.fraction_min:.0%}\n")
            handle.write("name, amplitude\n")
            for label, value in rows:
                handle.write(f"{label}, {value:.6g}\n")
        print(f"written: {args.write} (for 'Initial amplitudes file'; it overrides the reference field for these)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
