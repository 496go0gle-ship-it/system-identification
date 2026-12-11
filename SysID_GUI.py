import system_identification
from datetime import datetime
import numpy as np
from machine_interfaces.Backend.SaveOrLoad import SaveOrLoad
import time, sys, os, matplotlib, fnmatch, re
try:
    from PyQt6 import uic
    from PyQt6.QtWidgets import QApplication, QMainWindow, QFileDialog, QListWidget, QMessageBox, QWidget, QVBoxLayout, QSizePolicy, QHBoxLayout, QLabel, QLineEdit, QPushButton, QDoubleSpinBox
    from PyQt6.QtCore import Qt, QThread, QObject, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QPixmap
    from PyQt6.QtTest import QTest
    pyqt_version = 6
except ImportError:
    from PyQt5 import uic
    from PyQt5.QtWidgets import QApplication, QMainWindow, QFileDialog, QListWidget, QMessageBox, QWidget, QVBoxLayout, QSizePolicy, QHBoxLayout, QLabel, QLineEdit, QPushButton, QDoubleSpinBox
    from PyQt5.QtCore import Qt, QThread, QObject, pyqtSignal, pyqtSlot
    from PyQt5.QtGui import QPixmap
    from PyQt5.QtTest import QTest
    pyqt_version = 5
from enum import Enum
matplotlib.use('QtAgg')
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from machine_interfaces.Interfaces.interface_setup import INTERFACE_SETUP, get_intensity_labels
from machine_interfaces.Backend.ActuatorMode import ActuatorMode
from machine_interfaces.Backend.EnergyChangeMethod import EnergyChangeMethod

class PlotPopup(QMainWindow):
    def __init__(self, title="SysID", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1100, 850)
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(6, 6, 6, 6)
        self.plot = MatplotlibWidget(central)
        self.plot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.plot)

class Mode(Enum):
    Orbit = "Orbit Correction"
    Dispersion = "Changed energy"
    Wakefield = "Changed intensity"
    All = "All modes at once"

class MatplotlibWidget(FigureCanvas):
    def __init__(self, parent=None):
        fig = Figure(tight_layout=True)
        super().__init__(fig)
        self.setParent(parent)
        self.axes = fig.add_subplot(111)

def finite_abs_max(values):
    arr = np.asarray(values, dtype=float).ravel()
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return 0.0
    return float(np.max(np.abs(arr)))

# Automatic adjustment of the excitation amplitude after each +/- pair: the amplitude is multiplied by
# target / observed, clipped to [min factor, max factor], and the workers then smooth it as
# AMPLITUDE_SMOOTHING * new + (1 - AMPLITUDE_SMOOTHING) * old. One step therefore changes the amplitude
# by a factor between 0.8 * min + 0.2 and 0.8 * max + 0.2 (x0.84 and x1.8 with the defaults).
DEFAULT_MIN_SCALE = 0.8
DEFAULT_MAX_SCALE = 2.0
AMPLITUDE_SMOOTHING = 0.8
NO_SIGNAL_SCALE = 1.5  # used when no orbit change was seen (capped by the max factor)


def update_amplitude(current_amp, observed, target, max_range, min_scale=DEFAULT_MIN_SCALE, max_scale=DEFAULT_MAX_SCALE):
    if not np.isfinite(observed) or observed <= 0.0:
        new_amp = current_amp * min(NO_SIGNAL_SCALE, max_scale)
    else:
        scale = target / observed if target > 0 else 1.0
        scale = max(min_scale, min(scale, max_scale))
        new_amp = current_amp * scale
    if max_range > 0:
        new_amp = min(new_amp, max_range)
    return max(float(new_amp), 1e-6)


def step_factor(scale):
    """Factor by which one step changes the amplitude, after the smoothing, for a clipped factor `scale`."""
    return AMPLITUDE_SMOOTHING * scale + (1.0 - AMPLITUDE_SMOOTHING)


def amplitude_key(name, axis=None):
    """Key of a per-actuator amplitude: the name in capitals, and ':X' / ':Y' for one mover plane."""
    return str(name).strip().upper() + (f":{axis.upper()}" if axis else "")


def read_initial_amplitudes(path):
    """{key: amplitude} from a CSV/text or JSON file of per-actuator initial amplitudes.

    CSV/text: one actuator per line, "name, amplitude" (comma, semicolon, tab or spaces between them);
    '#' starts a comment; a first line whose amplitude is not a number (a header) is skipped.
    JSON: {"name": amplitude, ...}; a mover may also be {"QM15FF": {"x": 50, "y": 80}}.
    A mover plane is written QM15FF:x or QM15FF:y; a mover name alone sets both planes.
    Amplitudes are in the actuator's own unit (the corrector unit, um for movers) and must be positive.
    Keys are made with amplitude_key().
    """
    entries = []  # (name, value, where)
    if os.path.splitext(path)[1].lower() == ".json":
        import json
        with open(path) as file:
            data = json.load(file)
        if not isinstance(data, dict):
            raise ValueError("the JSON file must hold an object {\"name\": amplitude, ...}")
        for name, value in data.items():
            if isinstance(value, dict):
                for axis, plane_value in value.items():
                    if str(axis).lower() not in ("x", "y"):
                        raise ValueError(f"{name}: plane '{axis}' is not x or y")
                    entries.append((f"{name}:{axis}", plane_value, name))
            else:
                entries.append((name, value, name))
    else:
        with open(path) as file:
            data_lines = 0
            for number, line in enumerate(file, start=1):
                tokens = [t for t in re.split(r"[,;\s]+", line.split("#", 1)[0]) if t]
                if not tokens:
                    continue
                data_lines += 1
                if len(tokens) != 2:
                    raise ValueError(f"line {number}: expected 'name, amplitude', got '{line.strip()}'")
                try:
                    float(tokens[1])
                except ValueError:
                    if data_lines == 1:
                        continue  # header
                entries.append((tokens[0], tokens[1], f"line {number}"))
    amplitudes = {}
    for name, value, where in entries:
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{where}: amplitude '{value}' of {name} is not a number") from None
        if not np.isfinite(value) or value <= 0:
            raise ValueError(f"{where}: amplitude of {name} must be positive (got {value:g})")
        base, _, axis = str(name).partition(":")
        if axis and axis.strip().lower() not in ("x", "y"):
            raise ValueError(f"{where}: plane '{axis}' of {base} is not x or y")
        key = amplitude_key(base, axis.strip() or None)
        if key in amplitudes:
            raise ValueError(f"{where}: {name} is listed twice")
        amplitudes[key] = value
    return amplitudes

