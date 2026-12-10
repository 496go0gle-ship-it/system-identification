"""Open the combined SysID window offscreen and go through the response-bounds parts of it (2026-12-09).

  - only the fields of the 12/11 method are in the window (2026-12-10 evening) and they give its BoundsSettings
    (1 mm, kept below the target, no jump / no-beam checks; check_frozen off in simulation)
  - the record of a simulated run is read back into the controls, with the decisions summary
  - a change of the live target while a worker exists reaches the worker
  - the monitor plot is drawn for a first try and for an accepted pair (PNG files)
  - the no-beam message changes the window title (kept for the worker code; not raised on 12/11)

Run from system-identification/ with a 1 mm folder of tests/sim_gui_launcher.py --actuators all:
    QT_QPA_PLATFORM=offscreen ../venv/bin/python tests/gui_bounds_check.py SIM_FOLDER OUT_DIR
"""
import glob
import json
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np  # noqa: E402

try:
    from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402
except ImportError:
    from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

APP = QApplication.instance() or QApplication([])

from machine_interfaces.Backend.State import State  # noqa: E402
from machine_interfaces_atf2.InterfaceATF2_Ext_RFTrack import InterfaceATF2_Ext_RFTrack  # noqa: E402
import SysID_corrector_and_mover_GUI as gui  # noqa: E402
from system_identification import amplitude_bounds as ab  # noqa: E402


