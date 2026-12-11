"""Open the combined BBA window (correctors + movers) on the RF-Track ATF2 Ext model, to try it by hand (2026-12-10).

Nothing here talks to the machine: the interface is the RF-Track model.

  model      the one of the SysID simulation (sim_gui_launcher.py, sim_bounded_sysid.make_interface): RF-Track
             ATF2 Ext, aligned, QF7FF moved in y so that MQD4BFF reads about -1.3 mm; 10 shots per reading;
             BPM noise of the 11/20 14:30-14:40 table (RealNoise), or with --model-noise jitter 0.1 and 10 um
  R          Trajectory data, one of
               (default)          the noise-free response of this model ("model R", what a perfect SysID would
                                  give), written to <session>/model_response/orbit for the actuators and BPMs
                                  of --like (default: the 11/20 SysID folder, if it is on this computer)
               --trajectory DIR   a SysID folder taken on this model (sim_gui_launcher.py) on or after
                                  2026-12-10: the corrector polarity of the model changed that day, so the
                                  corrector columns of an older folder have the opposite sign
  start      the orbit as built (QF7FF offset); with --misalign every mover in R is also offset by a random
             100 um rms in x and y (fixed seed), to start from another orbit than the one R was taken on
  window     the 11/20 BBA settings (as tests/sim_bba_from_sysid.py): BPMs to zero 1, gain 0.4, rcond 0.001,
             10 iterations, Triangular off (--triangular: on), corrector limits 0.46 / 0.74 A (x 13.6 gauss*m per A),
             movers 1000 um, jitter subtraction off; the actuators of the folder selected, its BPMs selected
  panel      a second small window "Simulated machine": the true orbit (noise-free reading of the model) at the
             selected BPMs, and a button that puts the model back to the start orbit

How to use it: corrector-mover-bba-notes/sysid-bounds-sim-howto.md (BBA の窓をシミュレーションで開く).

Run from system-identification/:
    ../venv/bin/python tests/sim_bba_gui_launcher.py                    # model R, 11/20 actuators and BPMs
    ../venv/bin/python tests/sim_bba_gui_launcher.py --misalign         # start with the movers offset 100 um rms
    ../venv/bin/python tests/sim_bba_gui_launcher.py --trajectory DIR   # R from a SysID folder of the model
                                                                        # (only S/N >= 3; --snr-cut 0 = all)
    ../venv/bin/python tests/sim_bba_gui_launcher.py --model-noise      # jitter 0.1 and 10 um instead of the table
    ../venv/bin/python tests/sim_bba_gui_launcher.py --triangular       # "Force triangular matrix" on: the corrector
                                                                        # columns are 0 at the BPMs upstream
    ../venv/bin/python tests/sim_bba_gui_launcher.py --selftest         # offscreen: one correction, then quit
"""
import argparse
import contextlib
import io
import os
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
FSF = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(FSF, "beam-based-alignment"))

import numpy as np  # noqa: E402

DEFAULT_LIKE = os.path.join(FSF, "CERN-Flight_Simulator-Data", "ATF2_Ext_20261120_110726_KickerQM_Orbit")
POLARITY_SINCE = datetime(2026, 12, 10)  # corrector polarity of the model (machine-interfaces, CORRECTOR_POLARITY)
MOUNTED_BPM_SINCE = datetime(2026, 12, 10, 13, 0)  # the BPM on each mover moves with it in the model (machine-interfaces)


def parse():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--trajectory", default="", help="SysID folder of the model to build R from (default: model R)")
    parser.add_argument("--like", default=DEFAULT_LIKE,
                        help="folder whose actuators.txt and bpms.txt are used for the model R (default: 11/20 SysID)")
    parser.add_argument("--misalign", action="store_true", help="offset every mover in R by a random 100 um rms")
    parser.add_argument("--misalign-um", type=float, default=100.0)
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--model-noise", action="store_true", help="jitter 0.1 and 10 um at every BPM, no table")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--sextupoles-on", action="store_true",
                        help="untick 'FF sextupoles off during BBA' (2026-12-11): the sextupoles of the model stay as "
                             "they are during the correction (default: off during BBA, set back at the end)")
    parser.add_argument("--triangular", action="store_true",
                        help="tick 'Force triangular matrix' (corrector columns 0 upstream of the corrector; the mover "
                             "columns are cut that way in any case, keeping the mover's own BPM)")
    parser.add_argument("--snr-cut", type=float, default=None,
                        help="keep only the responses with S/N >= this (default 3 with --trajectory; 0 = all; the "
                             "model R is noise-free, so off there)")
    parser.add_argument("--snr-noise", default="", help="sigma table for the S/N (default: the one the SysID used)")
    parser.add_argument("--session", default="", help="session folder (default ~/CERN-Flight_Simulator-Data/"
                                                      "BBA_KickerQM_ATF2_Ext_RFT_<time>_session_settings)")
    parser.add_argument("--selftest", action="store_true", help="offscreen: one correction with --iterations, then quit")
    return parser.parse_args()


