"""Open the combined SysID window on the RF-Track ATF2 Ext model, to try the response bounds by hand (2026-12-09).

What it sets up (the same model as tests/sim_bounded_sysid.py):
  - RF-Track ATF2 Ext, aligned, QF7FF moved in y so that MQD4BFF reads about -1.3 mm (as on the machine);
    10 shots per state; BPM noise BPM by BPM as in the 11/20 14:30-14:40 table
    (corrector-mover-bba-notes/bpm-noise/bpm-1450-1500.csv, see RealNoise in sim_bounded_sysid.py), or with
    --model-noise (or without that file) beam jitter 0.1 and BPM resolution 10 um at every BPM
  - a simulated DR ICT (BIM:DR:nparticles, about 0.29; near 0 while the beam is stopped)
  - the SysID window with the 24 BPMs, 6 correctors and 2 movers selected, Niter 1, first amplitude 0.136 G*m
    (= 10 mA) and 100 um, Corrector limit 68 G*m (= 5 A), noise shots 300 (short, for the simulation)
  - a second small window "Simulated beam" with buttons: stop the beam (readings jump around / read 0),
    bring it back, add a beam jump to the next recorded state, one ICT read near 0 with the beam there.
    Since 2026-12-10 evening the window has no jump / no-beam checks (only the 12/11 method): these events go into
    the data as they are, to see what the readings and the monitor show

Nothing here talks to the machine: the interface is the RF-Track model.
How to use it: corrector-mover-bba-notes/sysid-bounds-sim-howto.md

Run from system-identification/:
    ../venv/bin/python tests/sim_gui_launcher.py                       # window + injector panel
    ../venv/bin/python tests/sim_gui_launcher.py --auto-events         # + the jump at ZH7X '+' and beam stop at ZV10X '-'
                                                                       # (press 'Beam back' by hand)
    ../venv/bin/python tests/sim_gui_launcher.py --actuators FILE      # only the actuators of a selection file
                                                                       # (e.g. low_snr_actuators.txt), or 'all'
    ../venv/bin/python tests/sim_gui_launcher.py --model-noise         # 10 um at every BPM instead of the table
    ../venv/bin/python tests/sim_gui_launcher.py --selftest            # offscreen: presses START itself, prints a summary
The S/N share of 12/9, the jump / no-beam checks and the first amplitudes from an earlier folder are no longer in the
window (2026-12-10 evening); tests/sim_bounded_sysid.py still runs them without the window.
"""
import argparse
import glob
import json
import os
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402


