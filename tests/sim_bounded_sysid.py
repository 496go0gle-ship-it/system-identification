"""Run the combined SysID with response bounds on the RF-Track ATF2 Ext model, headless (2026-12-09).

What it checks (printed at the end, also in <folder>/sim_check.txt):
  1. every actuator ends accepted or skipped with a reason; the DATA files left in the folder are the accepted pairs
  2. no recorded state read above the reading limit at a BPM that was inside it before
  3. an injected beam jump (ZH7X '+', 5 of 10 shots) is found and the pair taken again
  4. an injected beam stop (ZV10X '-') pauses the run, nothing without beam is saved, the pair is taken again
  5. a second START on the same folder measures nothing
  6. actuators skipped with 'attempts used up' are taken again from their last amplitude when 'Retry' is ticked
  7. the accepted columns agree with the noise-free response of the model (error in units of the expected noise)
  8. the response-matrix code builds R (correctors and movers) from the folder

Run from system-identification/:
    QT_QPA_PLATFORM=offscreen ../venv/bin/python tests/sim_bounded_sysid.py [--folder DIR] [--noise-shots 300]
"""
import argparse
import dataclasses
import json
import os
import sys
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "response-matrix"))

import numpy as np  # noqa: E402

try:
    from PyQt6.QtWidgets import QApplication  # noqa: E402
except ImportError:
    from PyQt5.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from machine_interfaces.Backend.State import State  # noqa: E402
from machine_interfaces_atf2.InterfaceATF2_Ext_RFTrack import InterfaceATF2_Ext_RFTrack  # noqa: E402
from SysID_corrector_and_mover_GUI import CombinedWorker  # noqa: E402
from system_identification import amplitude_bounds as ab  # noqa: E402
from system_identification.run_record import SysIDRecord, install_log, remove_log  # noqa: E402

GM_PER_A = 13.6  # RF-Track corrector unit gauss*m per ampere of the real ATF2 corrector (kl_per_A 3.0e-4 rad/A at 1.3 GeV)
BPMS = ["MQD2X", "MQF4X", "MQF6X", "MQF9X", "MQD10X", "MQD12X", "MQD16X", "MQD20X", "MQM16FF", "MQM15FF", "MQM14FF",
        "MQM13FF", "MQM12FF", "MQM11FF", "MQD10AFF", "MQF9AFF", "MQD8FF", "MQF7FF", "MQF5BFF", "MQD4BFF", "MQF3FF",
        "MQD2BFF", "MQD2AFF", "MPREIP"]  # the 24 BPMs of experiment-procedure D-2
CORRECTORS = ["ZH1X", "ZV4X", "ZH7X", "ZH8X", "ZV10X", "ZH1FF"]
MOVERS = ["QF9AFF", "QD4BFF"]
ORBIT_KNOB = ("QF7FF", 0.0, 0.0)  # (mover, x um, y um) set to put MQD4BFF y near -1.3 mm, like the real machine


def make_interface(jitter, resolution, nsamples, knob_y):
    itf = InterfaceATF2_Ext_RFTrack(jitter=jitter, bpm_resolution=resolution, nsamples=nsamples)
    itf.lattice.align_elements()  # drop the 0.1 mm scatter of the constructor (orbit of tens of mm)
    itf.apply_qmag_xyroll(ORBIT_KNOB[0], ORBIT_KNOB[1], knob_y, 0.0)
    return itf


def mean_orbit(itf, names):
    b = itf.get_bpms(names)
    return {"x": np.asarray(b["x"], float).mean(axis=0), "y": np.asarray(b["y"], float).mean(axis=0)}


def calibrate_knob(target_mm=-1.3):
    """QF7FF y offset that puts MQD4BFF y at target_mm in the noise-free model."""
    itf = make_interface(0.0, 0.0, 1, 0.0)
    i = itf.bpms.index("MQD4BFF")
    y0 = itf.get_bpms()["y"][0, i]
    itf.apply_qmag_xyroll("QF7FF", 0.0, 10.0, 0.0)
    y1 = itf.get_bpms()["y"][0, i]
    return 10.0 * (target_mm - y0) / (y1 - y0)