ARGS = parse()
if ARGS.selftest:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

try:
    from PyQt6.QtCore import Qt  # noqa: E402
    from PyQt6.QtWidgets import (QApplication, QLabel, QMessageBox, QPushButton, QTabWidget, QVBoxLayout,  # noqa: E402
                                 QWidget)
except ImportError:
    from PyQt5.QtCore import Qt  # noqa: E402
    from PyQt5.QtWidgets import (QApplication, QLabel, QMessageBox, QPushButton, QTabWidget, QVBoxLayout,  # noqa: E402
                                 QWidget)

APP = QApplication.instance() or QApplication(sys.argv)
if ARGS.selftest:
    for _kind in ("information", "warning", "critical"):
        setattr(QMessageBox, _kind, staticmethod(lambda parent, title, text, *a, **k: print(f"[{title}] {text}")))
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

import sim_bounded_sysid as simlib  # noqa: E402

A_TO_GM = simlib.GM_PER_A


def quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args, **kwargs)


def read_names(path):
    with open(path) as file:
        return [line.split()[0] for line in file if line.strip() and not line.lstrip().startswith("#")]


class TrueOrbit:
    """Noise-free reading of the model as it is set now (jitter off, one shot, no BPM noise)."""

    def __init__(self, itf, resolution_mm):
        self.itf = itf
        self.resolution_mm = resolution_mm

    def read(self, names):
        itf = self.itf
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
            itf.lattice.set_bpm_resolution(self.resolution_mm)
        return x, y


def folder_date(folder):
    """Time the folder's machine_status.pkl was written (when the SysID started)."""
    path = os.path.join(folder, "machine_status.pkl")
    return datetime.fromtimestamp(os.path.getmtime(path)) if os.path.isfile(path) else None


