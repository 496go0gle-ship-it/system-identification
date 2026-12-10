"""Does the combined BBA correct the orbit of the RF-Track model with the R that a SysID of the same model measured?
(2026-12-09). Nothing here talks to the machine.

  model      the one of sim_bounded_sysid.py / sim_gui_launcher.py: RF-Track ATF2 Ext, aligned, QF7FF moved in y so
             that MQD4BFF reads about -1.3 mm; 10 shots per reading; BPM noise of the 11/20 14:30-14:40 table
             (RealNoise; --model-noise: jitter 0.1 and 10 um everywhere)
  BBA        the window of beam-based-alignment (BBA_corrector_and_mover_GUI.MainWindow) on that model, trajectory
             data = the SysID folder, every actuator of the folder's actuators.txt and every BPM of its bpms.txt,
             the settings of the 11/20 BBA: BPMs to zero 1, gain 0.4, rcond 0.001, 10 iterations, Triangular off,
             corrector limits 0.46 / 0.74 A (x 13.6 gauss*m per A), movers 1000 um, jitter subtraction off
  scenarios  "as measured": the orbit the SysID was taken on;
             "misaligned": every mover in R also offset by a random 100 um (rms, x and y, fixed seed)
  R          "measured" = what the BBA window builds from the folder; "model" = the noise-free R of the model for
             the same columns (what a perfect SysID would give), to tell the measurement error from the rest;
             with --jitter-subtracted also "measured_js" = R from the jitter-subtracted readings
             (jitter_subtract_sysid.py on the folder, "R from jitter-subtracted readings" ticked in the window)
Printed per run: the true orbit (noise-free reading) at the BBA BPMs, rms and max per plane, before and after each
iteration; also in <out>/bba_check.txt.

Run from system-identification/:
    ../venv/bin/python tests/sim_bba_from_sysid.py SYSID_FOLDER [--out DIR] [--model-noise] [--iterations 10]
        [--jitter-subtracted]
"""
import argparse
import contextlib
import io
import os
import sys
import time
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
FSF = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(FSF, "beam-based-alignment"))

import numpy as np  # noqa: E402

try:
    from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402
except ImportError:
    from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

APP = QApplication.instance() or QApplication([])
for _kind in ("information", "warning", "critical"):
    setattr(QMessageBox, _kind, staticmethod(lambda parent, title, text, *a, **k: print(f"[{title}] {text}")))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

import sim_bounded_sysid as simlib  # noqa: E402

A_TO_GM = simlib.GM_PER_A
POLARITY_SINCE = datetime(2026, 12, 10)  # corrector polarity of the model changed (machine-interfaces)
MOUNTED_BPM_SINCE = datetime(2026, 12, 10, 13, 0)  # the BPM on each mover moves with it in the model (machine-interfaces)


def quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args, **kwargs)


RESOLUTION = {"mm": 0.0}  # BPM resolution of the model's lattice (put back after a noise-free reading)


def true_orbit(itf, names):
    """Noise-free orbit of the model as it is set now: jitter off, one shot, no BPM noise."""
    jitter = itf.jitter
    try:
        itf.jitter = 0.0
        itf.lattice.set_bpm_resolution(0.0)
        itf._InterfaceATF2_Ext_RFTrack__track_bunch()
        bpms = itf.lattice.get_bpms()
        index = {str(n): i for i, n in enumerate(itf.bpms)}
        x = np.array([bpms[index[n]].get_reading()[0] for n in names])
        y = np.array([bpms[index[n]].get_reading()[1] for n in names])
    finally:
        itf.jitter = jitter
        itf.lattice.set_bpm_resolution(RESOLUTION["mm"])
    return x, y