def parse():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    parser.add_argument("--folder", default=os.path.expanduser(f"~/CERN-Flight_Simulator-Data/SIM_ATF2_Ext_bounds_{stamp}"),
                        help="SysID folder of this run (a new one by default; give an old one to resume it)")
    parser.add_argument("--jitter", type=float, default=0.1)
    parser.add_argument("--resolution", type=float, default=0.01,
                        help="BPM resolution [mm] (with the noise table: only for BPMs that have no value in it)")
    parser.add_argument("--noise-table", default="",
                        help="sigma table for the BPM noise of the model (default: the 11/20 14:30-14:40 table)")
    parser.add_argument("--model-noise", action="store_true",
                        help="no table: beam jitter --jitter and BPM resolution --resolution at every BPM")
    parser.add_argument("--shots", type=int, default=10, help="shots per state")
    parser.add_argument("--initial", type=float, default=0.136, help="first corrector amplitude [gauss*m] (0.136 = 10 mA)")
    parser.add_argument("--mover-initial", type=float, default=100.0, help="first mover amplitude [um]")
    parser.add_argument("--no-ma-rounding", action="store_true",
                        help="with --amps: the window does not round to whole mA (the behaviour before 2026-12-11)")
    parser.add_argument("--amps", action="store_true",
                        help="correctors in A as on the machine (2026-12-11): 13.6 gauss*m per A, the supply gives whole "
                             "mA and reads back in 1 mA steps, and set_correctors returns False when the readback is "
                             "not within 0.1 mA (as InterfaceATF2_Ext); --initial is still given in gauss*m")
    parser.add_argument("--noise-shots", type=int, default=100)
    parser.add_argument("--change-min", type=float, default=1.0, help="target of the largest downstream |dO| [mm]")
    parser.add_argument("--actuators", default="",
                        help="selection file as for 'Load actuators' (e.g. low_snr_actuators.txt of "
                             "pick_low_snr_actuators.py), or 'all'; default: 6 correctors and 2 movers")
    parser.add_argument("--no-orbit-offset", action="store_true", help="leave QF7FF at 0 (all readings near 0)")
    parser.add_argument("--offset-mm", type=float, default=-1.3,
                        help="QF7FF y is moved so that MQD4BFF reads this in y [mm] (the machine: -1.1 to -1.7)")
    parser.add_argument("--limit-on", choices=("reading", "change"), default="reading",
                        help="'BPM limit on' of the window: the reading itself or the change from the orbit before")
    parser.add_argument("--auto-events", action="store_true",
                        help="also add the events of the headless test: a jump at ZH7X '+', a one-read beam dip at "
                             "ZH8X '+', a beam stop at ZV10X '-'")
    parser.add_argument("--beam-off", choices=("scatter", "zeros"), default="scatter",
                        help="what the BPMs read during the automatic beam stop")
    parser.add_argument("--plot-window", action="store_true",
                        help="open the monitor plot in its own window at the start (for a small screen)")
    parser.add_argument("--retake", action="store_true",
                        help="with --selftest: --folder is a data folder of an earlier run (with _dO1mm); the script "
                             "presses 'Retake skipped actuators' (Yes in the list) instead of START")
    parser.add_argument("--selftest", action="store_true",
                        help="offscreen: START pressed by the script; prints a summary (no automatic events unless "
                             "--auto-events is given)")
    parser.add_argument("--timeout", type=float, default=1200.0, help="selftest: give up after this many seconds")
    return parser.parse_args()


def fake_amp_supplies(itf, gm_per_a, step=1e-3, check=1e-4):
    """The correctors of the model as the ATF2 supplies (2026-12-11): set and read in A; the supply gives the nearest
    whole mA and reads back in 1 mA steps; set_correctors returns False when a readback is more than 0.1 mA from the
    request (InterfaceATF2_Ext after its 3 tries). get_state uses these too, so the states are in A."""
    model_get, model_set = itf.get_correctors, itf.set_correctors

    def get_correctors(names=None):
        c = model_get(names) if names is not None else model_get()
        bdes = np.asarray(c["bdes"], float) / gm_per_a
        return dict(c, bdes=bdes, bact=np.round(bdes / step) * step)

    def set_correctors(names, values):
        names = [names] if isinstance(names, str) else list(names)
        values = np.atleast_1d(np.asarray(values, float))
        supplied = np.round(values / step) * step
        model_set(names, supplied * gm_per_a)
        return bool(np.all(np.abs(supplied - values) <= check + 1e-12))

    itf.get_correctors, itf.set_correctors = get_correctors, set_correctors