def main(sim_folder, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    messages = []
    QMessageBox.warning = staticmethod(lambda parent, title, text, *a, **k: messages.append((title, text)))
    QMessageBox.information = staticmethod(lambda parent, title, text, *a, **k: messages.append((title, text)))
    QMessageBox.critical = staticmethod(lambda parent, title, text, *a, **k: messages.append((title, text)))
    itf = InterfaceATF2_Ext_RFTrack(jitter=0.0, bpm_resolution=0.0, nsamples=10)
    window = gui.MainWindow(itf, os.path.join(out_dir, "unused"))
    window.resize(1500, 1000)
    window.show()
    APP.processEvents()
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(f"{'OK ' if ok else 'BAD'} {name}" + (f": {detail}" if detail else ""))

    # 2026-12-10 evening: only the 12/11 method is in the window
    check("bounds panel present", hasattr(window, "bounds_group"))
    gone = [name for name in ("bounds_checkbox", "criterion_combo", "snr_min_spinbox", "fraction_spinbox",
                              "keep_at_limit_checkbox", "max_raise_spinbox", "jump_upstream_spinbox", "jump_sigma_spinbox",
                              "beam_fraction_spinbox", "beam_scatter_spinbox", "beam_retakes_spinbox", "noise_max_spinbox",
                              "noise_end_checkbox", "noise_file_input", "retry_skipped_checkbox", "ict_checkbox",
                              "reference_folder_input") if hasattr(window, name)]
    check("controls of the rules not used on 12/11 are not in the window", not gone, ", ".join(gone))
    labels = [w.text() for w in window.bounds_group.findChildren(gui.QLabel)]
    check("fields left: target, raise, tries, reading limit, margin, probe, limits, noise shots",
          all(any(text in label for label in labels) for text in
              ("Accept at max downstream |dO|", "Raise per try at most", "Tries per actuator", "BPM limit [",
               "BPM limit on", "Margin to the limit", "Probe shots", "Corrector |setting| limit", "Mover |position| limit",
               "Noise at START: shots")), " | ".join(labels))
    check("corrector limit default (unit not A -> 0)", window.corrector_limit_spinbox.value() == 0.0,
          f"unit {window.corrs_unit!r}, limit {window.corrector_limit_spinbox.value()}")
    ok = window._read_bounds_settings()
    s = window._bounds_settings
    check("settings: 1 mm, kept below the target, no jump / no-beam / ICT, S/N line 3, sigma measured at START",
          ok is True and isinstance(s, ab.BoundsSettings) and s.criterion == ab.CRITERION_CHANGE and s.change_min == 1.0
          and s.keep_at_limit is True and s.jump_and_beam_checks is False and s.ict_check is False and s.snr_min == 3.0
          and s.retry_skipped is False and s.noise_at_end is False and s.check_frozen is False
          and window._noise_file == "" and window._reference_folder == "",
          f"target {s.change_min}, raise x{s.change_max_raise}, tries {s.max_attempts}, reading {s.reading_limit}, "
          f"probe {s.probe_shots}")
    check("earlier method (auto-adjust factor 0.8 ... 2.0, target excursion) and initial amplitudes file not shown",
          not window.amplitude_max_scale_spinbox.isEnabled() and not window.amplitude_max_scale_spinbox.isVisible()
          and not window.horizontal_excursion_spinbox.isVisible() and not window.amplitude_file_input.isVisible()
          and window.initial_hkick_settings.isVisible())
    window.amplitude_file_input.setText(os.path.join(sim_folder, "not_used.csv"))
    check("an initial amplitudes file is not used", window._read_amplitude_settings() is True
          and window._amplitude_file == "" and window._amplitude_overrides == {})
    new_folder = os.path.join(out_dir, "SIM_new_folder_Orbit")
    window.working_directory_input.setText(new_folder)
    window._read_bounds_settings()
    check("a new folder gets the |dO| target in its name", window.working_directory_input.text() == new_folder + "_dO1mm",
          window.working_directory_input.text())
    window.working_directory_input.setText(sim_folder)
    window._read_bounds_settings()
    check("a folder with data keeps its name", window.working_directory_input.text() == sim_folder)
    # 2026-12-10 evening: the BPM limit on the reading itself (default) or on the change from the orbit before
    items = [window.limit_on_combo.itemData(i) for i in range(window.limit_on_combo.count())]
    on_reading = window.limit_on_combo.currentData() == ab.LIMIT_READING and s.limit_on == ab.LIMIT_READING
    window.limit_on_combo.setCurrentIndex(window.limit_on_combo.findData(ab.LIMIT_CHANGE))
    window._read_bounds_settings()
    on_change = window._bounds_settings.limit_on == ab.LIMIT_CHANGE
    window._restore_bounds_controls({"reading_limit": 2.0})  # a record from before the switch
    restored = window.limit_on_combo.currentData() == ab.LIMIT_READING
    window._restore_bounds_controls({"limit_on": ab.LIMIT_CHANGE})
    restored = restored and window.limit_on_combo.currentData() == ab.LIMIT_CHANGE
    window.limit_on_combo.setCurrentIndex(window.limit_on_combo.findData(ab.LIMIT_READING))
    window._read_bounds_settings()
    check("BPM limit on: reading itself by default, change selectable, restored from a record",
          items == [ab.LIMIT_READING, ab.LIMIT_CHANGE] and on_reading and on_change and restored
          and window._bounds_settings.limit_on == ab.LIMIT_READING, str(items))
    check("noise at START: 100 shots by default (2026-12-10 evening)", ab.BoundsSettings().noise_shots == 100
          and window.noise_shots_spinbox.value() == 100, str(window.noise_shots_spinbox.value()))

    # 2026-12-10 evening: the skipped actuators are taken again only by 'Retake skipped actuators', with a list
    skipped_folder = os.path.join(out_dir, "retake_folder")
    os.makedirs(skipped_folder, exist_ok=True)
    with open(os.path.join(skipped_folder, "sysid_settings.json"), "w") as f:
        json.dump({"decisions": {"ZV10X#0": {"decision": ab.SKIP_ATTEMPTS, "reason": "3 attempt(s)", "final": True},
                                 "ZH1X#0": {"decision": ab.ACCEPT, "final": True},
                                 "ZH8X#0": {"decision": ab.RETRY_LOW, "final": False}}}, f)
    window.working_directory_input.setText(skipped_folder)
    APP.processEvents()
    check("the panel lists the skipped actuators of the folder", hasattr(window, "retake_button")
          and "ZV10X" in window.retake_label.text() and "ZH1X" not in window.retake_label.text()
          and [x[0] for x in window._skipped_in_folder()] == ["ZV10X"], window.retake_label.text())
    window._read_bounds_settings()
    normal = window._bounds_settings.retry_skipped
    started = []
    window._start_button_clicked = lambda: started.append(window._read_bounds_settings()
                                                          and window._bounds_settings.retry_skipped)
    asked = []
    window._ask_retake = lambda text, info, details: asked.append((text, details)) and False
    window._retake_skipped_clicked()
    cancelled = not started and asked and "ZV10X" in asked[0][0]
    window._ask_retake = lambda *a: True
    window._retake_skipped_clicked()
    window._read_bounds_settings()
    check("START does not retake; the button asks with the list and retakes only on Yes, once",
          normal is False and cancelled and started == [True] and window._bounds_settings.retry_skipped is False,
          f"START {normal}, retake {started}, after {window._bounds_settings.retry_skipped}")
    # 2026-12-10 evening: 63 skipped actuators made a box taller than the screen; now at most 10 names and one line per
    # reason, the whole list under "Show Details...", and the real box closes with Esc (Cancel)
    many = {f"ZV{i}X#0": {"decision": ab.SKIP_NO_DOWNSTREAM if i % 9 else ab.SKIP_ATTEMPTS, "reason": "r", "final": True}
            for i in range(63)}
    with open(os.path.join(skipped_folder, "sysid_settings.json"), "w") as f:
        json.dump({"decisions": many}, f)
    asked.clear()
    window._ask_retake = lambda text, info, details: asked.append((text, info, details)) and False
    window._retake_skipped_clicked()
    text, info, details = asked[0]
    del window._ask_retake
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QMessageBox as Box
    seen = {}

    def close_with_esc():
        for widget in APP.topLevelWidgets():
            if isinstance(widget, Box) and widget.isVisible():
                seen["height"] = widget.sizeHint().height()
                widget.grab().save(os.path.join(out_dir, "retake_question.png"))
                widget.reject()  # what Esc does
    QTimer.singleShot(300, close_with_esc)
    answer = gui.MainWindow._ask_retake(window, text, info, details)
    window._refresh_retake_label()
    label_63 = window.retake_label.text()
    check("63 skipped: the panel names 10 and the count", "and 53 more" in label_63, label_63)
    check("63 skipped: the question is short (10 names, one line per reason, the list in the details), Esc = no retake",
          len(text.split("\n")) <= 12 and "and 53 more" in text and details.count("\n") == 62 and answer is False
          and seen.get("height", 9999) < 700, f"{len(text.split(chr(10)))} lines, box height {seen.get('height')} px")
    del window._start_button_clicked
    window.working_directory_input.setText(sim_folder)

    # small screen (2026-12-09): the options scroll and the plot keeps its height; the plot opens in its own window
    window.resize(1280, 720)
    APP.processEvents()
    check("small window: plot keeps its height, options scroll", window.plot_widget.height() >= window.PLOT_MIN_HEIGHT
          and hasattr(window, "options_scroll"), f"plot {window.plot_widget.width()}x{window.plot_widget.height()} px")
    window.grab().save(os.path.join(out_dir, "window_1280x720.png"))
    window.plot_window_button.click()
    APP.processEvents()
    check("plot in its own window before any pair", window.sysid_plot_popup is not None
          and window.sysid_plot_popup.isVisible())
    window.sysid_plot_popup.close()
    window.resize(1500, 1000)
    APP.processEvents()

    record = json.load(open(os.path.join(sim_folder, "sysid_settings.json")))
    text = window._restore_settings(record)
    print("   restore message: " + text.replace("\n", " | "))
    rb = record["settings"]["response_bounds"]
    check("record read back into the controls", abs(window.change_min_spinbox.value() - rb["change_min"]) < 1e-9
          and abs(window.corrector_limit_spinbox.value() - rb["corrector_limit"]) < 1e-3
          and window.max_attempts_spinbox.value() == rb["max_attempts"] and "Response bounds:" in text)
    window._read_bounds_settings()  # as START does

    worker = gui.CombinedWorker(itf, None, ["ZH7X", "ZV10X"], list(record["settings"]["bpms"]), np.ones(2) * 0.136,
                                np.ones(2) * 0.136, 0.5, 0.5, 0.0, 0.0, 1, sim_folder, corrector_unit="gauss*m",
                                bpm_unit="mm", record=None, bounds=window._bounds_settings)
    worker.noise = ab.NoiseTable.from_csv(ab.newest_noise_table(sim_folder))
    worker.bounds_report.connect(window._on_bounds_report)
    window.worker = worker
    window.change_min_spinbox.setValue(0.8)
    check("live target reaches the worker", worker._settings_now().change_min == 0.8)
    window.change_min_spinbox.setValue(rb["change_min"])
    worker._live = {}

    bpms = worker.bpms
    seq = worker._sequence
    rejected = os.path.join(sim_folder, ab.REJECTED_FOLDER)
    first_plus = sorted(glob.glob(os.path.join(rejected, "DATA_ZH7X_p0000_try1_*.pkl")))[0]
    cases = (("ZH7X", 0.136, first_plus, first_plus.replace("_p0000_", "_m0000_"), "first_try"),
             ("ZV10X", None, os.path.join(sim_folder, "DATA_ZV10X_p0000.pkl"),
              os.path.join(sim_folder, "DATA_ZV10X_m0000.pkl"), "accepted"))
    for name, amplitude, plus_file, minus_file, tag in cases:
        if amplitude is None:
            amplitude = record["decisions"][f"{name}#0"]["amplitude"]
        plus_state, minus_state = State(filename=plus_file), State(filename=minus_file)
        up, down, own = ab.bpm_sides(name, bpms, seq)
        plane = "x" if name.startswith("ZH") else "y"
        result = ab.evaluate_pair(names=bpms, plus=ab.state_orbit(plus_state, bpms), minus=ab.state_orbit(minus_state, bpms),
                                  sigma_x=worker.noise.sigma(bpms, "x"), sigma_y=worker.noise.sigma(bpms, "y"),
                                  upstream=up, downstream=down, own=own, planes=(plane,), amplitude=amplitude,
                                  hw_room=68.0, settings=window._bounds_settings,
                                  shots={"+": ab.state_shots(plus_state, bpms), "-": ab.state_shots(minus_state, bpms)})
        worker._report_bounds(name, 1, window._bounds_settings, result, "gauss*m")
        APP.processEvents()
        png = os.path.join(out_dir, f"monitor_{name}_{tag}.png")
        window.plot_widget.grab().save(png)
        window._show_sysid_plot_popup()
        APP.processEvents()
        window.sysid_plot_popup.resize(1200, 700)
        APP.processEvents()
        window._draw_bounds_plot(window.sysid_plot_popup.plot, window._last_bounds_info)
        window.sysid_plot_popup.grab().save(png.replace(".png", "_popup.png"))
        check(f"monitor plot for {name} ({result['decision']})", os.path.isfile(png) and window._last_bounds_info is not None,
              png)
        texts = [t.get_text() for t in window.plot_widget.figure.axes[0].texts]
        check(f"amplitude in the upper right of the plot ({name})", any(t.startswith("+/-") for t in texts), str(texts))
    window.grab().save(os.path.join(out_dir, "window.png"))
    window.bounds_group.grab().save(os.path.join(out_dir, "bounds_panel.png"))

    # 2026-12-10 evening: the tries ran out below the target (the last one over the limit on the probe): the complete
    # pair that moved the most is put back from rejected_pairs/ and kept
    keep_dir = os.path.join(out_dir, "keep_best_below")
    import shutil
    shutil.rmtree(keep_dir, ignore_errors=True)
    os.makedirs(os.path.join(keep_dir, ab.REJECTED_FOLDER))
    keeper = gui.CombinedWorker(itf, None, ["ZV10X"], bpms, np.ones(1) * 0.136, np.ones(1) * 0.136, 0.5, 0.5, 0.0, 0.0,
                                1, keep_dir, corrector_unit="gauss*m", bpm_unit="mm", record=None,
                                bounds=window._bounds_settings)
    files = {sign: keeper._file("ZV10X", None, sign, 0) for sign in "+-"}
    moved = {}
    for sign, path in files.items():
        moved[sign] = os.path.join(keep_dir, ab.REJECTED_FOLDER, os.path.basename(path).replace(".pkl", "_try2_below.pkl"))
        open(moved[sign], "w").write("pair of try 2")
    fake = {"decision": ab.RETRY_LOW, "max_change": 0.45, "max_change_at": "MQD4BFF:y", "names": bpms,
            "d_o": {p: np.zeros(len(bpms)) for p in "xy"}, "sigma": {p: np.ones(len(bpms)) for p in "xy"},
            "snr": {p: np.zeros(len(bpms)) for p in "xy"}, "upstream": np.zeros(len(bpms), bool),
            "downstream": np.ones(len(bpms), bool), "own": np.zeros(len(bpms), bool), "planes": ["y"]}
    zeros = {p: np.zeros(len(bpms)) for p in "xy"}
    best = {"moved": moved, "result": fake, "amplitude": 0.0851, "attempt": 2, "plus": zeros, "minus": zeros,
            "before": zeros}
    keeper._total_steps, keeper._pause_after_measurement = 1, lambda *_: None
    kept = keeper._keep_best_below("ZV10X", "ZV10X", None, 0, 0, files, best, 3, "gauss*m")
    outcome = keeper.outcomes[-1] if keeper.outcomes else ()
    check("tries used up below the target: the pair that moved the most is kept", kept and all(os.path.isfile(f) for f in
          files.values()) and not any(os.path.isfile(f) for f in moved.values()) and outcome[2] == ab.ACCEPT_AT_LIMIT
          and abs(keeper.vkicks[0] - 0.0851) < 1e-12, str(outcome[:4]))

    window._on_beam_lost("ZV10X: no beam on the probe")
    check("no-beam message and title", "[PAUSED: no beam]" in window.windowTitle() and messages
          and messages[-1][0] == "No beam", window.windowTitle())
    print(f"{sum(results)}/{len(results)} checks OK; pictures in {out_dir}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