class Worker(QObject):
    plot_data = pyqtSignal(np.ndarray, np.ndarray, np.ndarray, np.ndarray, object, str)
    progress=pyqtSignal(int)
    finished = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self, interface, state, correctors, bpms, hkicks, vkicks, max_osc_h, max_osc_v, max_curr_h, max_curr_v, Niter, output_dir, actuator_mode=ActuatorMode.Kicker, state_class=None,
                 initial_amplitudes=None, min_scale=DEFAULT_MIN_SCALE, max_scale=DEFAULT_MAX_SCALE):
        super().__init__()
        self.output_dir=output_dir
        self.interface = interface
        self.correctors = correctors
        self.hcorrs = self.interface.get_hcorrectors_names()
        self.vcorrs = self.interface.get_vcorrectors_names()
        self.bpms = bpms
        self.hkicks = hkicks
        self.vkicks = vkicks
        self.max_osc_h = max_osc_h
        self.max_osc_v = max_osc_v
        self.max_curr_h = max_curr_h
        self.max_curr_v = max_curr_v
        self.Niter = Niter
        self.actuator_mode = actuator_mode
        self.running = False
        self.paused = False
        self.progress_value=0
        self.state_class = state_class if state_class is not None else interface.get_state().__class__
        self.min_scale = float(min_scale)
        self.max_scale = float(max_scale)
        self.amplitude_overrides = dict(initial_amplitudes or {})
        self.initial_amplitudes_used = {}
        self._apply_initial_amplitudes()

    def _amplitude_planes(self, name):
        """(array, axis) pairs that hold the amplitude of one actuator: one plane for a corrector,
        x (hkicks) and y (vkicks) for a quadrupole mover."""
        if name in self.hcorrs:
            return ((self.hkicks, None),)
        if name in self.vcorrs:
            return ((self.vkicks, None),)
        return ((self.hkicks, "x"), (self.vkicks, "y"))

    def _apply_initial_amplitudes(self):
        """Put the per-actuator amplitudes of the file in place of the common ones and note what is used."""
        self.initial_amplitudes_used = {}
        for index, name in enumerate(self.correctors):
            for array, axis in self._amplitude_planes(name):
                value = None
                for key in ((amplitude_key(name, axis), amplitude_key(name)) if axis else (amplitude_key(name),)):
                    if key in self.amplitude_overrides:
                        value = self.amplitude_overrides[key]
                        break
                if value is not None:
                    array[index] = value
                label = f"{name}:{axis}" if axis else str(name)
                self.initial_amplitudes_used[label] = {"amplitude": float(array[index]),
                                                       "from": "file" if value is not None else "common"}

    @pyqtSlot()
    def run(self):
        try:
            self._run_impl()
        except Exception as e:
            self.running = False
            self.error.emit(str(e))
        finally:
            self.finished.emit()

    def _run_impl(self):
        self.running = True
        self.paused = False
        self.progress_value = 0
        I = self.interface
        hkicks, vkicks = self.hkicks, self.vkicks

        def data_file(corrector, sign, it):
            return os.path.join(self.output_dir, f'DATA_{corrector}_{sign}{it:04d}.pkl')

        def measured(corrector, it):
            return os.path.isfile(data_file(corrector, "p", it)) and os.path.isfile(data_file(corrector, "m", it))

        total_steps = max(sum(not measured(c, it) for it in range(self.Niter) for c in self.correctors), 1)  # if a file is missing, a step is added, if both are present, they are not considered worth iterating

        def clamp(val, max_val):
            if max_val == 0.0:
                return val
            return max(-max_val, min(val, max_val))

        def set_corrector(corrector, current):
            return I.set_correctors(corrector, current) is not False

        for it in range(self.Niter):
            if not self.running: break
            if self.paused:      self._await_user()

            for icorr, corrector in enumerate(self.correctors):
                corr = I.get_correctors(corrector)
                if not self.running: break
                if self.paused:      self._await_user()

                if corrector in self.hcorrs:
                    kick, target, max_curr, response_plane = float(hkicks[icorr]), float(self.max_osc_h), float(self.max_curr_h), "x"
                elif corrector in self.vcorrs:
                    kick, target, max_curr, response_plane = float(vkicks[icorr]), float(self.max_osc_v), float(self.max_curr_v), "y"
                else:
                    print(f"Corrector {corrector} not in h/v correctors")
                    continue

                fully_measured = measured(corrector, it)
                corr_changed = measured_this_corr = skipped = False
                orbits = {}
                for sign, tag in ((1, "p"), (-1, "m")):
                    filename = data_file(corrector, tag, it)
                    label = "+" if sign > 0 else "-"
                    if not fully_measured:
                        print(f"Corrector {corrector} '{label}' excitation...")
                    if os.path.isfile(filename):
                        orbits[tag] = self.state_class(filename=filename).get_orbit(self.bpms)
                        continue
                    if not set_corrector(corrector, clamp(corr['bdes'] + sign * kick, max_curr)):
                        print(f"Skipping {corrector}: '{label}' readback failed after retries")
                        skipped = True
                        break
                    corr_changed = True
                    if not self.running: break
                    if self.paused:      self._await_user()
                    measured_this_corr = True
                    state = I.get_state()
                    state.save(filename=filename)
                    orbits[tag] = state.get_orbit(self.bpms)

                if (corr_changed or skipped) and not set_corrector(corrector, corr['bdes']):
                    print(f"Stopping SysID: {corrector} did not return to its initial current")
                    self.running = False
                if not self.running: break
                if skipped: continue
                if self.paused:      self._await_user()

                Op, Om = orbits["p"], orbits["m"]
                Diff_x = (Op['x'] - Om['x']) / 2.0
                Diff_y = (Op['y'] - Om['y']) / 2.0
                nsamples = max(1, int(np.asarray(Op['stdx']).size))
                Err_x = np.sqrt(np.square(Op['stdx']) + np.square(Om['stdx'])) / np.sqrt(nsamples)
                Err_y = np.sqrt(np.square(Op['stdy']) + np.square(Om['stdy'])) / np.sqrt(nsamples)
                if measured_this_corr:
                    self.plot_data.emit(Diff_x, Err_x, Diff_y, Err_y, self.bpms, corrector)
                    self.progress_value = self.progress_value + 1
                    self.progress.emit(int(self.progress_value / total_steps * 100))

                observed = finite_abs_max(Diff_x if response_plane == "x" else Diff_y)
                new_kick = update_amplitude(kick, observed, target, max_curr, self.min_scale, self.max_scale)
                new_kick = 0.8 * new_kick + 0.2 * kick
                if response_plane == "x":
                    hkicks[icorr] = new_kick
                else:
                    vkicks[icorr] = new_kick
                with open(os.path.join(self.output_dir, 'kicks.txt'), 'w') as f:
                    for i, c in enumerate(self.correctors):
                        f.write(f'{c} {hkicks[i]} {vkicks[i]}\n')
                if measured_this_corr:
                    t0 = time.monotonic() #saves current time, but not a system time, it's for measuring time difference
                    while self.running and (time.monotonic() - t0) < 1:
                        time.sleep(0.05)

        self.running = False

    def pause(self):
        self.paused = True

    def unpause(self):
        self.paused = False

    def stop(self):
        self.running = False
        self.paused = False

    def _await_user(self):
        reminder = '  -> [ SCAN PAUSED ] Press "resume" button to continue'
        while self.paused and self.running:
            for j in range(4):
                print(f"{reminder}{j * '.'}", end='\r')
                QTest.qWait(500)
                if not self.paused or not self.running:
                    break

