"""Open the combined SysID window offscreen and go through the response-bounds parts of it (2026-12-09).

  - the bounds controls are there and give a BoundsSettings (check_frozen off in simulation)
  - the record of a simulated run (tests/sim_bounded_sysid.py) is read back into the controls, with the decisions summary
  - a change of the live S/N while a worker exists reaches the worker
  - the monitor plot is drawn for a pair with a jump and for an accepted pair (PNG files)
  - the no-beam message changes the window title

Run from system-identification/:
    QT_QPA_PLATFORM=offscreen ../venv/bin/python tests/gui_bounds_check.py SIM_FOLDER OUT_DIR
"""
import dataclasses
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

    check("bounds controls present", hasattr(window, "bounds_group") and window.bounds_checkbox.isChecked())
    check("corrector limit default (unit not A -> 0)", window.corrector_limit_spinbox.value() == 0.0,
          f"unit {window.corrs_unit!r}, limit {window.corrector_limit_spinbox.value()}")
    ok = window._read_bounds_settings()
    s = window._bounds_settings
    check("settings from the controls", ok is True and isinstance(s, ab.BoundsSettings) and s.check_frozen is False,
          f"snr_min {s.snr_min}, fraction {s.fraction_min}, reading {s.reading_limit}, probe {s.probe_shots}")
    window.reference_folder_input.setText(sim_folder)
    window.beam_scatter_spinbox.setValue(7.0)
    window._read_bounds_settings()
    check("no-beam and first-amplitude fields", window._bounds_settings.beam_scatter_max == 7.0
          and window._bounds_settings.noise_max == ab.BoundsSettings().noise_max
          and window._bounds_settings.probe_shots == 3 and window._reference_folder == sim_folder,
          f"scatter {window._bounds_settings.beam_scatter_max}, reference {window._reference_folder}")
    window.reference_folder_input.setText(os.path.join(sim_folder, "not_there"))
    check("a reference folder that does not exist stops START", window._read_bounds_settings() is False
          and messages and messages[-1][0] == "First amplitudes")
    window.reference_folder_input.setText("")
    window.beam_scatter_spinbox.setValue(ab.BoundsSettings().beam_scatter_max)
    window.bounds_checkbox.setChecked(False)
    window._read_bounds_settings()
    check("bounds off -> earlier method", window._bounds_settings is None
          and not window.snr_min_spinbox.isEnabled() and window.amplitude_max_scale_spinbox.isEnabled()
          and "one step" in window.amplitude_step_label.text())
    window.bounds_checkbox.setChecked(True)
    check("bounds on -> auto-adjust factor (0.8 ... 2.0) and target excursion greyed out",
          not window.amplitude_max_scale_spinbox.isEnabled() and not window.horizontal_excursion_spinbox.isEnabled()
          and "not used" in window.amplitude_step_label.text(), window.amplitude_step_label.text())

    # 2026-12-09: "No beam: shot-to-shot" at 1 stopped ordinary beam; the field does not go below 3
    window.beam_scatter_spinbox.setValue(1.0)
    check("no-beam shot-to-shot limit cannot go below 3", window.beam_scatter_spinbox.value() == 3.0,
          f"set 1 -> {window.beam_scatter_spinbox.value():g}")
    window.beam_scatter_spinbox.setValue(7.0)

    # 2026-12-09: the DR ICT as one more no-beam check (off by default), the S/N lower bound in a new folder's name
    check("ICT check off by default", not window.ict_checkbox.isChecked()
          and window.ict_name_combo.currentText() == "BIM:DR:nparticles")
    window.ict_checkbox.setChecked(True)
    window.ict_min_spinbox.setValue(0.1)
    window._read_bounds_settings()
    check("ICT fields reach the settings", window._bounds_settings.ict_check and window._bounds_settings.ict_min == 0.1
          and window._bounds_settings.ict_name == "BIM:DR:nparticles")
    window.ict_name_combo.setCurrentText("")
    check("ICT on without a name stops START", window._read_bounds_settings() is False
          and messages[-1][0] == "No beam: ICT")
    window.ict_name_combo.setCurrentText("BIM:DR:nparticles")
    window.ict_checkbox.setChecked(False)
    window.ict_min_spinbox.setValue(ab.BoundsSettings().ict_min)
    new_folder = os.path.join(out_dir, "SIM_new_folder_Orbit")
    window.working_directory_input.setText(new_folder)
    window.criterion_combo.setCurrentIndex(window.criterion_combo.findData(ab.CRITERION_SNR))
    window.snr_min_spinbox.setValue(1.5)
    window._read_bounds_settings()
    renamed = window.working_directory_input.text()
    window.snr_min_spinbox.setValue(2.0)
    window._read_bounds_settings()
    check("a new folder gets the S/N lower bound in its name (S/N method)", renamed == new_folder + "_SN1.5"
          and window.working_directory_input.text() == new_folder + "_SN2", f"{renamed} -> "
          f"{window.working_directory_input.text()}")
    window.criterion_combo.setCurrentIndex(window.criterion_combo.findData(ab.CRITERION_CHANGE))
    window._read_bounds_settings()
    check("... and the |dO| target with the 1 mm method (S/N line 3)",
          window.working_directory_input.text() == new_folder + "_dO1mm" and window._bounds_settings.criterion ==
          ab.CRITERION_CHANGE and window.snr_min_spinbox.value() == 2.0, window.working_directory_input.text())
    check("'Keep the pair below the target' is on by default and reaches the settings",
          window.keep_at_limit_checkbox.isChecked() and window._bounds_settings.keep_at_limit is True)
    window.snr_min_spinbox.setValue(1.0)
    window.criterion_combo.setCurrentIndex(window.criterion_combo.findData(ab.CRITERION_SNR))
    window.criterion_combo.setCurrentIndex(window.criterion_combo.findData(ab.CRITERION_CHANGE))
    check("switching to the 1 mm method puts the S/N line at 3", window.snr_min_spinbox.value() == 3.0,
          str(window.snr_min_spinbox.value()))
    window.working_directory_input.setText(sim_folder)
    window._read_bounds_settings()
    check("a folder with data keeps its name", window.working_directory_input.text() == sim_folder)
    window.snr_min_spinbox.setValue(ab.BoundsSettings().snr_min)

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
    check("record read back into the controls", abs(window.snr_min_spinbox.value() - rb["snr_min"]) < 1e-9
          and abs(window.corrector_limit_spinbox.value() - rb["corrector_limit"]) < 1e-3
          and "Response bounds:" in text)
    window._read_bounds_settings()  # as START does

    worker = gui.CombinedWorker(itf, None, ["ZH7X", "ZV10X"], list(record["settings"]["bpms"]), np.ones(2) * 0.136,
                                np.ones(2) * 0.136, 0.5, 0.5, 0.0, 0.0, 1, sim_folder, corrector_unit="gauss*m",
                                bpm_unit="mm", record=None, bounds=window._bounds_settings)
    worker.noise = ab.NoiseTable.from_csv(ab.newest_noise_table(sim_folder))
    worker.bounds = dataclasses.replace(window._bounds_settings, ict_check=True, ict_name="BIM:DR:nparticles")
    errors = []
    worker.error.connect(errors.append)
    check("an ICT the interface does not read stops at START", worker._ict_available() is False
          and "not read by this interface" in worker._abort_reason, worker._abort_reason[:120])
    worker.bounds, worker._abort_reason = window._bounds_settings, ""
    worker.bounds_report.connect(window._on_bounds_report)
    window.worker = worker
    window.snr_min_spinbox.setValue(3.0)
    check("live S/N reaches the worker", worker._settings_now().snr_min == 3.0)
    window.snr_min_spinbox.setValue(rb["snr_min"])
    worker._live = {}

    bpms = worker.bpms
    seq = worker._sequence
    rejected = os.path.join(sim_folder, ab.REJECTED_FOLDER)
    cases = (("ZH7X", 0.136, os.path.join(rejected, "DATA_ZH7X_p0000_try1_jump.pkl"),
              os.path.join(rejected, "DATA_ZH7X_m0000_try1_jump.pkl"), "jump"),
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

    window._on_beam_lost("ZV10X: no beam on the probe")
    check("no-beam message and title", "[PAUSED: no beam]" in window.windowTitle() and messages
          and messages[-1][0] == "No beam", window.windowTitle())
    print(f"{sum(results)}/{len(results)} checks OK; pictures in {out_dir}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