def model_columns(itf, columns, amplitude_gm=0.136, amplitude_um=100.0):
    """Noise-free columns (x and y at every BPM of the model) for (kind, name, plane) columns, per unit setting."""
    names = [str(n) for n in itf.bpms]
    out = []
    for kind, name, plane in columns:
        if kind == "corr":
            before = float(itf.get_correctors(name)["bdes"][0])
            itf.set_correctors(name, before + amplitude_gm)
            px, py = true_orbit(itf, names)
            itf.set_correctors(name, before - amplitude_gm)
            mx, my = true_orbit(itf, names)
            itf.set_correctors(name, before)
            step = 2 * amplitude_gm
        else:
            q = itf.get_quadrupoles([name])
            x0, y0, r0 = (float(np.asarray(q[k])[0]) for k in ("xdes", "ydes", "rolldes"))
            dx, dy = (amplitude_um, 0.0) if plane == "x" else (0.0, amplitude_um)
            itf.apply_qmag_xyroll(name, x0 + dx, y0 + dy, r0)
            px, py = true_orbit(itf, names)
            itf.apply_qmag_xyroll(name, x0 - dx, y0 - dy, r0)
            mx, my = true_orbit(itf, names)
            itf.apply_qmag_xyroll(name, x0, y0, r0)
            step = 2 * amplitude_um
        out.append(((px - mx) / step, (py - my) / step))
    return names, out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", help="SysID folder of the model (sim_gui_launcher.py or sim_bounded_sysid.py)")
    parser.add_argument("--out", default="", help="where the BBA sessions and bba_check.txt go (default FOLDER/bba_check)")
    parser.add_argument("--model-noise", action="store_true", help="jitter 0.1 and 10 um at every BPM, no table")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--jitter-subtracted", action="store_true",
                        help="also build R from the jitter-subtracted readings (jitter_subtract_sysid.py) and correct with it")
    args = parser.parse_args()
    folder = os.path.abspath(os.path.expanduser(args.folder))
    status = os.path.join(folder, "machine_status.pkl")
    if os.path.isfile(status) and datetime.fromtimestamp(os.path.getmtime(status)) < POLARITY_SINCE:
        print(f"WARNING: {folder} was taken before {POLARITY_SINCE:%Y-%m-%d}, when the corrector polarity of the model "
              "changed (machine-interfaces, InterfaceATF2_Ext_RFTrack.CORRECTOR_POLARITY): its corrector columns have "
              "the opposite sign of this model. Take the SysID again with tests/sim_gui_launcher.py.")
    if os.path.isfile(status) and datetime.fromtimestamp(os.path.getmtime(status)) < MOUNTED_BPM_SINCE:
        print(f"WARNING: {folder} was taken before {MOUNTED_BPM_SINCE:%Y-%m-%d %H:%M}, when the BPM on each mover started "
              "to move with it in the model (InterfaceATF2_Ext_RFTrack.apply_qmag_xyroll): in its mover columns the "
              "mover's own BPM reads about 0 instead of about -1. Take the SysID again with tests/sim_gui_launcher.py.")
    out = os.path.abspath(args.out or os.path.join(folder, "bba_check"))
    os.makedirs(out, exist_ok=True)
    lines = []

    def say(text=""):
        print(text)
        lines.append(text)

    print("Building the model (about 30 s)...")
    knob = quiet(simlib.calibrate_knob)
    itf = quiet(simlib.make_interface, 0.1, 0.01, 10, knob)
    real = None
    RESOLUTION["mm"] = 0.01
    if not args.model_noise and os.path.isfile(simlib.DEFAULT_NOISE_TABLE):
        real = quiet(simlib.RealNoise, itf, simlib.DEFAULT_NOISE_TABLE)
        RESOLUTION["mm"] = 0.0
    events = simlib.Events(itf, noise=real)
    events.jump_pending = events.stop_pending = events.dip_pending = False
    ideal = quiet(simlib.make_interface, 0.0, 0.0, 1, knob)  # for the noise-free R
    initial_corr = itf.get_correctors()
    initial_quads = itf.get_quadrupoles()

    from BBA_corrector_and_mover_GUI import MainWindow  # noqa: E402

    def reset(offsets):
        quiet(itf.set_correctors, list(initial_corr["names"]), np.asarray(initial_corr["bdes"], float))
        q = initial_quads
        for i, name in enumerate(q["names"]):
            x0, y0, r0 = (float(np.asarray(q[k], float)[i]) for k in ("xdes", "ydes", "rolldes"))
            if not np.isfinite(x0):
                continue
            dx, dy = offsets.get(str(name), (0.0, 0.0))
            now = itf.get_quadrupoles([str(name)])
            if (abs(float(np.asarray(now["xdes"], float)[0]) - (x0 + dx)) > 1e-9
                    or abs(float(np.asarray(now["ydes"], float)[0]) - (y0 + dy)) > 1e-9):  # moved by an earlier run
                quiet(itf.apply_qmag_xyroll, str(name), x0 + dx, y0 + dy, r0)

    def window(session, trajectory=folder, js=False):
        w = quiet(MainWindow, itf, session, start_state=itf.get_state())
        os.makedirs(session, exist_ok=True)
        w._session_dir = session  # what START (_save_machine_status) would make
        quiet(itf.get_state().save, filename=os.path.join(session, "machine_status.pkl"))
        w.log = lambda text: print(f"   [BBA] {text}") if ("Iteration" in text or "error" in text.lower()) else None
        w._data_dirs["traj"] = quiet(w._find_useful_files, trajectory)
        w.response_js_checkbox.setChecked(js)
        w._refresh_actuator_labels()
        with open(os.path.join(folder, "actuators.txt")) as file:
            wanted = {line.strip() for line in file if line.strip()}
        w.correctors_list.clearSelection()
        for i in range(w.correctors_list.count()):
            item = w.correctors_list.item(i)
            if item.text().split()[0] in wanted:
                item.setSelected(True)
        w.bpms_list.clearSelection()
        quiet(w._select_sysid_bpms)
        w.lineEdit.setText("0")          # trajectory hold
        w.lineEdit_2.setText("1")        # BPMs to zero
        w.lineEdit_3.setText("0")        # specific BPM
        w.lineEdit_4.setText("0.001")    # rcond
        w.lineEdit_5.setText(str(args.iterations))
        w.lineEdit_6.setText("0.4")      # gain
        w.lineEdit_beta.setText("0")
        w.triangular_checkbox.setChecked(False)
        w.subtract_jitter_checkbox.setChecked(False)
        w.max_horizontal_current_spinbox.setValue(0.46 * A_TO_GM)
        w.max_vertical_current_spinbox.setValue(0.74 * A_TO_GM)
        w.mover_range_x_spinbox.setValue(1000.0)
        w.mover_range_y_spinbox.setValue(1000.0)
        return w

    probe = window(os.path.join(out, "bba_probe"))
    acts, bpms_sel = probe._selected_actuators()
    measured_model = quiet(probe._build_model, acts, bpms_sel)
    bpms = list(measured_model["bpms"])
    columns = measured_model["columns"]
    say(f"SysID folder: {folder}")
    say(f"Model: RF-Track ATF2 Ext, QF7FF y {knob:+.1f} um; BPM noise "
        + ("of the 11/20 table (RealNoise)" if real is not None else "jitter 0.1, 10 um at every BPM"))
    say(f"R measured: {len(columns)} columns ({sum(k == 'corr' for k, *_ in columns)} corrector, "
        f"{sum(k == 'mover' for k, *_ in columns)} mover planes), {len(bpms)} BPMs, "
        f"{measured_model['kept']}/{len(measured_model['singular'])} singular values above rcond; "
        f"actuators left out: {', '.join(f'{n} ({why})' for n, why in measured_model['notes'].items()) or 'none'}")

    # the noise-free R of the same columns, in the units of the measured one
    names_all, truth = quiet(model_columns, ideal, columns)
    rows = [names_all.index(b) for b in bpms]
    true_rx = np.column_stack([tx[rows] for tx, _ty in truth])
    true_ry = np.column_stack([ty[rows] for _tx, ty in truth])
    ratio = np.linalg.norm(np.vstack([measured_model["Rx"], measured_model["Ry"]]), axis=0) / \
        np.maximum(np.linalg.norm(np.vstack([true_rx, true_ry]), axis=0), 1e-30)
    error = np.linalg.norm(np.vstack([measured_model["Rx"] - true_rx, measured_model["Ry"] - true_ry]), axis=0) / \
        np.maximum(np.linalg.norm(np.vstack([true_rx, true_ry]), axis=0), 1e-30)
    say(f"Measured against noise-free columns: |R measured| / |R model| median {np.median(ratio):.3f}; "
        f"column error |R measured - R model| / |R model|: median {np.median(error):.1%}, largest "
        f"{np.max(error):.0%} ({measured_model['labels'][int(np.argmax(error))]})")

    def column_error(model):
        cols = [columns.index(c) for c in model["columns"]]
        rows_m = [names_all.index(b) for b in model["bpms"]]
        tx = np.column_stack([truth[j][0][rows_m] for j in cols])
        ty = np.column_stack([truth[j][1][rows_m] for j in cols])
        norm = np.maximum(np.linalg.norm(np.vstack([tx, ty]), axis=0), 1e-30)
        return np.linalg.norm(np.vstack([model["Rx"] - tx, model["Ry"] - ty]), axis=0) / norm

    whiches = ["measured", "model"]
    js_folder = None
    if args.jitter_subtracted:
        import jitter_subtract_sysid  # noqa: E402
        js_folder = os.path.join(out, os.path.basename(folder) + "_jitter_subtracted")
        js_log = []
        jitter_subtract_sysid.subtract_folder(folder, js_folder, log=js_log.append)
        ratios = [float(line.split("before ")[1].split()[0]) for line in js_log if "after / before" in line
                  and line.split("before ")[1].split()[0] != "nan"]
        say(f"Jitter-subtracted readings: {js_folder}; cross-validated shot-to-shot std after / before, median over "
            f"the actuators {np.median(ratios):.2f} (from {min(ratios):.2f} to {max(ratios):.2f})")
        js_model = quiet(window(os.path.join(out, "bba_probe_js"), js_folder, True)._build_model, acts, bpms_sel)
        js_error = column_error(js_model)
        say(f"R from the jitter-subtracted readings: {len(js_model['columns'])} columns; column error median "
            f"{np.median(js_error):.1%}, largest {np.max(js_error):.0%} "
            f"({js_model['labels'][int(np.argmax(js_error))]}) (raw readings: median {np.median(error):.1%})")
        whiches.insert(1, "measured_js")

    rng = np.random.default_rng(args.seed)
    movers = sorted({name for kind, name, _p in columns if kind == "mover"})
    misaligned = {name: tuple(rng.normal(0.0, 100.0, 2)) for name in movers}
    summary = []
    for scenario, offsets in (("as measured", {}), ("misaligned", misaligned)):
        for which in whiches:
            reset(offsets)
            x0, y0 = true_orbit(itf, bpms)
            js = which == "measured_js"
            w = window(os.path.join(out, f"bba_{scenario.replace(' ', '_')}_{which}R"), js_folder if js else folder, js)
            if which == "model":
                built = w._build_model

                def ideal_model(actuators, bpms_selected, use_jitter=False, built=built):
                    m = built(actuators, bpms_selected, use_jitter)
                    rows_m = [names_all.index(b) for b in m["bpms"]]
                    cols = [columns.index(c) for c in m["columns"]]
                    m["Rx"] = np.column_stack([truth[j][0][rows_m] for j in cols])
                    m["Ry"] = np.column_stack([truth[j][1][rows_m] for j in cols])
                    return m

                w._build_model = ideal_model
            history = [(np.sqrt(np.mean(x0 ** 2)), np.sqrt(np.mean(y0 ** 2)), np.max(np.abs(x0)), np.max(np.abs(y0)))]
            original_apply = w._apply_settings

            def apply_and_track(*a, original_apply=original_apply, history=history):
                original_apply(*a)
                x, y = true_orbit(itf, bpms)
                history.append((np.sqrt(np.mean(x ** 2)), np.sqrt(np.mean(y ** 2)), np.max(np.abs(x)), np.max(np.abs(y))))

            w._apply_settings = apply_and_track
            t0 = time.time()
            error_text = ""
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    w._begin_run_record()
                    w._running = True
                    w._start_combined_correction(silent=True)
                    w._end_run_record("finished", "")
            except Exception as exc:  # report, do not hide
                error_text = f"stopped: {exc}"
            try:  # what the run record says about the readings R was built from
                import json
                with open(w._record_path()) as file:
                    recorded = json.load(file)
                readings = recorded.get("settings", recorded).get("response_readings")
                if readings is None:
                    readings = next((r.get("settings", {}).get("response_readings") for r in recorded.get("runs", [])
                                     if isinstance(r, dict)), None)
                error_text += f" [record: response_readings = {readings}]"
            except Exception as exc:
                error_text += f" [record not read: {exc}]"
            say(f"\n{scenario}, R {which}: {len(history) - 1} step(s) in {time.time() - t0:.0f} s {error_text}")
            say("   true orbit [um]     rms x    rms y    max x    max y")
            for i, (rx, ry, mx, my) in enumerate(history):
                say(f"   {'before' if i == 0 else f'after {i:2d}':<16} {rx * 1e3:8.1f} {ry * 1e3:8.1f} {mx * 1e3:8.1f} {my * 1e3:8.1f}")
            first, last = history[0], history[-1]
            summary.append((scenario, which, first, last, len(history) - 1))
    reset({})

    say("\nSummary (true orbit at the BBA BPMs, um: rms x / rms y, before -> after)")
    for scenario, which, first, last, steps in summary:
        say(f"   {scenario:<12} R {which:<11} {first[0] * 1e3:7.1f} / {first[1] * 1e3:7.1f}  ->  "
            f"{last[0] * 1e3:7.1f} / {last[1] * 1e3:7.1f}   ({steps} steps)")
    with open(os.path.join(out, "bba_check.txt"), "w") as file:
        file.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