class MainWindow(QMainWindow, SaveOrLoad):
    ACTUATOR_MODE = ActuatorMode.Kicker
    WORKER_CLASS = Worker

    def __set_status_in_title(self, status):
        self.setWindowTitle(self._window_title_prefix() + " - " + self.interface.get_name() + " " + status)

    def _window_title_prefix(self):
        return "SYSID"

    @pyqtSlot(int)
    def _update_progress(self,value):
        self.progressBar.setValue(value)

    @pyqtSlot(str)
    def _on_worker_error(self, message):
        # The worker already guarantees `finished` fires (which restores nominal
        # energy/intensity via clear_thread()); this only has to make sure the failure
        # is visible and that we don't blindly continue on to the next SysID mode.
        self.stop_requested = True
        QMessageBox.critical(
            self, "SysID error",
            f"The {self._mode_label(self.current_mode)} measurement stopped because of an error:\n{message}\n\n"
            "The machine is being restored to its nominal state; check it before restarting."
        )

    def _mode_directory_name(self, mode):
        if mode == Mode.Dispersion and self.beam_change_method_combo.currentData() == EnergyChangeMethod.QUADRUPOLE_SCALING:
            return "Quadrupole_scaling"
        return mode.name

    def _update_folder_path(self):
        base = os.path.expanduser(os.path.expandvars("~/CERN-Flight_Simulator-Data"))
        project_name=self.interface.get_name()
        mode=self.mode
        time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        actuator_tag = self.actuator_mode.name if hasattr(self, "actuator_mode") else "Kicker"
        folder_path = os.path.join(base, f"{project_name}_{time_str}_{actuator_tag}_{self._mode_directory_name(mode)}")
        self._default_output_dir = folder_path
        self.working_directory_input.setText(folder_path)

    def __init__(self, interface, dir_name):
        super().__init__()
        # SysID
        self.worker = None
        self.thread = None
        self.stop_requested = False
        self.cwd = os.getcwd()
        self.interface = interface
        self._intensity_labels = get_intensity_labels(interface)
        self.actuator_mode = self.ACTUATOR_MODE
        bpms_list = interface.get_bpms()['names']
        correctors = self.interface.get_correctors()
        correctors_list = correctors['names']

        if correctors_list is not None:
            hcorrs = self.interface.get_hcorrectors_names()
            vcorrs = self.interface.get_vcorrectors_names()
            hcorr_indexes = np.array([index for index, string in enumerate(correctors_list) if string in hcorrs])
            vcorr_indexes = np.array([index for index, string in enumerate(correctors_list) if string in vcorrs])
            def clean_array(a):
                a = np.array([0 if x is None else x for x in a], dtype=float)
                a[np.isnan(a)] = 0
                return a
            max_curr_h = 1.15 * np.max(np.abs(clean_array(np.array(correctors['bdes'][hcorr_indexes]))))
            max_curr_v = 1.15 * np.max(np.abs(clean_array(np.array(correctors['bdes'][vcorr_indexes]))))

        # Load the interface
        uic.loadUi(os.path.join(os.path.dirname(system_identification.__file__), "UI files", "SysID_GUI.ui"), self)
        self._load_logo()
        # Replace the placeholder with your real widget
        self.right_layout.removeWidget(self.plot_widget)
        self.plot_widget.deleteLater()
        self.plot_widget = MatplotlibWidget(self)
        self.plot_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.right_layout.addWidget(self.plot_widget, 1)
        self.right_layout.setStretch(0, 0)
        self.right_layout.setStretch(1, 0)
        self.right_layout.setStretch(2, 1)
        self.plot_widget.mpl_connect("button_press_event", self._handle_plot_double_click)

        # Setting up the interface
        self.save_correctors_button.clicked.connect(self.__save_correctors_button_clicked)
        self.load_correctors_button.clicked.connect(self.__load_correctors_button_clicked)
        self.clear_correctors_button.clicked.connect(self.__clear_correctors_button_clicked)
        self.save_bpms_button.clicked.connect(self.__save_bpms_button_clicked)
        self.load_bpms_button.clicked.connect(self.__load_bpms_button_clicked)
        self.clear_bpms_button.clicked.connect(self.__clear_bpms_button_clicked)
        self.start_button.clicked.connect(self._start_button_clicked)
        self.stop_button.clicked.connect(self.__stop_button_clicked)
        self.pause_button.clicked.connect(self.__pause_button_clicked)
        self.resume_button.clicked.connect(self.__unpause_button_clicked)
        self._setup_measurement_modes()
        self.mode=Mode.Orbit
        self._update_folder_path()
        self.choose_mode.currentIndexChanged.connect(self._choose_the_correction_mode)
        self.correctors_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.correctors_list.insertItems(0, correctors_list)
        self.actuator_mode_label.setVisible(False)
        self.actuator_mode_combo.setVisible(False)
        self.bpms_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.bpms_list.insertItems(0, bpms_list)
        self.working_directory_input.setText(dir_name+'_Orbit')
        self.max_horizontal_current_spinbox.setValue(max_curr_h)
        self.max_horizontal_current_spinbox.setSingleStep(0.01)
        self.max_vertical_current_spinbox.setValue(max_curr_v)
        self.max_vertical_current_spinbox.setSingleStep(0.01)
        units_settings, sysid_kick, bpm_unit, corrs_unit=self._get_interface_units()
        default_excursion = units_settings.get("sysid_target_excursion", 0.5)
        self.horizontal_excursion_spinbox.setValue(default_excursion)
        self.horizontal_excursion_spinbox.setSingleStep(0.1)
        self.vertical_excursion_spinbox.setValue(default_excursion)
        self.vertical_excursion_spinbox.setSingleStep(0.1)
        self._setup_nsamples_control()
        self._setup_beam_change_controls()
        self.state_class = interface.get_state().__class__
        self.working_directory_dialog.clicked.connect(self._pick_and_load_data_dir)
        self.__set_status_in_title("[Idle]")
        self.modes_to_do=[]
        self.counter=0
        self.current_mode=None
        self.sysid_kick=sysid_kick
        self.bpm_unit=bpm_unit
        self.corrs_unit=corrs_unit
        self.initial_hkick_settings.setText(str(self.sysid_kick))
        self.initial_vkick_settings.setText(str(self.sysid_kick))
        self._set_directory_edit_enabled(True)
        self._refresh_actuator_list()
        self._refresh_actuator_labels()
        self.pattern_corrs_input.setPlaceholderText("e.g. ZH*, ZV*, IP*")
        self.pattern_corrs_input.textChanged.connect(self.pattern_matching)
        self.sysid_plot_popup = None
        self._last_plot_data = None
        self.method = self.beam_change_method_combo.currentData()
        self._amplitude_overrides = {}
        self._amplitude_file = ""
        self._amplitude_scale = (DEFAULT_MIN_SCALE, DEFAULT_MAX_SCALE)
        self._add_amplitude_controls()

    # --- per-actuator initial amplitudes and the limits of the automatic adjustment ---------
    def _add_amplitude_controls(self):
        grid = self.options_grid
        row = grid.rowCount()
        self.amplitude_file_label = QLabel("Initial amplitudes file")
        self.amplitude_file_input = QLineEdit()
        self.amplitude_file_input.setPlaceholderText("optional CSV/JSON: name, initial amplitude (others use the common values)")
        self.amplitude_file_input.setToolTip(
            "CSV/text: one line per actuator, 'name, amplitude' ('#' comments, a header line is allowed).\n"
            "JSON: {\"ZH3X\": 0.2, \"QM15FF\": {\"x\": 50, \"y\": 80}}.\n"
            "Amplitudes are in the actuator's own unit (corrector unit, um for movers); a mover plane is NAME:x or NAME:y.\n"
            "Actuators not in the file use the common initial values of this window.")
        self.amplitude_file_button = QPushButton("Browse...")
        self.amplitude_file_button.clicked.connect(self._pick_amplitude_file)
        file_box = QWidget()
        file_layout = QHBoxLayout(file_box)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.addWidget(self.amplitude_file_input, 1)
        file_layout.addWidget(self.amplitude_file_button)

        self.amplitude_scale_label = QLabel("Auto-adjust factor")
        self.amplitude_min_scale_spinbox = QDoubleSpinBox()
        self.amplitude_max_scale_spinbox = QDoubleSpinBox()
        for spinbox, value in ((self.amplitude_min_scale_spinbox, DEFAULT_MIN_SCALE),
                               (self.amplitude_max_scale_spinbox, DEFAULT_MAX_SCALE)):
            spinbox.setDecimals(2)
            spinbox.setRange(0.01, 1000.0)
            spinbox.setSingleStep(0.1)
            spinbox.setValue(value)
            spinbox.valueChanged.connect(self._refresh_amplitude_step_label)
        self.amplitude_step_label = QLabel()
        tip = ("After each +/- pair the amplitude is multiplied by target / observed, clipped to [min, max],\n"
               f"then smoothed as {AMPLITUDE_SMOOTHING:g} * new + {1 - AMPLITUDE_SMOOTHING:.1g} * old.\n"
               f"Defaults: min {DEFAULT_MIN_SCALE:g}, max {DEFAULT_MAX_SCALE:g} (one step x{step_factor(DEFAULT_MIN_SCALE):.2f} ... x{step_factor(DEFAULT_MAX_SCALE):.2f}).\n"
               "The Max strength / mover range still caps the amplitude.")
        scale_box = QWidget()
        scale_layout = QHBoxLayout(scale_box)
        scale_layout.setContentsMargins(0, 0, 0, 0)
        for widget in (QLabel("min:"), self.amplitude_min_scale_spinbox, QLabel("max:"), self.amplitude_max_scale_spinbox,
                       self.amplitude_step_label):
            scale_layout.addWidget(widget)
        scale_layout.addStretch(1)
        for widget in (self.amplitude_scale_label, self.amplitude_min_scale_spinbox, self.amplitude_max_scale_spinbox,
                       self.amplitude_step_label):
            widget.setToolTip(tip)

        columns = max(grid.columnCount() - 1, 1)
        grid.addWidget(self.amplitude_file_label, row, 0)
        grid.addWidget(file_box, row, 1, 1, columns)
        grid.addWidget(self.amplitude_scale_label, row + 1, 0)
        grid.addWidget(scale_box, row + 1, 1, 1, columns)
        self._refresh_amplitude_step_label()

    def _refresh_amplitude_step_label(self, *_):
        low, high = self.amplitude_min_scale_spinbox.value(), self.amplitude_max_scale_spinbox.value()
        self.amplitude_step_label.setText(f"(one step: x{step_factor(low):.2f} ... x{step_factor(high):.2f})")

    def _pick_amplitude_file(self):
        start = self.amplitude_file_input.text().strip() or self.working_directory_input.text().strip() or self.cwd
        filename, _ = QFileDialog.getOpenFileName(self, "Initial amplitudes file", os.path.expanduser(start),
                                                  "Amplitude files (*.csv *.txt *.json);;All files (*)")
        if filename:
            self.amplitude_file_input.setText(filename)

    def _read_amplitude_settings(self):
        """Read the amplitude file and the factor limits before a start; False (after a message) if they are not usable."""
        low, high = self.amplitude_min_scale_spinbox.value(), self.amplitude_max_scale_spinbox.value()
        if not 0 < low <= high:
            QMessageBox.critical(self, "Invalid auto-adjust factor", "The min factor must be positive and not above the max factor.")
            return False
        path = os.path.expanduser(os.path.expandvars(self.amplitude_file_input.text().strip()))
        overrides = {}
        if path:
            try:
                overrides = read_initial_amplitudes(path)
            except Exception as exc:
                QMessageBox.critical(self, "Initial amplitudes file", f"Could not read\n{path}\n\n{exc}")
                return False
            offered = {amplitude_key(name) for name in self._available_actuators()}
            unknown = sorted(key for key in overrides if key.split(":")[0] not in offered)
            if unknown:
                answer = QMessageBox.question(
                    self, "Initial amplitudes file",
                    f"These names in {os.path.basename(path)} are not actuators of this window and are not used:\n"
                    f"{', '.join(unknown)}\n\nStart anyway?")
                if answer != QMessageBox.StandardButton.Yes:
                    return False
        self._amplitude_overrides = overrides
        self._amplitude_file = path
        self._amplitude_scale = (low, high)
        return True

    def _report_amplitudes(self, worker):
        """Print which initial amplitudes the worker uses and how they will be adjusted."""
        low, high = self._amplitude_scale
        print(f"Amplitude auto-adjust: factor target/observed clipped to [{low:g}, {high:g}], "
              f"one step x{step_factor(low):.3g} ... x{step_factor(high):.3g}")
        used = getattr(worker, "initial_amplitudes_used", {})
        from_file = [f"{label}={entry['amplitude']:g}" for label, entry in used.items() if entry["from"] == "file"]
        if self._amplitude_file:
            print(f"Initial amplitudes from {self._amplitude_file}: {len(from_file)} of {len(used)} "
                  f"({', '.join(from_file) or 'none'}); the others use the common initial values")
            selected = {amplitude_key(label.split(':')[0]) for label in used}
            unused = sorted(key for key in self._amplitude_overrides if key.split(":")[0] not in selected)
            if unused:
                print(f"  in the file but not selected: {', '.join(unused)}")

    def _setup_nsamples_control(self):
        self.nsamples_input.setText(str(max(1, int(self.interface.nsamples))))
        self.nsamples_input.textChanged.connect(self._set_interface_nsamples)

    def _set_interface_nsamples(self, value):
        try:
            self.interface.nsamples = max(1, int(value))
            self.nsamples_input.setStyleSheet("")
        except (TypeError, ValueError):
            self.nsamples_input.setStyleSheet("QLineEdit { border: 1px solid #c62828; }")

    def _setup_beam_change_controls(self):
        beam_change = (self._get_interface_initial_settings() or {}).get("beam_change", {})
        self._beam_change_texts = {}
        self._beam_change_fields = []
        self.beam_change_method_combo.clear()
        for label in beam_change["methods"]:
            self.method = EnergyChangeMethod(beam_change["method_ids"][label])
            self.beam_change_method_combo.addItem(label, self.method)
        self.beam_change_method_container.setVisible(self.beam_change_method_combo.count() > 0)
        self.beam_change_method_combo.currentTextChanged.connect(self._on_beam_change_method_changed)
        self._refresh_beam_change_controls()

    def _on_beam_change_method_changed(self):
        self._refresh_beam_change_controls()
        if self.mode == Mode.Dispersion and self.working_directory_input.isEnabled() and self.working_directory_input.text() == self._default_output_dir:
            self._update_folder_path()

    def _refresh_beam_change_controls(self):
        for widget, field in self._beam_change_fields:
            self._beam_change_texts[field["attribute"]] = widget.text()
        beam_change = (self._get_interface_initial_settings() or {}).get("beam_change", {})
        self._beam_change_method = self.beam_change_method_combo.currentText()
        profile = beam_change.get("method_settings", {}).get(self._beam_change_method, {})
        self._beam_change_fields = []
        controls = {
            "energy": (
                self.energy_change_group,
                self.energy_nominal_container,
                self.energy_nominal_label,
                self.energy_nominal_input,
                self.energy_test_container,
                self.energy_test_label,
                self.energy_test_input,
                self.energy_change_tooltip,
            ),
            "intensity": (
                self.intensity_change_group,
                self.intensity_nominal_container,
                self.intensity_nominal_label,
                self.intensity_nominal_input,
                self.intensity_test_container,
                self.intensity_test_label,
                self.intensity_test_input,
                self.intensity_change_tooltip,
            ),
        }
        for kind, widgets in controls.items():
            (
                title,
                nominal_container,
                nominal_label,
                nominal_input,
                test_container,
                test_label,
                test_input,
                tooltip,
            ) = widgets
            settings = profile.get(kind, beam_change.get(kind))
            title.setVisible(settings is not None)
            tooltip.setVisible(settings is not None)
            if settings is None:
                for widget in (nominal_container, test_container):
                    widget.setVisible(False)
                continue
            title.setTitle(settings["label"])
            tooltip.setToolTip(settings["tooltip"])
            for slot, container, label, input_widget in (
                ("nominal", nominal_container, nominal_label, nominal_input),
                ("test", test_container, test_label, test_input),
            ):
                field = settings.get(slot)
                container.setVisible(field is not None)
                if field is None:
                    continue
                label.setText(field["label"])
                value = getattr(self.interface, field["attribute"], field.get("default", ""))
                input_widget.setText(self._beam_change_texts.get(field["attribute"], "" if value is None else str(value)))
                input_widget.setStyleSheet("")
                self._beam_change_fields.append((input_widget, field))

    def _apply_beam_change_controls(self):
        for input_widget, field in self._beam_change_fields:
            text = input_widget.text().strip()
            if not text and field.get("allow_empty", False):
                setattr(self.interface, field["attribute"], None)
                input_widget.setStyleSheet("")
                continue
            try:
                value = float(text)
            except ValueError:
                input_widget.setStyleSheet("QLineEdit { border: 1px solid #c62828; }")
                QMessageBox.warning(self, "Invalid beam-change setting", f"{field['label']} must be a number.")
                return False
            input_widget.setStyleSheet("")
            setattr(self.interface, field["attribute"], value)
        return True

    def _handle_plot_double_click(self, event):
        if event is None:
            return
        if getattr(event, "dblclick", False) and getattr(event, "button", None) == 1:
            self._show_sysid_plot_popup()

    def _show_sysid_plot_popup(self):
        if self._last_plot_data is None:
            QMessageBox.information(self, "No SysID data", "Run SysID first.")
            return
        if self.sysid_plot_popup is None:
            self.sysid_plot_popup = PlotPopup("SysID orbit response", parent=self)
        self._draw_sysid_plot(self.sysid_plot_popup.plot, *self._last_plot_data)
        self.sysid_plot_popup.show()
        self.sysid_plot_popup.raise_()
        self.sysid_plot_popup.activateWindow()

    def pattern_matching(self, pattern):
        pattern_wanted = self.pattern_corrs_input.text().strip()
        if not pattern_wanted:
            return
        multiple_patterns = [p.strip() for p in re.split(r"[,;\s]+", pattern_wanted) if p.strip()]
        for i in range(self.correctors_list.count()):
            item = self.correctors_list.item(i)
            name=item.text()
            item.setSelected(any(fnmatch.fnmatchcase(name, pattern) for pattern in multiple_patterns))

    def _apply_corrector_checkbox_selection(self):
        items = [self.correctors_list.item(i) for i in range(self.correctors_list.count())]
        self.pattern_matching(items)

    def _load_logo(self):
        self.logo_label.setText("")
        self.logo_label.setScaledContents(False)

        transform_mode = (
            Qt.TransformationMode.SmoothTransformation
            if pyqt_version == 6
            else Qt.SmoothTransformation
        )

        base_dir = os.path.dirname(system_identification.__file__)
        logo_path = os.path.join(base_dir, "UI files", "Assets", "CERN_logo.png")

        if not os.path.isfile(logo_path):
            return

        pixmap = QPixmap(logo_path)
        if pixmap.isNull():
            return

        scaled = pixmap.scaledToHeight(80, transform_mode)
        self.logo_label.setPixmap(scaled)
        self.logo_label.setToolTip(logo_path)

    def _set_directory_edit_enabled(self, enabled):
        self.working_directory_input.setEnabled(enabled)
        self.working_directory_dialog.setEnabled(enabled)

    def _available_actuators(self):
        return self._sort_elements(list(self.interface.get_correctors()['names']), which='corrs')

    def _refresh_actuator_list(self):
        selected = {item.text() for item in self.correctors_list.selectedItems()}
        self.correctors_list.clear()
        self.correctors_list.insertItems(0, self._available_actuators())
        for name in selected:
            for item in self.correctors_list.findItems(name, Qt.MatchFlag.MatchExactly):
                item.setSelected(True)
        self._apply_corrector_checkbox_selection()

    def _refresh_actuator_labels(self):
        self.correctorsGroup.setTitle("Correctors")
        self.initial_hkick_label.setText(f"Initial hkick ({self.corrs_unit})")
        self.initial_vkick_label.setText(f"Initial vkick ({self.corrs_unit})")
        self.current_label.setText(f"Max strength ({self.corrs_unit})")
        self.horizontal_current_label.setText("H:")
        self.vertical_current_label.setText("V:")
        self.max_horizontal_current_spinbox.setMaximum(99.99)
        self.max_vertical_current_spinbox.setMaximum(99.99)
        self.max_horizontal_current_spinbox.setSingleStep(0.01)
        self.max_vertical_current_spinbox.setSingleStep(0.01)
        self.initial_hkick_settings.setText(str(self.sysid_kick))
        self.initial_vkick_settings.setText(str(self.sysid_kick))
        self.excursion_label.setText(f"Target orbit excursion ({self.bpm_unit})")
        self.choose_mode.setEnabled(True)

    def _validate_start(self):
        return True

    def _sort_actuators(self, names):
        return self._sort_elements(names, which="corrs")

    def _restore_actuators_state(self, machine_state):
        return self.interface.restore_correctors_state(machine_state)

    def _actuator_selection_filename(self):
        return "correctors.txt"

    def _actuator_label(self):
        return "Corrector"

    def _current_measuring_mode(self):
        if self.mode == Mode.All:
            self.modes_to_do=[Mode.Orbit,Mode.Dispersion,Mode.Wakefield]
        else:
            self.modes_to_do=[self.mode]
        self.counter=0

    def _get_interface_initial_settings(self):
        interface_class_name=self.interface.__class__.__name__
        interface_module_name=self.interface.__class__.__module__

        for machine_interfaces in INTERFACE_SETUP.values():
            for interface_defaults in machine_interfaces:
                if (interface_defaults.get("class_name")==interface_class_name) and (interface_defaults.get("module")==interface_module_name):
                    return interface_defaults
        return None

    def _get_interface_units(self):
        interface_defaults=self._get_interface_initial_settings()
        if interface_defaults is None:
            return {},0.01,"mm",""
        units_settings=interface_defaults.get("units",{})
        sysid_kick=units_settings.get("sysid_corrector_kick",0.01)
        bpm_unit=units_settings.get("bpm_position","mm")
        corrs_unit=units_settings.get("corrector_strength","T*mm")

        return units_settings, sysid_kick,bpm_unit,corrs_unit

    def _start_next_mode(self):
        if self.counter>=len(self.modes_to_do):
            self.__set_status_in_title("[Idle]")
            self.progressBar.setValue(100)
            return
        mode=self.modes_to_do[self.counter]
        self.current_mode=mode
        dir_name=self.mode_dirs[mode]
        os.chdir(dir_name)
        self.working_directory_input.setText(dir_name)

        print(f"Currently at mode: {self._mode_label(mode)}")
        self.__set_status_in_title(f"[Running {self._mode_label(mode)} mode]")
        self.progressBar.setValue(0)
        machine_state=self.state_class(filename=os.path.join(dir_name,'machine_status.pkl'))
        if self._restore_actuators_state(machine_state) is False:
            QMessageBox.warning(
                self, "SysID restore",
                f"Not every corrector was set back at its saved current before the {self._mode_label(mode)} measurement. Check the correctors on the machine.")
        self._switch_off_sextupoles()

        if mode==Mode.Orbit:
            #self.interface.reset_intensity()
            print("Nominal beam state confirmed for Orbit mode")
        elif mode==Mode.Dispersion:
            self.interface.change_energy(method=self.method)
            print("Energy changed")
        elif mode==Mode.Wakefield:
            self.interface.change_intensity()
            print(self._intensity_labels["changed"])
        return

    def _setup_measurement_modes(self):
        self.choose_mode.clear()
        for mode in Mode:
            label = self._intensity_labels["mode"] if mode == Mode.Wakefield else mode.value
            self.choose_mode.addItem(label, mode.name)

    def _mode_label(self, mode):
        return self._intensity_labels["status_mode_name"] if mode == Mode.Wakefield else mode.name

    def _choose_the_correction_mode(self):
        self.mode = Mode[self.choose_mode.currentData()]
        self._update_folder_path()

    def __save_correctors_button_clicked(self):
        self._saving_func(elements_list=self.correctors_list, filename=self._actuator_selection_filename(), saving_name="Save Correctors", base_dir=self.working_directory_input.text())

    def __load_correctors_button_clicked(self):
        self._loading_func(elements_list=self.correctors_list, filename=self._actuator_selection_filename(), loading_name="Load Correctors", base_dir=self.working_directory_input.text())

    def __clear_correctors_button_clicked(self):
        self.correctors_list.clearSelection()

    def __save_bpms_button_clicked(self):
        self._saving_func(elements_list=self.bpms_list, filename="bpms.txt", saving_name="Save BPMs", base_dir=self.working_directory_input.text())

    def __load_bpms_button_clicked(self):
        self._loading_func(elements_list=self.bpms_list, filename="bpms.txt", loading_name="Load BPMs", base_dir=self.working_directory_input.text())

    def __clear_bpms_button_clicked(self):
        self.bpms_list.clearSelection()

    def _sort_elements(self, unsorted_names, which='corrs'):
        unsorted_names = [str(name) for name in unsorted_names]
        if which == 'corrs' and hasattr(self.interface, 'corrs'):
            reference_namelist = self.interface.corrs
        elif which == 'bpms' and hasattr(self.interface, 'bpms'):
            reference_namelist = self.interface.bpms
        else:
            try:
                reference_namelist = self.interface.get_sequence()
            except Exception:
                reference_namelist = unsorted_names

        sorted_names = []
        seen = set()
        unsorted_set = set(unsorted_names)

        for name in reference_namelist:
            name = str(name)
            if name in unsorted_set and name not in seen:
                sorted_names.append(name)
                seen.add(name)

        for name in unsorted_names:
            name = str(name)
            if name not in seen:
                sorted_names.append(name)
                seen.add(name)

        return sorted_names

    def _read_filenames(self,basedir,filename):
        path=os.path.join(basedir,filename)
        if not os.path.isfile(path):
            return []
        with open(path,'r') as f:
            return [line.strip() for line in f if line.strip()]

    def _is_a_valid_directory_to_resume(self,base_dir):
        if not base_dir:
            return False
        base_dir=os.path.expanduser(os.path.expandvars(base_dir)) # environmental names, like $HOME
        return (
            os.path.isdir(base_dir) # checks if it's a directory, not a file for example
            and os.path.isfile(os.path.join(base_dir,'machine_status.pkl')) # is there such file
            and os.path.isfile(os.path.join(base_dir, self._actuator_selection_filename()))
            and os.path.isfile(os.path.join(base_dir, 'bpms.txt'))
        )

    def _save_names_if_missing(self,base_dir,filename,names):
        path=os.path.join(base_dir,filename)
        if os.path.isfile(path):
            return
        with open(path,'w') as f:
            for item in names:
                f.write(f"{item}\n")

    def _start_button_clicked(self):
        self.progressBar.setValue(0)
        self._set_directory_edit_enabled(False)
        self.stop_requested=False
        self.method = self.beam_change_method_combo.currentData()
        if self.thread and self.thread.isRunning():
            return  # already running
        if not self._apply_beam_change_controls():
            self._set_directory_edit_enabled(True)
            return
        if not self._validate_start() or not self._read_amplitude_settings():
            self._set_directory_edit_enabled(True)
            return

        selected_correctors = self._sort_actuators([item.text() for item in self.correctors_list.selectedItems()])

        if not selected_correctors:
            for i in range(self.correctors_list.count()):
                self.correctors_list.item(i).setSelected(True)
            selected_correctors = self._available_actuators()

        selected_bpms = self._sort_elements([item.text() for item in self.bpms_list.selectedItems()], which='bpms')
        self.selected_bpms = selected_bpms
        if not selected_bpms:
            for i in range(self.bpms_list.count()):
                self.bpms_list.item(i).setSelected(True)
            selected_bpms = self.interface.get_bpms()['names']

        resume_directory=os.path.expanduser(os.path.expandvars(self.working_directory_input.text()))
        is_valid_resume_directory=self.mode!=Mode.All and self._is_a_valid_directory_to_resume(resume_directory)
        if is_valid_resume_directory:
            saved_correctors=self._read_filenames(resume_directory, self._actuator_selection_filename())
            saved_bpms=self._read_filenames(resume_directory,'bpms.txt')
            if saved_correctors:
                selected_correctors = self._sort_actuators(saved_correctors)
            if saved_bpms:
                selected_bpms=self._sort_elements(saved_bpms,'bpms')
            self.selected_bpms=selected_bpms
            QMessageBox.information(self,"Resuming SysID", "Resuming SysID from a given directory")
        self._current_measuring_mode()

        self.mode_dirs={}
        project_name = self.interface.get_name()
        base = os.path.expanduser(os.path.expandvars("~/CERN-Flight_Simulator-Data"))

        for mode in self.modes_to_do:
            if len(self.modes_to_do)==1:
                d=resume_directory
            else:
                time_str=datetime.now().strftime("%Y%m%d_%H%M%S")
                d = os.path.join(base, f"{project_name}_{time_str}_{self.actuator_mode.name}_{self._mode_directory_name(mode)}")
            os.makedirs(d, exist_ok=True)
            self.mode_dirs[mode] = d
            self._save_names_if_missing(d, self._actuator_selection_filename(), selected_correctors)
            self._save_names_if_missing(d,'bpms.txt',selected_bpms)

        missing_machine_status = [
            os.path.join(d, 'machine_status.pkl')
            for d in self.mode_dirs.values()
            if not os.path.isfile(os.path.join(d, 'machine_status.pkl'))
        ]
        if missing_machine_status:
            machine_state = self.interface.get_state()
            for machine_status in missing_machine_status:
                machine_state.save(filename=machine_status)

        self.counter = 0
        self._selection = (selected_correctors, selected_bpms)
        if not self._launch_worker(*self._selection):
            self._set_directory_edit_enabled(True)

    def _launch_worker(self, correctors, bpms):
        try:
            initial_hkick = float(self.initial_hkick_settings.text())
            initial_vkick = float(self.initial_vkick_settings.text())
        except ValueError:
            QMessageBox.critical(self, "Invalid initial excitation", "Initial hkick/X and vkick/Y must be numbers.")
            return False
        try:
            Niter = int(self.niter_number.text())
        except ValueError:
            QMessageBox.critical(self, "Invalid number of iterations", "Niter must be an integer.")
            return False
        print(f"Niter: {Niter}")
        self._start_next_mode()
        n = len(correctors)
        self.thread = QThread()
        self.worker = self.WORKER_CLASS(self.interface, None, correctors, bpms, initial_hkick * np.ones(n), initial_vkick * np.ones(n),
                                        self.horizontal_excursion_spinbox.value(), self.vertical_excursion_spinbox.value(),
                                        self.max_horizontal_current_spinbox.value(), self.max_vertical_current_spinbox.value(),
                                        Niter, self.mode_dirs[self.current_mode], self.actuator_mode, state_class=self.state_class,
                                        initial_amplitudes=self._amplitude_overrides,
                                        min_scale=self._amplitude_scale[0], max_scale=self._amplitude_scale[1])
        self._report_amplitudes(self.worker)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.error.connect(self._on_worker_error)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self._on_mode_finished)
        self.worker.plot_data.connect(self.__update_plot)
        self.worker.progress.connect(self._update_progress)
        self.thread.start()
        return True

    def _switch_off_sextupoles(self):
        """Before a mode is measured (the combined window does this in its worker, with a record; 2026-12-11)."""
        self.interface.switch_off_sextupoles()

    def _reset_sextupoles(self):
        """After a mode is measured."""
        self.interface.reset_sextupoles()

    def _on_mode_finished(self):
        # Cleanup after thread is done
        try:
            if self.current_mode == Mode.Dispersion:
                self.interface.reset_energy(method=self.method)
            elif self.current_mode == Mode.Wakefield:
                self.interface.reset_intensity()
        except Exception as e:
            print(e)
            QMessageBox.warning(self, "Warning", "Could not confirm the machine returned to its nominal state.")
        finally:
            self._reset_sextupoles()
        print("Restoring initial correctors' settings...")
        machine_state = self.state_class(filename=os.path.join(self.mode_dirs[self.current_mode], "machine_status.pkl"))
        if self._restore_actuators_state(machine_state) is False:
            QMessageBox.warning(
                self, "SysID restore",
                "Not every corrector was set back at its saved current after this mode. Check the correctors on the machine.")
        self.progressBar.setValue(100)
        self.thread = None
        self.worker = None
        self.counter += 1
        if self.stop_requested or self.counter >= len(self.modes_to_do) or not self._launch_worker(*self._selection):
            self._set_directory_edit_enabled(True)
            self.__set_status_in_title("[Idle]")

    def __stop_button_clicked(self):
        self.stop_requested = True
        if self.worker:
            self.__set_status_in_title("[Stopping...]")
            self.worker.stop()
            self.progressBar.setValue(0)
        self.__set_status_in_title("[Idle]")
        print('SysID stopped.')

    def __pause_button_clicked(self):
        if self.worker:
            self.__set_status_in_title("[PAUSED]")
            self.worker.pause()

    def __unpause_button_clicked(self):
        if self.worker:
            mode = self.modes_to_do[self.counter]
            self.__set_status_in_title(f"[Running {self._mode_label(mode)} mode]")
            self.worker.unpause()

    def _device_position_on_bpm_axis(self, device_name, bpm_names):
        sequence = self.interface.get_sequence()
        device_position = sequence.index(device_name)
        bpm_position = [sequence.index(bpm) for bpm in bpm_names if bpm in sequence]
        for i, position in enumerate(bpm_position):
            if device_position < position:
                return i - 0.5
        return len(bpm_position) - 0.5

    def _draw_sysid_plot(self, plot, Diff_x, Err_x, Diff_y, Err_y, bpm_names, corrector):
        Diff_x=np.asarray(Diff_x).ravel()
        Diff_y=np.asarray(Diff_y).ravel()
        Err_x=np.asarray(Err_x).ravel()
        Err_y=np.asarray(Err_y).ravel()
        bpm_names=[str(x) for x in bpm_names]

        plot.figure.clear()
        plot.axes = plot.figure.add_subplot(111)
        n=min(len(Diff_x),len(Diff_y),len(Err_x),len(Err_y))
        scale=np.arange(n) # np.arange(start,stop,step) -> 0,n,1
        plot.axes.errorbar(scale, Diff_x, yerr=Err_x, lw=2, capsize=5, capthick=2, label="X")
        plot.axes.errorbar(scale, Diff_y, yerr=Err_y, lw=2, capsize=5, capthick=2, label="Y")
        device_x = self._device_position_on_bpm_axis(corrector.split(":")[0], bpm_names)
        plot.axes.axvline(device_x, linestyle='--', linewidth=2, color = "purple")
        plot.axes.text(device_x, plot.axes.get_ylim()[1], corrector, rotation=90, va="top", ha="right")
        plot.axes.legend(loc='upper left')
        plot.axes.set_xticks(scale)
        plot.axes.set_xticklabels(bpm_names[:n],rotation=90,fontsize=8)
        plot.axes.set_ylabel(f'Orbit [{self.bpm_unit}]')
        plot.axes.set_title(f"{self._actuator_label()} '{corrector}'")
        plot.axes.grid(color='#EEEEEE')
        plot.draw()
        plot.repaint()

    def __update_plot(self, Diff_x, Err_x, Diff_y, Err_y, bpm_names,corrector):
        self._last_plot_data = (
            np.asarray(Diff_x).copy(),
            np.asarray(Err_x).copy(),
            np.asarray(Diff_y).copy(),
            np.asarray(Err_y).copy(),
            [str(name) for name in bpm_names],
            str(corrector),
        )
        self._draw_sysid_plot(self.plot_widget, *self._last_plot_data)
        if self.sysid_plot_popup is not None and self.sysid_plot_popup.isVisible():
            self._draw_sysid_plot(self.sysid_plot_popup.plot, *self._last_plot_data)

    def _pick_and_load_data_dir(self):
        default_dir = os.path.join(self.cwd)
        os.makedirs(default_dir, exist_ok=True)
        folder = QFileDialog.getExistingDirectory(self, "Select data directory", default_dir)
        if not folder:
            return
        self.working_directory_input.setText(folder)

        if not self._is_a_valid_directory_to_resume(folder):
            return

        self._loading_func(elements_list=self.correctors_list, filename=self._actuator_selection_filename(), loading_name="Load Correctors", use_dialog=False, base_dir=folder)
        self._loading_func(elements_list=self.bpms_list, filename="bpms.txt", loading_name="Load BPMs", use_dialog=False, base_dir=folder)
        QMessageBox.information(self,"Directory loaded","Loaded directory data to be resumed.")

def main():
    app = QApplication(sys.argv)
    from machine_interfaces.Backend import SelectInterface
    interface = SelectInterface.choose_acc_and_interface()
    if interface is None:
        return 1

    project_name = interface.get_name()
    print(f"Selected interface: {project_name}")
    time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    dir_name = os.path.expanduser(f"~/CERN-Flight_Simulator-Data/{project_name}_{time_str}")
    window = MainWindow(interface=interface, dir_name=dir_name)
    window.show()
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())