def main():
    args = parse()
    if args.selftest:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    try:
        from PyQt6.QtCore import Qt, QTimer
        exact = Qt.MatchFlag.MatchExactly
        from PyQt6.QtWidgets import (QApplication, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
                                     QWidget)
    except ImportError:
        from PyQt5.QtCore import Qt, QTimer
        exact = Qt.MatchExactly
        from PyQt5.QtWidgets import (QApplication, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
                                     QWidget)
    app = QApplication.instance() or QApplication(sys.argv)
    had_platform = "QT_QPA_PLATFORM" in os.environ
    import sim_bounded_sysid as simlib  # the model and its helpers (its offscreen default is not used here)
    if not had_platform:
        os.environ.pop("QT_QPA_PLATFORM", None)
    import SysID_corrector_and_mover_GUI as gui

    # --- the model -------------------------------------------------------------------------------
    print("Building the RF-Track ATF2 Ext model (about 10 s)...")
    knob = 0.0 if args.no_orbit_offset else simlib.calibrate_knob(args.offset_mm)
    itf = simlib.make_interface(args.jitter, args.resolution, args.shots, knob)
    table = "" if args.model_noise else (args.noise_table or simlib.DEFAULT_NOISE_TABLE)
    real = None
    if table and os.path.isfile(table):
        print("Setting the BPM noise of the model to the table (about 10 s)...")
        real = simlib.RealNoise(itf, table, default_mm=args.resolution)
        for line in real.report(simlib.BPMS):
            print(line)
    else:
        if table:
            print(f"No noise table at {table}: the model noise is used")
        print(f"BPM noise: beam jitter {args.jitter}, BPM resolution {args.resolution * 1e3:g} um at every BPM")
    orbit = simlib.mean_orbit(itf, simlib.BPMS)
    i = simlib.BPMS.index("MQD4BFF")
    print(f"QF7FF y {knob:+.1f} um: MQD4BFF reads x {orbit['x'][i]:+.3f}, y {orbit['y'][i]:+.3f} mm; "
          f"largest |reading| {max(np.max(np.abs(orbit['x'])), np.max(np.abs(orbit['y']))):.3f} mm")

    class Injector(simlib.Events):
        """Beam stop / beam back / one jump on demand; with auto, also the two events of the headless test."""

        def __init__(self, interface, auto, mode, noise=None):
            super().__init__(interface, mode, noise=noise)
            self.jump_pending = self.stop_pending = self.dip_pending = bool(auto)
            self.jump_next = False

        def get_bpms(self, names=None):
            b = super().get_bpms(names)
            if self.jump_next and not self.beam_off and len(b["x"]) >= 10:
                self.jump_next = False
                x, y = np.array(b["x"], float), np.array(b["y"], float)
                x[5:] += 1.5
                y[5:] += 0.8
                b = dict(b, x=x, y=y)
                self.log.append(f"beam jump added to a state with {len(x)} shots (shots 6-: x +1.5 mm, y +0.8 mm)")
            return b

    events = Injector(itf, args.auto_events, args.beam_off, noise=real)
    if args.amps:
        fake_amp_supplies(itf, simlib.GM_PER_A)

    # --- the SysID window, filled in --------------------------------------------------------------
    if args.selftest:
        def note(kind):
            return staticmethod(lambda parent, title, text, *a, **k: print(f"[{kind}] {title}: {text}"))
        QMessageBox.warning, QMessageBox.information, QMessageBox.critical = note("warning"), note("info"), note("error")
    window = gui.MainWindow(itf, args.folder)
    window.working_directory_input.setText(args.folder)
    window.nsamples_input.setText(str(args.shots))
    window.niter_number.setText("1")
    window.initial_hkick_settings.setText(f"{args.initial:g}")
    window.initial_vkick_settings.setText(f"{args.initial:g}")
    window.mover_initial_x_input.setText(f"{args.mover_initial:g}")
    window.mover_initial_y_input.setText(f"{args.mover_initial:g}")
    window.corrector_limit_spinbox.setValue(5.0 * simlib.GM_PER_A)
    if args.amps and args.no_ma_rounding:
        gui.CORRECTOR_STEP_A = 0.0
        print("Whole-mA rounding of the window switched off (--no-ma-rounding): the behaviour before 2026-12-11")
    if args.amps:
        window.corrs_unit = "A"
        window.initial_hkick_settings.setText(f"{args.initial / simlib.GM_PER_A:g}")
        window.initial_vkick_settings.setText(f"{args.initial / simlib.GM_PER_A:g}")
        window.corrector_limit_spinbox.setValue(5.0)
        print(f"Correctors in A (fake supplies: whole mA, readback in 1 mA steps, check 0.1 mA); first amplitude "
              f"{args.initial / simlib.GM_PER_A:g} A")
    window.noise_shots_spinbox.setValue(args.noise_shots)
    window.change_min_spinbox.setValue(args.change_min)
    window.limit_on_combo.setCurrentIndex(window.limit_on_combo.findData(args.limit_on))
    wanted = simlib.CORRECTORS + simlib.MOVERS
    if args.actuators == "all":
        wanted = [window.correctors_list.item(i).text() for i in range(window.correctors_list.count())]
    elif args.actuators:
        offered = {window.correctors_list.item(i).text(): window.correctors_list.item(i)
                   for i in range(window.correctors_list.count())}
        wanted, ignored = gui.match_selection(gui.read_selection_file(os.path.expanduser(args.actuators)), offered,
                                              window.mover_names, getattr(itf, "quadrupoles", None) or [])
        if ignored:
            print(f"Not in this window: {', '.join(ignored)}")
        if not wanted:
            sys.exit(f"no actuator of this window in {args.actuators}")
    for widget, names in ((window.correctors_list, wanted), (window.bpms_list, simlib.BPMS)):
        widget.clearSelection()
        for name in names:
            for item in widget.findItems(name, exact):
                item.setSelected(True)
    chosen = [item.text() for item in window.correctors_list.selectedItems()]
    print(f"Selected: {len(chosen)} actuators ({', '.join(chosen)}), "
          f"{len(window.bpms_list.selectedItems())} BPMs; folder {args.folder}")
    screen = app.primaryScreen().availableGeometry() if app.primaryScreen() is not None else None
    if screen is not None and not args.selftest:
        window.resize(min(1500, screen.width()), min(1000, screen.height()))
    else:
        window.resize(1500, 1000)
    window.show()
    if args.plot_window:
        window._open_live_plot_window()

    # --- the injector panel -------------------------------------------------------------------------
    panel = QWidget()
    panel.setWindowTitle("Simulated beam (RF-Track) - injector")
    layout = QVBoxLayout(panel)
    status = QLabel()
    layout.addWidget(status)

    def stop_beam(mode):
        events.beam_off_mode, events.beam_off = mode, True
        events.log.append(f"beam stopped by hand ({'readings jump around' if mode == 'scatter' else 'readings 0'})")

    def beam_back():
        events.beam_off = False
        events.log.append("beam back (press RESUME in the SysID window if it paused)")

    def arm_jump():
        events.jump_next = True
        events.log.append("jump armed: added to the next state read with 10 or more shots")

    def ict_glitch():
        events.ict_glitch_reads = 1
        events.log.append(f"the next read of the ICT {simlib.SIM_ICT} gives -0.003 (beam there, as on 11/19 18:06)")

    for text, action in (("Stop beam: readings jump around (expected on the machine)", lambda: stop_beam("scatter")),
                         ("Stop beam: readings 0", lambda: stop_beam("zeros")),
                         ("Beam back", beam_back),
                         ("Beam jump in the next recorded state", arm_jump),
                         ("ICT reads near 0 once (beam there)", ict_glitch)):
        button = QPushButton(text)
        button.clicked.connect(action)
        layout.addWidget(button)
    layout.addWidget(QLabel("After 'Beam back', press RESUME in the SysID window.\n"
                            + ("Automatic events: jump at ZH7X '+', beam stop at ZV10X '-'." if args.auto_events
                               else "No automatic events (start with --auto-events for the two of the headless test).")))
    log_view = QPlainTextEdit()
    log_view.setReadOnly(True)
    layout.addWidget(log_view, 1)
    panel.resize(460, 420)
    if screen is not None and not args.selftest:
        panel.move(screen.right() - 470, screen.top() + 40)
    panel.show()
    shown = [0]

    def refresh():
        state = ("OFF, readings jump around" if events.beam_off_mode == "scatter" else "OFF, readings 0") \
            if events.beam_off else "on"
        status.setText(f"Beam: {state}    jump armed: {'yes' if events.jump_next else 'no'}")
        for line in events.log[shown[0]:]:
            log_view.appendPlainText(f"{time.strftime('%H:%M:%S')}  {line}")
            print(f"[injector] {line}")
        shown[0] = len(events.log)

    timer = QTimer()
    timer.timeout.connect(refresh)
    timer.start(300)
    refresh()

    # --- selftest: the script plays the operator --------------------------------------------------------
    if args.selftest:
        t0 = time.time()
        state = {"started": False, "pauses": 0, "code": 1}

        def operator():
            if not state["started"]:
                state["started"] = True
                if args.retake:
                    print(f"[selftest] 'Retake skipped actuators' pressed, Yes: "
                          f"{', '.join(s[0] for s in window._skipped_in_folder()) or 'none skipped'}")
                    window._start_retake()
                else:
                    print("[selftest] START pressed")
                    window.start_button.click()
                return
            worker = window.worker
            if worker is not None and getattr(worker, "paused", False) and getattr(worker, "running", True):
                state["pauses"] += 1
                if state["pauses"] > 5:
                    print("[selftest] more than 5 pauses: STOP pressed")
                    window.stop_button.click()
                    return
                beam_back()
                print("[selftest] beam back, RESUME pressed")
                window.resume_button.click()
                return
            if window.thread is None and window.worker is None:
                refresh()
                folder = os.path.expanduser(window.working_directory_input.text().strip())  # with _dO1mm or _SN<lower bound>
                window.grab().save(os.path.join(folder, "selftest_window.png"))
                panel.grab().save(os.path.join(folder, "selftest_injector.png"))
                state["code"] = summary(folder, events, time.time() - t0, chosen, window.mover_names)
                app.quit()
            elif time.time() - t0 > args.timeout:
                print(f"[selftest] no end after {args.timeout:.0f} s: STOP pressed")
                window.stop_button.click()

        driver = QTimer()
        driver.timeout.connect(operator)
        driver.start(1000)
        app.exec()
        return state["code"]
    return app.exec()