class Events:
    """Wraps the interface: knows the last setting, adds a beam jump or a beam stop to the BPM readings."""

    def __init__(self, itf, beam_off_mode="scatter"):
        self.itf = itf
        self.beam_off_mode = beam_off_mode  # "scatter": readings jump around (expected on the machine); "zeros"
        self.last = (None, None)
        self.before = {}
        self.jump_pending = True
        self.stop_pending = True
        self.dip_pending = True   # a dip of the beam for one read (3 probe shots, about 1 s) at ZH8X '+'
        self.dip_reads = 0
        self.beam_off = False
        self.log = []
        self._set, self._move, self._bpms = itf.set_correctors, itf.apply_qmag_xyroll, itf.get_bpms
        itf.set_correctors, itf.apply_qmag_xyroll, itf.get_bpms = self.set_correctors, self.move, self.get_bpms

    def set_correctors(self, names, values):
        name = names if isinstance(names, str) else names[0]
        value = float(np.ravel(values)[0])
        self.before.setdefault(name, float(self.itf.get_correctors(name)["bdes"][0]))
        self.last = (name, value - self.before[name])
        if name == "ZH8X" and self.dip_pending and value > self.before[name] + 1e-12:
            self.dip_pending = False
            self.dip_reads = 1
            self.log.append(f"beam dip at ZH8X '+' for one read ({time.strftime('%H:%M:%S')})")
        if name == "ZV10X" and self.stop_pending and value < self.before[name] - 1e-12:
            self.stop_pending = False
            self.beam_off = True
            self.log.append(f"beam stopped at ZV10X '-' ({time.strftime('%H:%M:%S')})")
        return self._set(names, values)

    def move(self, names, x, y, roll, **kwargs):
        self.last = (names if isinstance(names, str) else names[0], None)
        return self._move(names, x, y, roll, **kwargs)

    def get_bpms(self, names=None):
        b = self._bpms(names)
        if self.dip_reads > 0:
            self.dip_reads -= 1
            shape = np.shape(b["x"])
            b = dict(b, x=np.random.uniform(-3.0, 3.0, shape), y=np.random.uniform(-3.0, 3.0, shape))
        elif self.beam_off:
            if self.beam_off_mode == "zeros":
                b = dict(b, x=np.zeros_like(b["x"]), y=np.zeros_like(b["y"]))
            else:
                shape = np.shape(b["x"])
                b = dict(b, x=np.random.uniform(-3.0, 3.0, shape), y=np.random.uniform(-3.0, 3.0, shape))
        elif self.last[0] == "ZH7X" and self.last[1] and self.last[1] > 0 and self.jump_pending and len(b["x"]) >= 10:
            self.jump_pending = False
            x, y = np.array(b["x"], float), np.array(b["y"], float)
            x[5:] += 1.5
            y[5:] += 0.8
            b = dict(b, x=x, y=y)
            self.log.append("beam jump added to ZH7X '+' (shots 6-10: x +1.5 mm, y +0.8 mm)")
        return b


def resume_when_paused(worker, events, stop):
    """Plays the operator: when the run pauses for no beam, bring the beam back and press RESUME."""
    pauses = 0
    while not stop.is_set():
        if worker.paused and worker.running:
            pauses += 1
            if pauses > 5:  # a pause that comes back every time is a bug of the run, not of the beam
                events.log.append("more than 5 pauses: STOP pressed")
                worker.stop()
                break
            time.sleep(1.0)
            events.beam_off = False
            events.log.append("beam back, RESUME pressed")
            worker.unpause()
        time.sleep(0.2)


def run_once(itf, folder, bounds, initial_gm, label, reference="", noise_file=""):
    actuators = CORRECTORS + MOVERS
    n = len(actuators)
    record = SysIDRecord(folder)
    resumed = any(name.startswith("DATA_") for name in os.listdir(folder)) if os.path.isdir(folder) else False
    record.begin({"simulation": label, "response_bounds": bounds.as_record(), "actuators": actuators, "bpms": BPMS},
                 resumed)
    worker = CombinedWorker(itf, None, actuators, BPMS, initial_gm * np.ones(n), initial_gm * np.ones(n), 0.5, 0.5,
                            0.0, 0.0, 1, folder, movers=MOVERS, mover_initial_um=(100.0, 100.0),
                            mover_max_range_um=(1000.0, 1000.0), corrector_unit="gauss*m", bpm_unit="mm",
                            record=record, bounds=bounds, noise_file=noise_file, reference_folder=reference)
    reports = []
    worker.bounds_report.connect(lambda info: reports.append(info))
    install_log(folder)
    try:
        worker.run()
    finally:
        remove_log()
    return worker, reports, record