def main():
    args = ARGS
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    session = os.path.abspath(os.path.expanduser(args.session or os.path.join(
        "~/CERN-Flight_Simulator-Data", f"BBA_KickerQM_ATF2_Ext_RFT_{stamp}_session_settings")))
    if args.trajectory:
        trajectory = os.path.abspath(os.path.expanduser(args.trajectory))
        when = folder_date(trajectory)
        if when is not None and when < POLARITY_SINCE:
            print(f"WARNING: {trajectory} was taken on {when:%Y-%m-%d %H:%M}, before the corrector polarity of the "
                  f"model changed ({POLARITY_SINCE:%Y-%m-%d}). Its corrector columns have the opposite sign of this "
                  f"model: take the SysID again with tests/sim_gui_launcher.py, or use the model R (no --trajectory).")
        if when is not None and when < MOUNTED_BPM_SINCE:
            print(f"WARNING: {trajectory} was taken on {when:%Y-%m-%d %H:%M}, before the BPM on each mover moved with it "
                  f"in the model ({MOUNTED_BPM_SINCE:%Y-%m-%d %H:%M}). In its mover columns the mover's own BPM reads "
                  f"about 0 instead of about -1: take the SysID again, or use the model R (no --trajectory).")
        actuators_file = os.path.join(trajectory, "actuators.txt")
    else:
        like = os.path.abspath(os.path.expanduser(args.like))
        actuators_file = os.path.join(like, "actuators.txt")
        if not os.path.isfile(actuators_file) or not os.path.isfile(os.path.join(like, "bpms.txt")):
            raise SystemExit(f"No actuators.txt and bpms.txt in {like}: give --like FOLDER or --trajectory DIR.")

    print("Building the model (about 30 s)...")
    knob = quiet(simlib.calibrate_knob)
    itf = quiet(simlib.make_interface, 0.1, 0.01, 10, knob)
    real = None
    resolution = 0.01
    if not args.model_noise and os.path.isfile(simlib.DEFAULT_NOISE_TABLE):
        real = quiet(simlib.RealNoise, itf, simlib.DEFAULT_NOISE_TABLE)
        resolution = 0.0
    events = simlib.Events(itf, noise=real)
    events.jump_pending = events.stop_pending = events.dip_pending = False  # no injected events here
    truth = TrueOrbit(itf, resolution)
    print(f"Model: RF-Track ATF2 Ext, aligned, QF7FF y {knob:+.1f} um; BPM noise "
          + ("of the 11/20 table (RealNoise)" if real is not None else "jitter 0.1, 10 um at every BPM"))

    if not args.trajectory:  # model R from a noise-free copy of the same model
        from beam_based_alignment.BBA_helpers.ModelResponse import write_model_response, write_readme  # noqa: E402
        ideal = quiet(simlib.make_interface, 0.0, 0.0, 1, knob)
        wanted = read_names(actuators_file)
        corrector_names = {str(n) for n in ideal.corrs}
        mover_names = set(ideal.quadrupoles)
        correctors = [n for n in wanted if n in corrector_names]
        movers = [n for n in wanted if n in mover_names and n not in corrector_names]
        bpms = read_names(os.path.join(like, "bpms.txt"))
        base = os.path.join(session, "model_response")
        trajectory = os.path.join(base, "orbit")
        print(f"Model R: {len(correctors)} correctors (+/-0.136 gauss*m = 10 mA), {len(movers)} movers (+/-100 um), "
              f"{len(bpms)} BPMs, from {like} (about 1 min)...")
        written = quiet(write_model_response, ideal, correctors, bpms, trajectory, 0.136, movers=movers,
                        mover_step_um=100.0)
        quiet(write_readme, base, "ATF2_Ext_RFT", ideal, 0.136, "gauss*m", written,
              movers=[m for m in movers if m in written], mover_step_um=100.0,
              extra=[f"Actuators and BPMs from: {like}", "Model of tests/sim_bba_gui_launcher.py (aligned, "
                     f"QF7FF y {knob:+.1f} um), noise-free", "Made by: system-identification/tests/sim_bba_gui_launcher.py"],
              noise="noise-free")
        print(f"Model R written: {trajectory}")

    actuators = read_names(os.path.join(trajectory, "actuators.txt")) if os.path.isfile(
        os.path.join(trajectory, "actuators.txt")) else read_names(actuators_file)
    quads = itf.get_quadrupoles()
    start = {str(n): (float(x), float(y), float(r)) for n, x, y, r in
             zip(quads["names"], np.ravel(quads["xdes"]), np.ravel(quads["ydes"]), np.ravel(quads["rolldes"]))
             if np.isfinite(float(x))}
    movers_in_r = [n for n in actuators if n in start]
    offsets = {}
    if args.misalign:
        rng = np.random.default_rng(args.seed)
        offsets = {name: tuple(rng.normal(0.0, args.misalign_um, 2)) for name in sorted(set(movers_in_r))}
    start_corr = itf.get_correctors()

    def back_to_start():
        quiet(itf.set_correctors, list(start_corr["names"]), np.asarray(start_corr["bdes"], float))
        for name, (x0, y0, r0) in start.items():
            dx, dy = offsets.get(name, (0.0, 0.0))
            now = itf.get_quadrupoles([name])
            if (abs(float(np.ravel(now["xdes"])[0]) - (x0 + dx)) > 1e-9
                    or abs(float(np.ravel(now["ydes"])[0]) - (y0 + dy)) > 1e-9):
                quiet(itf.apply_qmag_xyroll, name, x0 + dx, y0 + dy, r0)

    back_to_start()
    if offsets:
        print(f"Start: {len(offsets)} movers offset by a random {args.misalign_um:g} um rms (seed {args.seed})")

    from BBA_corrector_and_mover_GUI import MainWindow  # noqa: E402
    os.makedirs(os.path.dirname(session), exist_ok=True)
    w = quiet(MainWindow, itf, session, start_state=itf.get_state())
    w._load_data_folder("traj", trajectory, w.trajectory_response_3)
    w._refresh_actuator_labels()
    wanted = set(actuators)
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
    w.triangular_checkbox.setChecked(bool(args.triangular))
    w.sextupoles_off_checkbox.setChecked(not args.sextupoles_on)
    w.subtract_jitter_checkbox.setChecked(False)
    w.max_horizontal_current_spinbox.setValue(0.46 * A_TO_GM)
    w.max_vertical_current_spinbox.setValue(0.74 * A_TO_GM)
    w.mover_range_x_spinbox.setValue(1000.0)
    w.mover_range_y_spinbox.setValue(1000.0)
    snr_cut = args.snr_cut if args.snr_cut is not None else (3.0 if args.trajectory else 0.0)
    w.snr_cut_checkbox.setChecked(snr_cut > 0)
    if snr_cut > 0:
        w.snr_cut_spinbox.setValue(snr_cut)
    w.snr_noise_input.setText(args.snr_noise)
    print("R: " + (f"only responses with S/N >= {snr_cut:g}" if snr_cut > 0 else "all responses")
          + f"; Triangular {'on' if args.triangular else 'off'}; sextupoles "
          + ("as they are during BBA" if args.sextupoles_on else "off during BBA"))
    w.setWindowTitle(w.windowTitle() + "  [SIMULATION: RF-Track model]")
    selected_bpms = [str(w.bpms_list.item(i).data(Qt.ItemDataRole.UserRole))
                     for i in range(w.bpms_list.count()) if w.bpms_list.item(i).isSelected()]
    bpm_names = [n for n in selected_bpms if n in itf.bpms] or read_names(os.path.join(trajectory, "bpms.txt"))

    def orbit_text():
        x, y = truth.read(bpm_names)
        rms = lambda v: np.sqrt(np.mean(v ** 2)) * 1e3  # noqa: E731
        return (f"True orbit at the {len(bpm_names)} BBA BPMs (noise-free) [um]\n"
                f"   rms x {rms(x):7.1f}   rms y {rms(y):7.1f}\n"
                f"   max x {np.max(np.abs(x)) * 1e3:7.1f}   max y {np.max(np.abs(y)) * 1e3:7.1f}")

    x0, y0 = truth.read(bpm_names)
    print(f"R: {trajectory}\nSession: {session}\n" + orbit_text())

    if args.selftest:
        w._session_dir = session  # what START (_save_machine_status) makes
        os.makedirs(session, exist_ok=True)
        quiet(itf.get_state().save, filename=os.path.join(session, "machine_status.pkl"))
        t0 = time.time()
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            w._begin_run_record()
            w._running = True
            w._sextupoles_to_restore = None
            w._switch_off_sextupoles_checked()   # as _start_correction (2026-12-11)
            try:
                w._start_combined_correction(silent=True)
            finally:
                still_off = bool(w._sextupoles_to_restore)
                before_back = orbit_text() if still_off else ""
                w._set_back_sextupoles()
            w._end_run_record("finished", "")
        for line in captured.getvalue().splitlines():  # what the window logged about R
            if any(key in line for key in ("S/N", "elements", "Combined matrix", "BPMs left out", "kept=",
                                           "All responses", "Sextupoles", "sextupoles")):
                print("  " + line.strip())
        w.resize(1470, 900)
        from_box = w.sextupoles_off_checkbox  # show the tab that holds the options
        for tabs in w.findChildren(QTabWidget):
            for i in range(tabs.count()):
                if tabs.widget(i).isAncestorOf(from_box):
                    tabs.setCurrentIndex(i)
        w.grab().save(os.path.join(session, "bba_window_selftest.png"))  # the options as a 1470 px screen shows them
        if before_back:
            print("After the correction, sextupoles still off:\n" + before_back)
            print("After the sextupoles were set back:")
        print(f"Selftest: {args.iterations} iteration(s) in {time.time() - t0:.0f} s\n" + orbit_text())
        return 0

    panel = QWidget()
    panel.setWindowTitle("Simulated machine (RF-Track model)")
    layout = QVBoxLayout(panel)
    label = QLabel(orbit_text())
    label.setStyleSheet("font-family: Menlo, monospace;")
    layout.addWidget(label)
    read = QPushButton("Read the true orbit")
    read.clicked.connect(lambda: label.setText(orbit_text()))
    layout.addWidget(read)
    reset = QPushButton("Back to the start orbit (correctors and movers)")

    def do_reset():
        back_to_start()
        label.setText(orbit_text())

    reset.clicked.connect(do_reset)
    layout.addWidget(reset)
    note = QLabel("R: " + ("model R (noise-free)" if not args.trajectory else trajectory)
                  + ("\nStart: movers offset %g um rms" % args.misalign_um if offsets else "\nStart: as built"))
    layout.addWidget(note)
    w.show()
    panel.show()
    return APP.exec()


if __name__ == "__main__":
    sys.exit(main())