def summary(folder, events, seconds, chosen=(), movers=()):
    """Print what the run left in the folder; 0 when every actuator was judged and only accepted pairs are left."""
    record_file = os.path.join(folder, "sysid_settings.json")
    if not os.path.isfile(record_file):
        print(f"[selftest] no {record_file}")
        return 1
    record = json.load(open(record_file))
    decisions = record.get("decisions") or {}
    print(f"\n[selftest] finished in {seconds:.0f} s; folder {folder}")
    for label, info in decisions.items():
        print(f"   {label:12s} {info.get('decision', ''):32s} tries {info.get('attempts', '')}  "
              f"amplitude {float(info.get('amplitude') or 0):.4g}  {info.get('reason', '')[:70]}")
    data = sorted(os.path.basename(p) for p in glob.glob(os.path.join(folder, "DATA_*.pkl")))
    rejected = sorted(os.path.basename(p) for p in glob.glob(os.path.join(folder, "rejected_pairs", "*.pkl")))
    accepted = [label for label, info in decisions.items() if str(info.get("decision", "")).startswith("accepted")]
    kinds = [e.get("kind") for e in record.get("events") or []]
    print(f"   DATA files {len(data)} (2 x accepted {2 * len(accepted)}); rejected_pairs/: {', '.join(rejected) or 'none'}")
    print(f"   events in the record: {', '.join(sorted(set(k for k in kinds if k)))}")
    print(f"   injector: {' | '.join(events.log)}")
    final = [label for label, info in decisions.items() if info.get("final")]
    skipped = [label for label in final if label not in accepted]
    # the window measures the movers in x and y and the H/V correctors (Z...); it leaves out IPKICK and the like
    planes = sum(2 if name in movers else 1 for name in chosen if name in movers or name.upper().startswith("Z")) or 10
    ok = len(decisions) == planes and len(final) == planes and len(data) == 2 * len(accepted)
    kept = [label for label, info in decisions.items() if info.get("decision") == "accepted: below the target, kept"]
    print(f"[selftest] {'OK' if ok else 'NOT OK'}: {len(final)} of {planes} judged ({len(accepted)} accepted"
          + (f", {len(kept)} of them kept below the target" if kept else "")
          + (f"; skipped {', '.join(skipped)}" if skipped else "")
          + "), only accepted pairs left in the folder")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