def truth_column(name, axis, amplitude, knob_y):
    """Noise-free dO = (O(+A) - O(-A)) / 2 of the model at the accepted amplitude."""
    itf = make_interface(0.0, 0.0, 1, knob_y)
    if axis is None:
        base = float(itf.get_correctors(name)["bdes"][0])
        itf.set_correctors(name, base + amplitude)
        plus = mean_orbit(itf, BPMS)
        itf.set_correctors(name, base - amplitude)
        minus = mean_orbit(itf, BPMS)
    else:
        q = itf.get_quadrupoles([name])
        x0, y0, r0 = (float(np.asarray(q[k])[0]) for k in ("xdes", "ydes", "rolldes"))
        dx, dy = (amplitude, 0.0) if axis == "x" else (0.0, amplitude)
        itf.apply_qmag_xyroll(name, x0 + dx, y0 + dy, r0)
        plus = mean_orbit(itf, BPMS)
        itf.apply_qmag_xyroll(name, x0 - dx, y0 - dy, r0)
        minus = mean_orbit(itf, BPMS)
    return {p: (plus[p] - minus[p]) / 2.0 for p in "xy"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", default=os.path.expanduser(
        f"~/CERN-Flight_Simulator-Data/SIM_bounded_sysid_{time.strftime('%Y%m%d_%H%M%S')}"))
    parser.add_argument("--noise-shots", type=int, default=300)
    parser.add_argument("--jitter", type=float, default=0.1)
    parser.add_argument("--resolution", type=float, default=0.01, help="BPM resolution [mm]")
    parser.add_argument("--shots", type=int, default=10)
    parser.add_argument("--snr-min", type=float, default=1.0)
    parser.add_argument("--fraction-min", type=float, default=0.5)
    parser.add_argument("--beam-off", choices=("scatter", "zeros"), default="scatter",
                        help="what the BPMs read while the beam is stopped (scatter: random +/-3 mm each shot)")
    parser.add_argument("--reference", default="", help="earlier SysID folder for the first amplitudes")
    args = parser.parse_args()
    folder = args.folder
    os.makedirs(folder, exist_ok=True)
    np.random.seed(20261209)

    knob_y = calibrate_knob(-1.3)
    itf = make_interface(args.jitter, args.resolution, args.shots, knob_y)
    events = Events(itf, args.beam_off)
    bounds = ab.BoundsSettings(corrector_limit=5.0 * GM_PER_A, noise_shots=args.noise_shots, check_frozen=True,
                               snr_min=args.snr_min, fraction_min=args.fraction_min)
    initial = 0.01 * GM_PER_A  # the +/-0.01 A of 11/19 and 11/20

    stop = threading.Event()
    t0 = time.time()
    first = {}
    watcher = None
    try:
        # the worker is made inside run_once; watch it through a small holder
        holder = {}
        original_init = CombinedWorker.__init__

        def init_and_hold(self, *a, **k):
            original_init(self, *a, **k)
            holder["worker"] = self

        CombinedWorker.__init__ = init_and_hold

        def watch():
            while "worker" not in holder and not stop.is_set():
                time.sleep(0.05)
            if "worker" in holder:
                resume_when_paused(holder["worker"], events, stop)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        worker, reports, record = run_once(itf, folder, bounds, initial, "first START", args.reference)
        CombinedWorker.__init__ = original_init
        first["seconds"] = time.time() - t0
    finally:
        stop.set()
        if watcher:
            watcher.join(timeout=2)

    lines = []

    def out(text=""):
        print(text)
        lines.append(text)

    out(f"Simulation folder: {folder}")
    out(f"Model: RF-Track ATF2 Ext, aligned, QF7FF y {knob_y:+.1f} um (MQD4BFF y about -1.3 mm), jitter {args.jitter}, "
        f"BPM resolution {args.resolution * 1e3:.0f} um, {args.shots} shots per state; S/N >= {args.snr_min:g} at "
        f"{args.fraction_min:.0%}; beam stop reads {args.beam_off}; first amplitudes from "
        f"{args.reference or 'the initial values'}; first START took {first['seconds']:.0f} s")
    out("Injected: " + "; ".join(events.log))
    data = json.load(open(os.path.join(folder, "sysid_settings.json")))
    decisions = data.get("decisions", {})

    out("\n1. Outcome per actuator of the first START (label, decision, attempts, amplitude, downstream at the lower bound)")
    root_files = sorted(f for f in os.listdir(folder) if f.startswith("DATA_"))
    rejected = sorted(os.listdir(os.path.join(folder, ab.REJECTED_FOLDER))) if os.path.isdir(
        os.path.join(folder, ab.REJECTED_FOLDER)) else []
    ok1 = True
    for key, d in decisions.items():
        unit = "um" if ":" in key else "G*m"
        amp = d.get("amplitude")
        amp_text = f"{amp:.4g} {unit}" + (f" ({amp / GM_PER_A * 1e3:.1f} mA)" if unit == "G*m" and amp else "")
        counts = f"{d.get('n_ok')}/{d.get('n_downstream')}" if d.get("n_downstream") else "-"
        out(f"   {key:<14} {d.get('decision'):<34} tries {d.get('attempts')}  {amp_text:<26} {counts:<6} {d.get('reason', '')[:90]}")
        ok1 &= bool(d.get("final"))
    accepted = [k.split("#")[0] for k, d in decisions.items() if d.get("decision") == ab.ACCEPT]
    expected_files = 2 * len(accepted)
    ok1 &= len(root_files) == expected_files
    out(f"   DATA files in the folder: {len(root_files)} (= 2 x {len(accepted)} accepted: {len(root_files) == expected_files}); "
        f"moved to {ab.REJECTED_FOLDER}/: {len(rejected)}")
    for name in rejected:
        out(f"     {name}")

    out("\n2. Readings while moved (selected BPMs that were inside the limit before)")
    worst = (0.0, None)
    for folder_part in (folder, os.path.join(folder, ab.REJECTED_FOLDER)):
        if not os.path.isdir(folder_part):
            continue
        for name in os.listdir(folder_part):
            if not name.startswith("DATA_") or not name.endswith(".pkl"):
                continue
            orbit = ab.state_orbit(State(filename=os.path.join(folder_part, name)), BPMS)
            for p in "xy":
                values = np.abs(orbit[p])
                values = values[np.isfinite(values)]
                if values.size and values.max() > worst[0]:
                    worst = (float(values.max()), f"{name} {p}")
    ok2 = worst[0] <= bounds.reading_limit
    out(f"   largest |mean reading| in any recorded state: {worst[0]:.3f} mm ({worst[1]}); limit {bounds.reading_limit} mm: "
        f"{'OK' if ok2 else 'ABOVE'}")

    out("\n3./4. Injected jump and beam stop")
    excitations = data.get("excitations", [])
    jump_seen = any(e.get("actuator") == "ZH7X" and "jump" in str((e.get("bounds") or {}).get("decision", ""))
                    for e in excitations)
    events_rec = data.get("events", [])
    beam_events = [e for e in events_rec if e.get("kind") == "no beam"]
    zv10_rejected = [n for n in rejected if n.startswith("DATA_ZV10X") and "no_beam" in n]
    out(f"   ZH7X jump found and retaken: {jump_seen}; final ZH7X: {decisions.get('ZH7X#0', {}).get('decision')}")
    out(f"   no-beam pauses: {len(beam_events)} ({'; '.join(e.get('reason', '') for e in beam_events)})")
    dips = [e for e in events_rec if e.get("kind") == "beam dip"]
    dip_ok = any(e.get("actuator") == "ZH8X" for e in dips) and not any("ZH8X" in e.get("reason", "") for e in beam_events)
    out(f"   beam dip at ZH8X taken again without a pause: {dip_ok} (retakes recorded: "
        f"{', '.join(str(e.get('actuator')) + ' ' + str(e.get('retake')) for e in dips)})")
    tries = sum(int(d.get("attempts") or 0) for d in decisions.values())
    out(f"   attempts in the first START: {tries} for {len(decisions)} actuator planes")
    out(f"   half pair without beam moved out: {zv10_rejected or 'none'}; final ZV10X: {decisions.get('ZV10X#0', {}).get('decision')}")

    out("\n5. Second START on the same folder")
    before_files = set(os.listdir(folder))
    worker2, reports2, _ = run_once(itf, folder, bounds, initial, "second START")
    new_files = sorted(set(os.listdir(folder)) - before_files - {"sysid_settings.json.tmp"})
    measured_again = [f for f in new_files if f.startswith("DATA_")]
    after = json.load(open(os.path.join(folder, "sysid_settings.json"))).get("decisions", {})
    changed = [k for k in decisions if {f: after.get(k, {}).get(f) for f in ("decision", "amplitude", "attempts")}
               != {f: decisions[k].get(f) for f in ("decision", "amplitude", "attempts")}]
    ok5 = not measured_again and not changed
    out(f"   new DATA files: {measured_again or 'none'}; decisions changed: {changed or 'none'}; outcomes: "
        + ", ".join(f"{o[0]} {o[2]}" for o in worker2.outcomes))

    used_up = [k.split("#")[0] for k, d in decisions.items() if d.get("decision") == ab.SKIP_ATTEMPTS]
    ok6 = None
    if used_up:
        out(f"\n6. START again with 'Retry actuators skipped earlier' for {', '.join(used_up)} (attempts used up)")
        t1 = time.time()
        worker3, _, _ = run_once(itf, folder, dataclasses.replace(bounds, retry_skipped=True), initial, "retry skipped")
        decisions = json.load(open(os.path.join(folder, "sysid_settings.json"))).get("decisions", {})
        for label in used_up:
            d = decisions.get(f"{label}#0", {})
            out(f"   {label:<10} {d.get('decision')}, tries {d.get('attempts')}, amplitude {d.get('amplitude', 0):.4g} "
                f"({d.get('amplitude', 0) / GM_PER_A * 1e3:.0f} mA), {d.get('reason', '')}")
        ok6 = all(decisions.get(f"{label}#0", {}).get("decision") == ab.ACCEPT for label in used_up)
        out(f"   took {time.time() - t1:.0f} s; others not measured again: "
            + ", ".join(f"{o[0]}" for o in worker3.outcomes if o[0] not in used_up))
    accepted = [k.split("#")[0] for k, d in decisions.items() if d.get("decision") == ab.ACCEPT]

    out("\n7. Accepted columns against the noise-free model (moved plane, downstream BPMs)")
    noise = ab.NoiseTable.from_csv(ab.newest_noise_table(folder))
    for key, d in decisions.items():
        if d.get("decision") != ab.ACCEPT:
            continue
        label = key.split("#")[0]
        name, _, axis = label.partition(":")
        axis = axis or None
        plane = axis or ("x" if name.startswith("ZH") else "y")
        files = [os.path.join(folder, f"DATA_{name}_{axis + '_' if axis else ''}{s}0000.pkl") for s in "pm"]
        plus, minus = (ab.state_orbit(State(filename=f), BPMS) for f in files)
        measured = (plus[plane] - minus[plane]) / 2.0
        true = truth_column(name, axis, d["amplitude"], knob_y)[plane]
        up, down, own = ab.bpm_sides(name, BPMS, itf.get_sequence(), mover=axis is not None)
        sigma = noise.sigma(BPMS, plane)
        expected = sigma * np.sqrt(2.0 / args.shots) / 2.0  # noise of dO from sigma
        use = down & np.isfinite(sigma)
        z = (measured - true)[use] / expected[use]
        rel = np.linalg.norm((measured - true)[use]) / np.linalg.norm(true[use])
        snr_true = np.median(np.abs(true[use]) / sigma[use])
        out(f"   {label:<10} {plane}: column error {rel:6.1%} of |true column| (true median S/N {snr_true:5.2f}, "
            f"tries {d.get('attempts')}); (measured - true) / expected noise: rms {np.sqrt(np.mean(z ** 2)):.2f}, "
            f"max {np.max(np.abs(z)):.1f} over {use.sum()} BPMs")

    out("\n8. Response matrices from the folder (response-matrix code)")
    try:
        from response_matrix.ResponseMatrix_DFS_WFS import ResponseMatrix_DFS_WFS
        rm = ResponseMatrix_DFS_WFS()
        corr = [a for a in accepted if ":" not in a]
        Rxx, Ryy, Rxy, Ryx, Bx, By, hc, vc, bp = rm._compute_response_matrix_from_directory(
            folder, corr, BPMS, triangular=True)
        out(f"   correctors: Rxx {np.shape(Rxx)} ({', '.join(hc)}), Ryy {np.shape(Ryy)} ({', '.join(vc)}), {len(bp)} BPMs")
        movers = sorted({a.split(":")[0] for a in accepted if ":" in a})
        if movers:
            Rq = rm._compute_response_matrix_from_directory(folder, movers, BPMS, triangular=True,
                                                            actuator_mode="quadrupole_movers")
            out(f"   movers: Rxx {np.shape(Rq[0])}, Ryy {np.shape(Rq[1])} ({', '.join(movers)})")
        ok8 = True
    except Exception as exc:
        out(f"   could not build R: {exc}")
        ok8 = False

    out(f"\nChecks: 1 {ok1}, 2 {ok2}, 3 {jump_seen}, 4 {bool(beam_events) and bool(zv10_rejected)}, 4b {dip_ok}, "
        f"5 {ok5}, 6 {ok6 if ok6 is not None else '(nothing to retry)'}, 8 {ok8}")
    with open(os.path.join(folder, "sim_check.txt"), "w") as file:
        file.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
