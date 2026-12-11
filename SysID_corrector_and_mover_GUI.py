"""SysID application that excites correctors and quadrupole movers in one run.

Correctors are measured as in SysID_GUI.py and movers as in SysID_QM_GUI.py, into the
same folder and with the same file names:

- corrector:        DATA_<corrector>_<p|m><iteration>.pkl
- quadrupole mover: DATA_<quadrupole>_<x|y>_<p|m><iteration>.pkl

so ComputeResponseMatrix_GUI.py (correctors) and ComputeResponseMatrix_QM_GUI.py
(quadrupole movers) can both be run on the folder. The selection is saved as
actuators.txt (everything, used to resume), correctors.txt and quadrupole_movers.txt.

Unlike SysID_QM_GUI.py, a mover excitation whose DATA file already exists is not
measured again in later iterations, so a stopped run resumes like the corrector SysID.

With "Use response bounds" (2026-12-09) each actuator is measured in attempts whose amplitude comes from a
lower bound (S/N of the downstream BPMs) and upper bounds (BPM reading, hardware); see
system_identification/amplitude_bounds.py and corrector-mover-bba-notes/sysid-requirements-review-1209.md.
"""

import collections
import dataclasses
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from enum import Enum

import numpy as np

try:
    from PyQt6.QtCore import pyqtSignal
    from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
                                 QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                                 QSpinBox, QWidget)
except ImportError:
    from PyQt5.QtCore import pyqtSignal
    from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
                                 QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                                 QSpinBox, QWidget)

from SysID_GUI import (
    MainWindow as CorrectorSysIDWindow,
    Worker as CorrectorWorker,
    AMPLITUDE_SMOOTHING,
    finite_abs_max,
    step_factor,
    update_amplitude,
)
from SysID_QM_GUI import QMWorker
from system_identification import amplitude_bounds as ab
from system_identification import sextupoles as sx
from system_identification.run_record import (SETTINGS_FILE, SysIDRecord, code_versions, excitation_entry,
                                              install_log, read_record, remove_log)
from system_identification.run_record import now as now_text

# Quadrupoles of the ATF2 extraction line whose movers can be driven: the final-focus
# quadrupoles. Their mover read-backs (x, y, roll) are present in the machine data of
# 2026-11-19; the extraction-line quadrupoles QF1X ... QF21X have no mover.
ATF2_EXT_MOVERS = (
    "QM16FF", "QM15FF", "QM14FF", "QM13FF", "QM12FF", "QM11FF",
    "QD10BFF", "QD10AFF", "QF9BFF", "QF9AFF", "QD8FF", "QF7FF", "QD6FF",
    "QF5BFF", "QF5AFF", "QD4BFF", "QD4AFF", "QF3FF", "QD2BFF", "QD2AFF",
    "QF1FF", "QD0FF",
)
# Interfaces (get_name()) for which only the movers listed here are offered.
USABLE_MOVERS = {"ATF2_Ext": ATF2_EXT_MOVERS, "ATF2_Ext_RFT": ATF2_EXT_MOVERS}

DEFAULT_MOVER_STEP_UM = 100.0
DEFAULT_MOVER_RANGE_UM = 1000.0
MOVER_TOLERANCE_UM = 15.0  # same tolerance as apply_qmag_xyroll in the ATF2 interfaces
# Correctors in A (real ATF2 Ext): their supplies read back in 1 mA steps (11/20, ZV9X: -0.00804 A written, -0.00800 A
# read), and InterfaceATF2_Ext.set_correctors gives up when the readback is not within 0.1 mA in 1 s (3 tries). On 11/19
# the 8 correctors whose amplitude was not a whole mA were not measured in the second round. So the settings are
# written in whole mA, and when the interface still gives up, a readback within 1 mA in 10 s is accepted (as BBA,
# beam-based-alignment 4e2350c; 2026-12-11). Correctors in gauss*m (RF-Track) are not rounded.
CORRECTOR_STEP_A = 1e-3
CORRECTOR_TOLERANCE_A = 1e-3
CORRECTOR_SETTLE_S = 10.0
# The setting before a move (corrector current, mover x / y / roll) is read up to this many times, 1 s apart
# (2026-12-11). A PV that does not answer gives NaN; before, that NaN became the + / - setting and was written to
# the supply (the model showed "+nan -> +nan A"). Still no value: the actuator is skipped, nothing is written.
SETTING_READS = 3
LOW_SNR = 3.0  # an excitation whose orbit change is below this many times the BPM noise is flagged


class CombinedMode(Enum):
    """Takes the place of ActuatorMode in folder names and saved settings."""
    KickerQM = "Correctors and quadrupole movers"


def read_selection_file(path):
    """Names in a selection file: one or more per line, separated by commas/spaces; '#' starts a comment."""
    names = []
    with open(path) as file:
        for line in file:
            names += [token for token in re.split(r"[,;\s]+", line.split("#", 1)[0]) if token]
    return names


def match_selection(requested, offered, movers, quadrupoles=()):
    """Match names from a selection file to the actuators offered in the list.

    Accepted spellings for a mover: QM15FF, qm15ff, QM15FF:x, QM15FF_y, and MQM15FF (the BPM on it).
    Returns (found, ignored): found in the order requested, ignored as {name: reason}.
    """
    offered = [str(name) for name in offered]
    by_key = {name.upper(): name for name in offered}
    mover_keys = {str(name).upper() for name in movers}
    quad_keys = {str(name).upper() for name in quadrupoles}
    found, ignored = [], {}
    for raw in requested:
        key = str(raw).strip().upper()
        candidates = [key]
        plane = re.match(r"^(.+?)[:_]([XY])$", key)
        if plane:
            candidates.append(plane.group(1))
        candidates += [candidate[1:] for candidate in list(candidates) if candidate.startswith("M")]
        match = next((by_key[c] for c in candidates if c in by_key and (c == key or c in mover_keys)), None)
        if match is not None:
            if match not in found:
                found.append(match)
        elif any(c in quad_keys for c in candidates):
            ignored[raw] = "quadrupole without a usable mover in this interface"
        else:
            ignored[raw] = "not in this window's list"
    return found, ignored


# A message box taller than the screen cannot be closed (its buttons are off the screen; 2026-12-10 evening):
# past this many lines the rest goes under "Show Details..." (a box that scrolls)
MESSAGE_MAX_LINES = 20


def show_message(parent, kind, title, text, max_lines=MESSAGE_MAX_LINES):
    """QMessageBox.information / warning / critical that stays on the screen (Esc closes it)."""
    text = str(text)
    lines = text.split("\n")
    if len(lines) <= max_lines:
        return getattr(QMessageBox, kind)(parent, title, text)
    box = QMessageBox(parent)
    box.setIcon({"information": QMessageBox.Icon.Information, "warning": QMessageBox.Icon.Warning,
                 "critical": QMessageBox.Icon.Critical}[kind])
    box.setWindowTitle(title)
    box.setText("\n".join(lines[:max_lines - 1])
                + f"\n... {len(lines) - max_lines + 1} more line(s) under 'Show Details...'")
    box.setDetailedText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.setEscapeButton(QMessageBox.StandardButton.Ok)
    return box.exec()


def _ignored_text(ignored):
    if not ignored:
        return ""
    return "Not selected:\n" + "\n".join(f"  {name}: {reason}" for name, reason in ignored.items())


def selection_report(filename, found, ignored, movers):
    """Text shown (and printed) after loading a selection file."""
    mover_set = set(movers)
    correctors = [name for name in found if name not in mover_set]
    chosen_movers = [name for name in found if name in mover_set]
    lines = [f"Loaded {os.path.basename(filename)}:",
             f"  correctors ({len(correctors)}): {', '.join(correctors) or 'none'}",
             f"  quadrupole movers ({len(chosen_movers)}): {', '.join(chosen_movers) or 'none'}"]
    if ignored:
        lines.append(_ignored_text(ignored))
        if any("mover" in reason for reason in ignored.values()) and movers:
            lines.append(f"  Movers offered here: {', '.join(movers)}")
    return "\n".join(lines)


def usable_movers(interface):
    """Quadrupole movers this interface can drive, in the interface's beamline order."""
    if not hasattr(interface, "apply_qmag_xyroll") or not hasattr(interface, "get_quadrupole_movers_names"):
        return []
    names = [str(name) for name in interface.get_quadrupole_movers_names()]
    allowed = USABLE_MOVERS.get(interface.get_name())
    if allowed is not None:
        names = [name for name in names if name in allowed]
    return names


class BeamLost(Exception):
    """Raised inside one attempt when a state (or the probe) has no beam; the attempt is taken again."""


class CombinedWorker(QMWorker):
    """Run the corrector and quadrupole-mover excitations of one SysID in beamline order."""

    bounds_report = pyqtSignal(object)  # one dict per judged +/- pair (response bounds only)
    beam_lost = pyqtSignal(str)         # the run paused because there was no beam
    state_report = pyqtSignal(object)   # the readings of each state as soon as it is taken (monitor, 2026-12-10)

    def __init__(self, *args, movers=(), mover_initial_um=(DEFAULT_MOVER_STEP_UM, DEFAULT_MOVER_STEP_UM),
                 mover_max_range_um=(DEFAULT_MOVER_RANGE_UM, DEFAULT_MOVER_RANGE_UM), corrector_unit="", bpm_unit="mm",
                 record=None, bounds=None, noise_file="", sequence=None, reference_folder="", **kwargs):
        super().__init__(*args, **kwargs)
        self.record = record
        self._stop_requested = False
        self._abort_reason = ""
        self.corrector_unit = corrector_unit
        self.bpm_unit = bpm_unit
        self.actuator_mode = CombinedMode.KickerQM
        self.movers = set(movers)
        self.mover_max_x, self.mover_max_y = (float(value) for value in mover_max_range_um)
        self.hkicks = np.asarray(self.hkicks, dtype=float)
        self.vkicks = np.asarray(self.vkicks, dtype=float)
        for index, name in enumerate(self.correctors):
            if name in self.movers:
                self.hkicks[index], self.vkicks[index] = (float(value) for value in mover_initial_um)
        self._apply_initial_amplitudes()  # again: the per-actuator file also overrides the mover defaults
        # response bounds (None = the earlier automatic adjustment to the target orbit excursion)
        self.bounds = bounds
        self._live = {}
        self.noise_file = noise_file or ""
        self.noise = None
        self.reference_folder = reference_folder or ""
        self.reference = None  # ab.ReferenceResponse: first amplitudes from an earlier SysID
        self._sequence = list(sequence) if sequence is not None else self._read_sequence()
        self._baseline = None  # latest estimate of the orbit with nothing moved, {"x", "y"} in self.bpms order
        self.outcomes = []     # (label, iteration, decision, reason, attempts, amplitude, n_ok, n_down, max |dO|)
        self.sextupoles_to_restore = None  # {name: value} once this worker has switched them off (sextupoles.py)

    def _switch_off_sextupoles(self):
        """FF sextupoles to 0 for the whole SysID, before the noise measurement; the window sets them back when the
        run ends (finished, STOP or error). Raises SextupoleError when they do not read 0 (2026-12-11)."""
        names = sx.names_of(self.interface)
        if not names:
            print("Sextupoles: this interface has none; nothing switched")
            return
        now = sx.read(self.interface, names)
        setpoints = {n: v[0] for n, v in now.items()}
        missing = sx.unread(setpoints) + [n for n in names if n not in setpoints]
        if missing:  # 2026-12-11: without the values read now they could not be set back: switch nothing
            raise sx.SextupoleError(f"the sextupoles {', '.join(missing)} gave no value at START; SysID stops before "
                                    f"anything is switched or moved")
        earlier = (self.record.data.get("sextupoles") if self.record is not None else None) or {}
        restore, source = sx.values_to_restore(setpoints, earlier)
        print(f"Sextupoles at START: {sx.text(setpoints)}")
        if sx.all_zero(restore.values()):
            print("  WARNING: every sextupole is already 0 at START (nothing to set back at the end). If they should "
                  "be on, ask the operators for their values: they are not known here")
        elif source != "read at START":
            print(f"  they read 0 now: the values set back at the end are those of {source}: {sx.text(restore)}")
        self.sextupoles_to_restore = restore
        if self.record is not None:
            self.record.update_sextupoles({"before": restore, "source": source, "read_at_start": setpoints,
                                           "off_at": now_text(), "restored_at": None})
            self.record.add_event("sextupoles off", {"before": restore, "source": source})
        if sx.all_zero(setpoints.values()) and sx.all_zero(v[1] for v in now.values()):
            return
        ok, reading, waited, off = sx.set_and_wait(self.interface, {n: 0.0 for n in names})
        if not ok:
            raise sx.SextupoleError(
                f"the sextupoles did not read 0 within {sx.WAIT_S:g} s ({sx.off_text({n: 0.0 for n in names}, off)}). "
                f"SysID stops here; they are set back to {sx.text(restore)}")
        print(f"Sextupoles switched off (all within {sx.TOLERANCE:g} of 0 after {waited:.1f} s); set back when the run ends")

    def _read_sequence(self):
        try:
            return [str(name) for name in self.interface.get_sequence()]
        except Exception:
            return []

    def set_live_bounds(self, snr_min=None, fraction_min=None, change_min=None):
        """Called from the window while the run goes on; used from the next judged pair."""
        if change_min is not None:
            self._live["change_min"] = float(change_min)
        if snr_min is not None:
            self._live["snr_min"] = float(snr_min)
        if fraction_min is not None:
            self._live["fraction_min"] = float(fraction_min)

    def _settings_now(self):
        return dataclasses.replace(self.bounds, **self._live) if self._live else self.bounds

    # --- run, stop and the record --------------------------------------------------------
    def run(self):
        # As Worker.run, and the record gets how the run ended.
        status, reason = "finished", ""
        try:
            self._run_impl()
            if self._stop_requested:
                status, reason = "stopped", "STOP pressed"
            elif self._abort_reason:
                status, reason = "stopped", self._abort_reason
        except Exception as exc:
            self.running = False
            status, reason = "error", str(exc)
            print(f"SysID error: {exc}")
            self.error.emit(str(exc))
        finally:
            if self.record is not None:
                self.record.end(status, reason)
            self.finished.emit()

    def stop(self):
        self._stop_requested = True
        super().stop()

    def _record_pair(self, name, axis, iteration, half_kick, unit, plus, minus, planes, next_kick, bounds=None):
        """Add the measured +/- pair to the record and flag an orbit change that is close to the BPM noise."""
        try:
            entry = excitation_entry(name, axis, iteration, half_kick, unit, plus, minus, self.bpms, planes,
                                     getattr(self.interface, "nsamples", 1), next_kick)
        except Exception as exc:
            print(f"  WARNING: could not evaluate {name} for the record ({exc})")
            return
        if bounds is not None:
            entry["bounds"] = bounds
        if self.record is not None:
            self.record.add_excitation(entry)
        if bounds is not None:
            return  # the bounded measurement prints its own line (new S/N), not the older signal/noise
        snr = entry["best_snr"]["snr"]
        label = name if axis is None else f"{name}:{axis}"
        text = (f"  {label}: signal/noise {snr:.1f} at {entry['best_snr']['at_bpm']} ({entry['best_snr']['plane']}), "
                f"{entry['shots']} shot(s)")
        if snr < LOW_SNR:
            text += (f"  WARNING: the orbit change is close to the BPM noise; this response is unreliable "
                     f"(increase the excitation or BPM samples)")
        print(text)

    # --- bookkeeping -------------------------------------------------------------------
    def _checkpoint(self):
        """Wait while paused; return False once the run has been stopped."""
        if self.running and self.paused:
            self._await_user()
        return self.running

    def _excitations(self, name):
        return (("x", "+"), ("x", "-"), ("y", "+"), ("y", "-")) if name in self.movers else ((None, "+"), (None, "-"))

    def _file(self, name, axis, sign, iteration):
        if axis is None:
            return os.path.join(self.output_dir, f"DATA_{name}_{'p' if sign == '+' else 'm'}{iteration:04d}.pkl")
        return self._data_filename(name, axis, sign, iteration)

    def _step_done(self, name, axis, iteration):
        return all(os.path.isfile(self._file(name, axis, sign, iteration)) for sign in "+-")

    def _report(self, diff_x, err_x, diff_y, err_y, label):
        self.plot_data.emit(diff_x, err_x, diff_y, err_y, self.bpms, label)
        self.progress_value += 1
        self.progress.emit(int(self.progress_value / self._total_steps * 100))

    def _orbit_difference(self, plus, minus):
        orbit_plus, orbit_minus = plus.get_orbit(self.bpms), minus.get_orbit(self.bpms)
        diff_x = (orbit_plus["x"] - orbit_minus["x"]) / 2.0
        diff_y = (orbit_plus["y"] - orbit_minus["y"]) / 2.0
        err_x, err_y = ab.difference_error(orbit_plus, orbit_minus)  # 2026-12-11: divided by the shots, with the 1/2
        return diff_x, err_x, diff_y, err_y

    def _pause_after_measurement(self, seconds):
        start = time.monotonic()
        while self.running and time.monotonic() - start < seconds:
            time.sleep(0.05)

    def _mover_readback(self, magnet, axis):
        """(setpoint, encoder) of one mover plane [um]; NaN where the interface has no such value."""
        try:
            q = self.interface.get_quadrupoles([magnet])
        except Exception as exc:
            print(f"  {magnet}: could not read the mover back ({exc})")
            return np.nan, np.nan
        names = [str(name) for name in q.get("names", [])]
        if magnet not in names:
            return np.nan, np.nan
        index = names.index(magnet)
        values = []
        for key in (f"{axis}des", f"{axis}act"):
            arr = np.asarray(q.get(key, []), dtype=float).ravel()
            values.append(float(arr[index]) if arr.size > index else np.nan)
        return tuple(values)

    def _report_move(self, magnet, axis, before, after, target):
        """Print the setpoint and the encoder change after a move, and warn if the mover is not where requested.

        The encoder is compared by the amount it moved, whatever its sign: on ATF2 the x encoders of
        QF1FF and QD0FF count opposite to the setpoint.
        """
        setpoint, encoder = after
        text = f"  {magnet} {axis}: setpoint read back {setpoint:+.1f} um"
        problems = []
        if np.isfinite(setpoint) and abs(setpoint - target) > MOVER_TOLERANCE_UM:
            problems.append(f"setpoint {setpoint - target:+.1f} um from the request")
        requested = target - before[0] if np.isfinite(before[0]) else np.nan
        moved = encoder - before[1]
        if np.isfinite(moved):
            text += f", encoder moved {moved:+.1f} um"
            if np.isfinite(requested) and abs(abs(moved) - abs(requested)) > MOVER_TOLERANCE_UM:
                problems.append(f"encoder moved {abs(moved):.1f} um instead of {abs(requested):.1f} um")
            if (np.isfinite(requested) and min(abs(requested), abs(moved)) > MOVER_TOLERANCE_UM
                    and np.sign(moved) != np.sign(requested)):
                text += " (encoder counts opposite to the setpoint)"
        print(text + ("  WARNING: " + "; ".join(problems) if problems else ""))

    # --- main loop ---------------------------------------------------------------------
    def _run_impl(self):
        self.running = True
        self.paused = False
        self.progress_value = 0
        pending = sum(
            not self._step_done(name, axis, iteration)
            for iteration in range(self.Niter)
            for name in self.correctors
            for axis in (("x", "y") if name in self.movers else (None,))
        )
        self._total_steps = max(pending, 1)
        self._switch_off_sextupoles()
        movers = [name for name in self.correctors if name in self.movers]
        correctors = [name for name in self.correctors if name not in self.movers]
        print(f"SysID correctors + movers: {len(correctors)} correctors [{self.corrector_unit}] "
              f"({', '.join(correctors) or 'none'}), {len(movers)} quadrupole movers [um] ({', '.join(movers) or 'none'}), "
              f"{self.Niter} iteration(s), {pending} excitation(s) to measure")
        if self.bounds is not None:
            s = self.bounds
            rule = (f"accept when the largest downstream |dO| >= {s.change_min:g} {self.bpm_unit} (S/N {s.snr_min:g} "
                    f"only drawn and counted), raise <= x{s.change_max_raise:g}, "
                    + ("a pair below the target at a limit or the last attempt is kept" if s.keep_at_limit
                       else "an actuator that cannot reach the target is skipped")
                    if s.criterion == ab.CRITERION_CHANGE
                    else f"S/N >= {s.snr_min:g} at {s.fraction_min:.0%} of the downstream BPMs")
            print(f"Response bounds: {rule}; "
                  + (f"|change from the orbit before| <= {s.reading_limit:g} {self.bpm_unit}" if s.limit_on == ab.LIMIT_CHANGE
                     else f"|reading| <= {s.reading_limit:g} {self.bpm_unit}") + f" (margin {s.margin:g}); "
                  f"|corrector| <= {s.corrector_limit:g} {self.corrector_unit}, |mover| <= {s.mover_limit_um:g} um; "
                  f"{s.max_attempts} attempt(s)" + ("" if s.criterion == ab.CRITERION_CHANGE else f", raise <= x{s.max_raise:g}")
                  + ("" if s.jump_and_beam_checks else "; no jump / no-beam checks"))
            if not self._ict_available():
                self.running = False
                return
            self.noise = self._prepare_noise()
            if self.noise is None:
                self.running = False
                return
            if self._baseline is None and (self.bounds.probe_shots > 0 or self.reference_folder):
                self._read_baseline()
            if self.reference_folder:
                self.reference = self._load_reference()

        for iteration in range(self.Niter):
            if not self._checkpoint():
                break
            for index, name in enumerate(self.correctors):
                if not self._checkpoint():
                    break
                if self.bounds is not None:
                    for axis in (("x", "y") if name in self.movers else (None,)):
                        if not self._checkpoint():
                            break
                        self._measure_bounded(index, name, iteration, axis)
                elif name in self.movers:
                    self._measure_mover(index, name, iteration)
                else:
                    self._measure_corrector(index, name, iteration)
        if self.bounds is not None:
            self._print_outcomes()
            if self.running and self.bounds.noise_at_end:
                self._measure_noise("end")
        self.running = False

    # --- response bounds: noise, beam, probe ------------------------------------------------
    def _ict_available(self):
        """With the ICT check on, the chosen charge monitor must be one this interface reads; else stop at START."""
        s = self.bounds
        if not s.ict_check:
            return True
        try:
            names = [str(n) for n in self.interface.get_icts().get("names", [])]
        except Exception as exc:
            names, error = [], f" ({exc})"
        else:
            error = ""
        if s.ict_name in names:
            value = ab.ict_value(self.interface.get_icts([s.ict_name]), s.ict_name)
            print(f"Beam check also from the ICT {s.ict_name}: no beam below {s.ict_min:g} (reads {value:.3g} now)")
            return True
        shown = ", ".join(names[:12]) + (" ..." if len(names) > 12 else "")
        reason = (f"the ICT '{s.ict_name}' is not read by this interface{error} (it reads: {shown or 'none'}). "
                  f"Choose one of these, or untick 'No beam: ICT'")
        print(f"Stopping SysID: {reason}")
        self._abort_reason = reason
        self.error.emit(reason)
        return False

    def _state_beam_check(self, state, settings, sigma_x=None, sigma_y=None):
        """(ok, reason) of one state: the BPM checks (beam_check), then the ICT of the state when that check is on."""
        if not settings.jump_and_beam_checks:
            return True, ""
        ok, reason = ab.beam_check(*ab.state_shots(state, self.bpms), settings, sigma_x, sigma_y)
        if ok and settings.ict_check:
            ok, reason = ab.ict_check(state.get_icts(), settings)
        return ok, reason

    def _prepare_noise(self):
        """The sigma table of this run: the chosen file, else the newest one in the folder, else measured now."""
        try:
            if self.noise_file:
                table = ab.NoiseTable.from_csv(self.noise_file, self.bpm_unit)
                print(f"BPM noise from {self.noise_file}")
            else:
                existing = ab.newest_noise_table(self.output_dir)
                if existing:
                    table = ab.NoiseTable.from_csv(existing, self.bpm_unit)
                    print(f"BPM noise from {existing} (measured by an earlier START on this folder)")
                else:
                    table = self._measure_noise("start")
                    if table is None:
                        return None
                    table.measured_now = True
        except Exception as exc:
            print(f"Stopping SysID: no usable BPM noise table ({exc})")
            self._abort_reason = f"no usable BPM noise table ({exc})"
            return None
        # no sigma at all in a plane: an error that stops the run with a message (2026-12-10 evening; before, every
        # actuator was skipped as "no downstream BPM with a noise value" within seconds)
        ab.require_sigma(table, self.bpms)
        missing = [name for name in self.bpms if name not in table.sigma_x and name not in table.sigma_y]
        print("  " + table.summary(self.bpms, self.bpm_unit))
        if not getattr(table, "measured_now", False) and not self._noise_file_matches(table):
            return None
        if missing:
            print(f"  no sigma for {', '.join(missing)}: these BPMs are left out of the S/N checks")
        if self.record is not None:
            self.record.add_event("noise", {"source": table.source, "taken_at": table.taken_at,
                                            "missing": missing})
        return table

    def _noise_file_matches(self, table):
        """A sigma table from a file: read a few shots with nothing changed and stop the run (with the reason) when
        the BPMs spread much more than the file says (every pair would be retried as an orbit jump)."""
        old = getattr(self.interface, "nsamples", 1)
        try:
            self.interface.nsamples = max(10, int(old or 0))
            state = self.interface.get_state()
        finally:
            self.interface.nsamples = old
        x, y = ab.state_shots(state, self.bpms)
        ok, _ = self._state_beam_check(state, self.bounds)
        if not ok:
            return True   # no beam now: the beam checks of the pairs will pause
        ok, reason = ab.noise_file_check(x, y, table.sigma(self.bpms, "x"), table.sigma(self.bpms, "y"),
                                         self.bpms, self.bounds)
        if ok:
            return True
        print(f"Stopping SysID: {reason}")
        self._abort_reason = reason
        if self.record is not None:
            self.record.add_event("noise file does not match", {"source": table.source, "reason": reason})
        self.error.emit(reason)
        return False

    def _measure_noise(self, when):
        """Read noise_shots shots with nothing changed; keep the raw shots (NOISE_*.pkl) and the sigma table."""
        shots = max(3, int(self.bounds.noise_shots))
        while self.running:
            print(f"Measuring the BPM noise ({when} of the run): {shots} shots with nothing changed...")
            old = getattr(self.interface, "nsamples", 1)
            try:
                self.interface.nsamples = shots
                state = self.interface.get_state()
            finally:
                self.interface.nsamples = old
            x, y = ab.state_shots(state, self.bpms)
            ok, reason = self._state_beam_check(state, self.bounds)
            if not ok:
                self._pause_for_beam(f"noise measurement: {reason}")
                continue
            state_file, table_file = ab.noise_file_names(self.output_dir)
            state.save(filename=state_file)
            taken_at = datetime.now().isoformat(timespec="seconds")
            shots_file = ab.shots_csv_name(state_file)
            try:  # the raw shots as CSV too (layout of the BPM export xlsx), to compute sigma again in any way later
                ab.write_shots_csv(shots_file, self.bpms, x, y, self.bpm_unit, taken_at=taken_at, icts=state.get_icts())
            except Exception as exc:  # never stops the measurement: the shots are in the pkl as well
                print(f"  WARNING: raw shots not written as CSV ({exc})")
                shots_file = None
            table = ab.NoiseTable.from_shots(self.bpms, x, y, source=state_file, taken_at=taken_at, settings=self.bounds)
            ok, reason = ab.noise_check(table, self.bpms, self.bounds)
            if not ok:
                self._pause_for_beam(f"noise measurement: {reason}")
                continue
            excluded = [sum(v) for v in table.shots_excluded.values()]
            if excluded and np.median(excluded) > 0.2 * 2 * len(x):
                print(f"  WARNING: about {np.median(excluded) / 2:.0f} of {len(x)} shots per BPM were left out of the "
                      f"noise (no beam, repeated or far off); check the beam")
            table.to_csv(table_file, self.bpm_unit)
            orbit = ab.state_orbit(state, self.bpms)
            self._baseline = {"x": orbit["x"], "y": orbit["y"]}
            print(f"  noise saved: {os.path.basename(state_file)} (shots)"
                  + (f", {os.path.basename(shots_file)} (shots as CSV)" if shots_file else "")
                  + f", {os.path.basename(table_file)} (sigma)")
            if self.record is not None:
                self.record.add_event("noise measured", {"when": when, "shots": shots, "state": state_file,
                                                         "shots_csv": shots_file, "table": table_file})
            return table
        return None

    def _load_reference(self):
        """Response of an earlier SysID folder, for the first amplitude of each actuator (None if not usable)."""
        movers = [name for name in self.correctors if name in self.movers]
        try:
            reference = ab.ReferenceResponse.from_folder(self.reference_folder, self.bpms, self.correctors, movers,
                                                         load_state=lambda path: self.state_class(filename=path))
        except Exception as exc:
            print(f"WARNING: first amplitudes not taken from {self.reference_folder} ({exc}); the initial values are used")
            return None
        if reference.unit and self.corrector_unit and reference.unit != self.corrector_unit:
            print(f"  reference corrector unit {reference.unit!r} differs from {self.corrector_unit!r}: "
                  f"only its movers are used")
            reference.gains = {k: v for k, v in reference.gains.items() if ":" in k}
        found = sorted(reference.gains)
        missing = [label for name in self.correctors
                   for label in ((f"{name}:x", f"{name}:y") if name in self.movers else (str(name),))
                   if label not in reference.gains]
        print(f"First amplitudes from the response in {self.reference_folder}: {len(found)} actuator(s) found"
              + (f"; not there (initial values used): {', '.join(missing)}" if missing else ""))
        if self.record is not None:
            self.record.add_event("reference", {"folder": self.reference_folder, "found": found, "missing": missing})
        return reference if found else None

    def _read_baseline(self):
        """Orbit with nothing moved, the reference of the probe: before the first actuator and after each RESUME
        from a beam stop (the orbit may have changed). Kept as it was if these shots have no beam."""
        old = getattr(self.interface, "nsamples", 1)
        try:
            self.interface.nsamples = max(3, int(self.bounds.probe_shots))
            state = self.interface.get_state()
        finally:
            self.interface.nsamples = old
        sigma = (self.noise.sigma(self.bpms, "x"), self.noise.sigma(self.bpms, "y")) if self.noise is not None else (None, None)
        ok, reason = self._state_beam_check(state, self.bounds, *sigma)
        if not ok:
            print(f"  orbit before not read again ({reason}); the earlier one is kept")
            return False
        orbit = ab.state_orbit(state, self.bpms)
        self._baseline = {"x": orbit["x"], "y": orbit["y"]}
        return True

    def _pause_for_beam(self, reason):
        """No beam: tell the window, then wait for RESUME (or STOP). The caller has put the actuator back."""
        text = (f"NO BEAM: {reason}. Nothing was saved for this state and the actuator is back at its value. "
                f"Press RESUME when the beam is back (or STOP, then START later on the same folder).")
        print(text)
        if self.record is not None:
            self.record.add_event("no beam", {"reason": reason})
        self.beam_lost.emit(reason)
        self.paused = True
        self._await_user()

    def _probe(self, amplitude, upstream=None):
        """A few fresh shots right after the setting; (beam ok, reason, reading ok, safe amplitude)."""
        s = self.bounds
        old = getattr(self.interface, "nsamples", 1)
        try:
            self.interface.nsamples = max(1, int(s.probe_shots))
            bpms = self.interface.get_bpms(list(self.bpms))
        finally:
            self.interface.nsamples = old
        order = {str(name): i for i, name in enumerate(bpms["names"])}
        x_raw = np.atleast_2d(np.asarray(bpms["x"], float))
        y_raw = np.atleast_2d(np.asarray(bpms["y"], float))
        columns = [order.get(n) for n in self.bpms]
        x_all = np.array([[row[c] if c is not None else np.nan for c in columns] for row in x_raw])
        y_all = np.array([[row[c] if c is not None else np.nan for c in columns] for row in y_raw])
        x, y = x_all[-1], y_all[-1]
        base = self._baseline or {}
        beam_ok, reason = ab.probe_beam_check(x_all, y_all, self.noise.sigma(self.bpms, "x"), self.noise.sigma(self.bpms, "y"),
                                              base.get("x"), base.get("y"), upstream, s)
        if not beam_ok:
            return False, reason, True, amplitude
        if s.ict_check:
            beam_ok, reason = ab.ict_check(self.interface.get_icts([s.ict_name]), s)
            if not beam_ok:
                return False, f"probe: {reason}", True, amplitude
        if self._baseline is None:
            return True, "", True, amplitude
        ok, reason, safe = ab.probe_check(self.bpms, x, y, self._baseline["x"], self._baseline["y"], amplitude, s)
        return True, reason, ok, safe

    # --- response bounds: one actuator (a corrector, or one plane of a mover) -------------------
    def _decision_key(self, label, iteration):
        return f"{label}#{iteration}"

    def _earlier_decision(self, label, iteration):
        if self.record is None:
            return None
        return (self.record.data.get("decisions") or {}).get(self._decision_key(label, iteration))

    def _set_decision(self, label, iteration, info):
        if self.record is not None:
            self.record.set_decision(self._decision_key(label, iteration), info)

    def _actuator_controls(self, index, name, axis):
        """What to move: (before, amplitude, hardware room, planes, unit, apply(value), restore())."""
        interface = self.interface
        s = self.bounds
        if axis is not None:
            x0, y0, roll0 = self._read_before(lambda: self._quadrupole_state(interface, name) or (np.nan,) * 3,
                                              f"{name}:{axis}")
            before = (x0 if axis == "x" else y0) if np.all(np.isfinite([x0, y0, roll0])) else np.nan
            cap = self.mover_max_x if axis == "x" else self.mover_max_y
            room = ab.hardware_room(before, s.mover_limit_um, cap)
            amplitude = float(self.hkicks[index] if axis == "x" else self.vkicks[index])

            def apply(value):
                reading = self._mover_readback(name, axis)
                if axis == "x":
                    interface.apply_qmag_xyroll(name, value, y0, roll0)
                else:
                    interface.apply_qmag_xyroll(name, x0, value, roll0)
                self._report_move(name, axis, reading, self._mover_readback(name, axis), value)
                return True

            def restore():
                interface.apply_qmag_xyroll(name, x0, y0, roll0)
                return True

            return before, amplitude, room, (axis,), "um", apply, restore
        if name in self.hcorrs:
            plane, amplitude, cap = "x", float(self.hkicks[index]), float(self.max_curr_h)
        elif name in self.vcorrs:
            plane, amplitude, cap = "y", float(self.vkicks[index]), float(self.max_curr_v)
        else:
            print(f"Corrector {name} not in h/v correctors")
            return None
        before = self._read_before(
            lambda: float(np.asarray(interface.get_correctors(name)["bdes"], dtype=float).ravel()[0]) + 0.0, name)
        room = ab.hardware_room(before, s.corrector_limit)
        if cap > 0:  # Max strength of the window: the setting is clamped there, so keep both sides inside it
            room = min(room, cap - abs(before))

        def apply(value):
            return self._write_corrector(name, ab.on_grid(value, self._corrector_step()))

        def restore():
            return self._write_corrector(name, before)

        return before, amplitude, room, (plane,), self.corrector_unit, apply, restore

    def _read_before(self, read, label):
        """read() up to SETTING_READS times, 1 s apart, until every value is a number (2026-12-11)."""
        value = read()
        for attempt in range(1, SETTING_READS + 1):
            if attempt > 1:
                value = read()
            if np.all(np.isfinite(np.asarray(value, dtype=float))):
                return value
            more = "; reading again in 1 s" if attempt < SETTING_READS else ""
            print(f"  {label}: the setting before the move gave no value (read {attempt}/{SETTING_READS}){more}")
            if attempt < SETTING_READS:
                self._pause_after_measurement(1.0)
        return value

    def _corrector_step(self):
        """Step of the corrector supplies: 1 mA when the correctors are in A (the machine), else 0 (no rounding)."""
        return CORRECTOR_STEP_A if str(self.corrector_unit).strip() == "A" else 0.0

    def _write_corrector(self, name, value):
        """Set one corrector. In A: when the interface gives up on its 0.1 mA readback check, wait up to
        CORRECTOR_SETTLE_S for a readback within CORRECTOR_TOLERANCE_A (2026-12-11)."""
        if self.interface.set_correctors(name, value) is not False:
            return True
        if not self._corrector_step():
            return False
        t0, readback = time.monotonic(), float("nan")
        while True:
            try:
                readback = float(np.asarray(self.interface.get_correctors(name)["bact"], dtype=float).ravel()[0])
            except Exception:
                readback = float("nan")
            if abs(readback - value) <= CORRECTOR_TOLERANCE_A + 1e-12:
                print(f"  {name}: readback {readback:+.4f} A is within {CORRECTOR_TOLERANCE_A * 1e3:g} mA of "
                      f"{value:+.4f} A after {time.monotonic() - t0:.1f} s more (the interface wants 0.1 mA): continuing")
                return True
            if time.monotonic() - t0 >= CORRECTOR_SETTLE_S:
                print(f"  {name}: readback {readback:+.4f} A, target {value:+.4f} A: not within "
                      f"{CORRECTOR_TOLERANCE_A * 1e3:g} mA after {CORRECTOR_SETTLE_S:g} s")
                return False
            time.sleep(0.2)

    def _measure_bounded(self, index, name, iteration, axis):
        """Attempts at one actuator: probe, + and -, judge (amplitude_bounds.evaluate_pair), accept / retake / skip."""
        label = f"{name}:{axis}" if axis else str(name)
        earlier = self._earlier_decision(label, iteration)
        files = {sign: self._file(name, axis, sign, iteration) for sign in "+-"}
        complete = all(os.path.isfile(path) for path in files.values())
        if earlier and earlier.get("final") and str(earlier.get("decision", "")).startswith("skipped") \
                and not complete and not self.bounds.retry_skipped:
            print(f"{label}: skipped in an earlier run ({earlier.get('reason')}); not measured again "
                  f"(press 'Retake skipped actuators' to take it again)")
            self._finish_actuator(label, iteration, earlier, measured_now=False)
            return
        if earlier and earlier.get("final") and ab.is_accepted(earlier.get("decision")) and complete:
            # kept as it was judged then (amplitude, attempts, lower bound of that run); not judged again
            print(f"{label}: accepted in an earlier run ({earlier.get('reason', '')}); the pair in the folder is kept")
            if earlier.get("amplitude"):
                self._set_amplitude(index, axis, name, float(earlier["amplitude"]))
            self._finish_actuator(label, iteration, earlier, measured_now=False)
            return
        controls = self._actuator_controls(index, name, axis)
        if controls is None:
            return
        before, amplitude, room, planes, unit, apply, restore = controls
        attempt = 0
        if not np.isfinite(before):  # 2026-12-11: never move from a setting that could not be read
            info = {"decision": ab.SKIP_UNREAD, "attempts": 0, "amplitude": amplitude, "final": True,
                    "reason": f"the setting before the move gave no value in {SETTING_READS} reads; nothing written"}
            print(f"{label}: {info['decision']} ({info['reason']})")
            self._set_decision(label, iteration, info)
            self._finish_actuator(label, iteration, info, measured_now=False)
            return
        if complete and not earlier:
            # a pair with no decision (taken before the bounds were used, or the program ended before judging it):
            # judge it with the amplitude it was taken with, as the record has it
            recorded = self._recorded_amplitude(name, axis, iteration)
            if recorded:
                amplitude = recorded
        upstream, downstream, own = ab.bpm_sides(name, self.bpms, self._sequence, mover=axis is not None)
        sigma_x, sigma_y = self.noise.sigma(self.bpms, "x"), self.noise.sigma(self.bpms, "y")
        if (self.reference is not None and not earlier and not any(os.path.isfile(f) for f in files.values())
                and (self.initial_amplitudes_used.get(label) or {}).get("from") != "file"):
            amplitude = self._reference_amplitude(label, amplitude, room, planes, unit, downstream, sigma_x, sigma_y)
        if earlier and not earlier.get("final"):
            attempt = int(earlier.get("attempts", 0))
            amplitude = float(earlier.get("next_amplitude") or amplitude)
            print(f"{label}: continuing after attempt {attempt}, amplitude {amplitude:.5g} {unit}")
        elif (earlier and earlier.get("decision") == ab.SKIP_ATTEMPTS and earlier.get("next_amplitude")
              and self.bounds.criterion != ab.CRITERION_CHANGE):
            # S/N method: retried on purpose: go on from where the attempts ran out, not from the initial amplitude again
            amplitude = float(earlier["next_amplitude"])
            print(f"{label}: retried after '{ab.SKIP_ATTEMPTS}'; new attempts from {amplitude:.5g} {unit}")
        elif earlier and str(earlier.get("decision", "")).startswith("skipped"):
            # 'Retake skipped actuators' (2026-12-10 evening): as an actuator not taken yet, from the initial amplitude.
            # The amplitude where the tries ran out is not used: after a beam stop it was lowered for nothing.
            print(f"{label}: retaken after '{earlier.get('decision')}'; {self.bounds.max_attempts} new tries from the "
                  f"initial amplitude {amplitude:.5g} {unit}")
        if room <= 0:
            info = {"decision": ab.SKIP_HARDWARE, "reason": f"setting {before:+.5g} {unit} is already at the limit",
                    "attempts": attempt, "amplitude": amplitude, "final": True}
            print(f"{label}: {info['decision']} ({info['reason']})")
            self._set_decision(label, iteration, info)
            self._finish_actuator(label, iteration, info, measured_now=False)
            return
        if amplitude > room:
            print(f"{label}: amplitude {amplitude:.5g} -> {room:.5g} {unit} so that both sides stay inside the hardware limit")
            amplitude = room
        if not np.any(upstream) and not np.any(downstream & ~own):
            print(f"  WARNING: {name} was not found in the sequence; every BPM counts as downstream")
        result = None
        best_below = None  # the complete pair below the target that moved the most (kept if the tries run out)

        if self.bounds.limit_on == ab.LIMIT_CHANGE and self.bounds.probe_shots > 0:
            # the change is counted from the orbit right before this actuator is moved (2026-12-10 evening)
            self._read_baseline()
        beam_retakes = 0   # no-beam retakes in a row for this pair (a dip of the beam passes without a pause)
        while self.running:
            settings = self._settings_now()
            if attempt >= settings.max_attempts and best_below is not None and settings.keep_at_limit:
                if self._keep_best_below(label, name, axis, index, iteration, files, best_below, attempt, unit):
                    return
            if attempt >= settings.max_attempts:
                last = result or {}
                info = {"decision": ab.SKIP_ATTEMPTS,
                        "reason": f"{attempt} attempt(s); last: {last.get('decision', '-')} ({last.get('reason', '')})",
                        "attempts": attempt, "amplitude": float(last.get("amplitude", amplitude)),
                        "next_amplitude": amplitude, "n_ok": last.get("n_ok"), "n_downstream": last.get("n_downstream"),
                        "max_change": last.get("max_change"), "final": True}
                print(f"{label}: {info['decision']} - {info['reason']}")
                self._set_decision(label, iteration, info)
                self._finish_actuator(label, iteration, info, measured_now=True)
                return
            self._drop_old_half_pair(files, label, settings)
            step = self._corrector_step() if axis is None else 0.0
            if step and not all(os.path.isfile(f) for f in files.values()):
                # what the supply can be set to: whole mA (2026-12-11)
                rounded = ab.quantize_amplitude(amplitude, step, room)
                if rounded <= 0:
                    info = {"decision": ab.SKIP_HARDWARE, "reason": f"less than {step * 1e3:g} mA of room to the limit",
                            "attempts": attempt, "amplitude": amplitude, "final": True}
                    print(f"{label}: {info['decision']} ({info['reason']})")
                    self._set_decision(label, iteration, info)
                    self._finish_actuator(label, iteration, info, measured_now=attempt > 0)
                    return
                if abs(rounded - amplitude) > 1e-12:
                    print(f"  {label}: amplitude {amplitude:.5g} -> {rounded:.5g} {unit} (the supply is set in "
                          f"{step * 1e3:g} mA steps)")
                    amplitude = rounded
                    self._set_amplitude(index, axis, name, amplitude)
            states, measured, moved, probe_problem = {}, False, False, None
            try:
                for sign in "+-":
                    if os.path.isfile(files[sign]):
                        states[sign] = self.state_class(filename=files[sign])
                        continue
                    if not self._checkpoint():
                        break
                    target = before + (amplitude if sign == "+" else -amplitude)
                    print(f"{label} try {attempt + 1}/{settings.max_attempts} '{sign}': {before:+.5g} -> {target:+.5g} {unit} "
                          f"(step {target - before:+.5g} {unit})")
                    moved = True
                    if not apply(target):
                        raise RuntimeError(f"{label}: '{sign}' readback failed after retries")
                    if settings.probe_shots > 0:
                        beam_ok, reason, reading_ok, safe = self._probe(amplitude, upstream)
                        if not beam_ok:
                            raise BeamLost(reason)
                        if not reading_ok:
                            probe_problem = (reason, safe)
                            break
                    state = self.interface.get_state()
                    ok, reason = self._state_beam_check(state, settings, sigma_x, sigma_y)
                    if not ok:
                        raise BeamLost(f"'{sign}' state: {reason}")
                    state.save(filename=files[sign])
                    states[sign] = state
                    measured = True
                    self._report_state(label, sign, attempt + 1, settings, amplitude, unit, planes, upstream, own,
                                       state, states)
            except BeamLost as lost:
                self._restore_after(label, moved, restore)
                moved = False
                ab.move_pair_out(self.output_dir, files.values(), "no beam", f"try{attempt + 1}")
                if beam_retakes < settings.beam_retakes:
                    # a short dip of the beam (discharges upstream): wait, then take the same pair again
                    beam_retakes += 1
                    print(f"  {label}: {lost}; actuator back, taking the pair again in {settings.beam_retake_wait_s:g} s "
                          f"({beam_retakes}/{settings.beam_retakes} before pausing)")
                    if self.record is not None:
                        self.record.add_event("beam dip", {"actuator": label, "iteration": iteration,
                                                           "retake": beam_retakes, "reason": str(lost)})
                    time.sleep(max(0.0, settings.beam_retake_wait_s))
                    continue
                beam_retakes = 0
                self._pause_for_beam(f"{label}: {lost} ({settings.beam_retakes} retake(s) without beam)")
                if self.running:
                    self._read_baseline()  # the orbit with nothing moved after the beam came back
                continue  # the same attempt again, from '+'
            except RuntimeError as exc:
                self._restore_after(label, moved, restore)
                moved = False
                ab.move_pair_out(self.output_dir, files.values(), "readback failed", f"try{attempt + 1}")
                info = {"decision": "skipped: setting not confirmed", "reason": str(exc), "attempts": attempt + 1,
                        "amplitude": amplitude, "final": True}
                print(f"Skipping {exc}")
                self._set_decision(label, iteration, info)
                self._finish_actuator(label, iteration, info, measured_now=True)
                return
            finally:
                restored = self._restore_after(label, moved, restore)
            if not restored or not self.running or (len(states) < 2 and probe_problem is None):
                return  # stopped (a half pair left in the folder is handled when the run is resumed)

            attempt += 1
            beam_retakes = 0
            if probe_problem is not None:
                reason, safe = probe_problem
                ab.move_pair_out(self.output_dir, files.values(), "reading limit", f"try{attempt}")
                amplitude = min(safe, room)
                print(f"  {label}: {ab.RETRY_LIMIT} - {reason}; moved back, next amplitude {amplitude:.5g} {unit}")
                if self.record is not None:
                    self.record.add_event("probe over the limit", {"actuator": label, "iteration": iteration,
                                                                   "attempt": attempt, "reason": reason,
                                                                   "next_amplitude": amplitude})
                self._set_decision(label, iteration, {"decision": ab.RETRY_LIMIT, "reason": reason, "attempts": attempt,
                                                      "next_amplitude": amplitude, "final": False})
                continue

            plus, minus = ab.state_orbit(states["+"], self.bpms), ab.state_orbit(states["-"], self.bpms)
            orbit_before = dict(self._baseline) if self._baseline is not None else None  # orbit with nothing moved
            shots = {"+": ab.state_shots(states["+"], self.bpms), "-": ab.state_shots(states["-"], self.bpms)}
            result = ab.evaluate_pair(names=self.bpms, plus=plus, minus=minus, sigma_x=sigma_x, sigma_y=sigma_y,
                                      upstream=upstream, downstream=downstream, own=own, planes=planes,
                                      amplitude=amplitude, hw_room=room, settings=settings, shots=shots,
                                      last_attempt=attempt >= settings.max_attempts)
            if result["decision"] not in (ab.RETRY_JUMP, ab.RETRY_BEAM):
                # orbit with nothing moved for the next probe; never from a pair with a jump or without beam
                self._baseline = {p: (np.asarray(plus[p]) + np.asarray(minus[p])) / 2.0 for p in "xy"}
            view = ab.record_view(result)
            view.update(attempt=attempt, unit=unit, measured_now=measured)
            self._report_bounds(label, attempt, settings, result, unit, plus=plus, minus=minus, before=orbit_before)
            try:  # each BPM's readings and S/N of this pair (kept also for pairs that are not used)
                ab.append_bpm_table(os.path.join(self.output_dir, ab.BPM_TABLE), result, label=label,
                                    iteration=iteration, attempt=attempt, unit=unit, bpm_unit=self.bpm_unit,
                                    plus=plus, minus=minus, before=orbit_before)
            except Exception as exc:
                print(f"  WARNING: {ab.BPM_TABLE} not written ({exc})")
            if measured:
                self._record_pair(name, axis, iteration, amplitude, unit, states["+"], states["-"], planes,
                                  result["next_amplitude"], bounds=view)
            if result.get("first_shot_lag"):
                print(f"  {label}: the first shot of a state is far from the others (the orbit before the change?)")

            if result["accepted"]:
                info = {"decision": result["decision"], "reason": result["reason"], "attempts": attempt, "amplitude": amplitude,
                        "n_ok": result.get("n_ok"), "n_downstream": result.get("n_downstream"),
                        "max_change": result.get("max_change"), "max_change_at": result.get("max_change_at"),
                        "final": True}
                self._set_amplitude(index, axis, name, amplitude)
                self._set_decision(label, iteration, info)
                self._finish_actuator(label, iteration, info, measured_now=measured)
                return
            present = [sign for sign in "+-" if os.path.isfile(files[sign])]
            moved_out = ab.move_pair_out(self.output_dir, [files[sign] for sign in present], result["decision"],
                                         f"try{attempt}")
            if (result["decision"] == ab.RETRY_LOW and result.get("max_change") is not None and len(moved_out) == 2
                    and (best_below is None or result["max_change"] > best_below["result"]["max_change"])):
                best_below = {"moved": dict(zip(present, moved_out)), "result": result, "amplitude": amplitude,
                              "attempt": attempt, "plus": plus, "minus": minus, "before": orbit_before}
            if result["skipped"]:
                info = {"decision": result["decision"], "reason": result["reason"], "attempts": attempt,
                        "amplitude": amplitude, "n_ok": result.get("n_ok"), "n_downstream": result.get("n_downstream"),
                        "max_change": result.get("max_change"), "max_change_at": result.get("max_change_at"),
                        "limiting_bpm": result.get("limiting_bpm"), "final": True}
                self._set_decision(label, iteration, info)
                self._finish_actuator(label, iteration, info, measured_now=measured)
                return
            amplitude = float(min(result["next_amplitude"], room))
            self._set_amplitude(index, axis, name, amplitude)
            self._set_decision(label, iteration, {"decision": result["decision"], "reason": result["reason"],
                                                  "attempts": attempt, "next_amplitude": amplitude, "final": False})

    def _keep_best_below(self, label, name, axis, index, iteration, files, best, attempt, unit):
        """The tries ran out below the target (e.g. the last one read above the limit on the probe): the complete pair
        that moved the most is put back from rejected_pairs/ and kept, as 'Keep the pair below the target' says
        (2026-12-10 evening). False if its files cannot be put back."""
        try:
            for sign, path in best["moved"].items():
                shutil.move(path, files[sign])
        except Exception as exc:
            print(f"  WARNING: {label}: the pair of try {best['attempt']} could not be put back ({exc})")
            return False
        result, amplitude = best["result"], best["amplitude"]
        reason = (f"{attempt} attempt(s) below the target; the pair of try {best['attempt']} (max |dO| "
                  f"{result['max_change']:.3g} {self.bpm_unit} at {result.get('max_change_at')}) kept")
        print(f"  {label}: {ab.ACCEPT_AT_LIMIT} - {reason}")
        try:
            ab.append_bpm_table(os.path.join(self.output_dir, ab.BPM_TABLE),
                                dict(result, decision=ab.ACCEPT_AT_LIMIT, reason=reason), label=label,
                                iteration=iteration, attempt=best["attempt"], unit=unit, bpm_unit=self.bpm_unit,
                                plus=best["plus"], minus=best["minus"], before=best["before"])
        except Exception as exc:
            print(f"  WARNING: {ab.BPM_TABLE} not written ({exc})")
        if self.record is not None:
            self.record.add_event("pair below the target kept", {"actuator": label, "iteration": iteration,
                                                                 "try": best["attempt"], "amplitude": amplitude})
        info = {"decision": ab.ACCEPT_AT_LIMIT, "reason": reason, "attempts": attempt, "amplitude": amplitude,
                "n_ok": result.get("n_ok"), "n_downstream": result.get("n_downstream"),
                "max_change": result.get("max_change"), "max_change_at": result.get("max_change_at"), "final": True}
        self._set_amplitude(index, axis, name, amplitude)
        self._set_decision(label, iteration, info)
        self._finish_actuator(label, iteration, info, measured_now=True)
        return True

    def _reference_amplitude(self, label, amplitude, room, planes, unit, downstream, sigma_x, sigma_y):
        """First amplitude from the reference response for the lower bound (snr_min x raise_safety), inside the
        reading limit (today's orbit), the hardware room and start_max_factor x the reference amplitude."""
        gain = self.reference.get(label)
        if gain is None or self._baseline is None:
            return amplitude
        s = self._settings_now()
        result = ab.start_amplitude(gain, sigma_x=sigma_x, sigma_y=sigma_y, base_x=self._baseline["x"],
                                    base_y=self._baseline["y"], downstream=downstream, planes=planes, hw_room=room,
                                    settings=s)
        if result["amplitude"] is None:
            print(f"{label}: first amplitude {amplitude:.5g} {unit} (initial value; reference: {result.get('reason')})")
            return amplitude
        i, p = result["limiting"] or (None, None)
        where = f" at {self.bpms[i]}:{p}" if i is not None else ""
        print(f"{label}: first amplitude {result['amplitude']:.5g} {unit} from the reference "
              f"(+/-{result['reference_amplitude']:.4g} there): lower bound needs about {result['a_low']:.4g}, "
              f"reading limit allows {result['a_up']:.4g}{where}, hardware {result['a_hw']:.4g}; set by {result['capped_by']}"
              + ("" if result.get("reachable", True) else "  (predicted not to reach the lower bound inside the limits)")
              + ("  (the reference response is inside its noise: this is the amplitude needed at least)"
                 if result.get("at_least") else ""))
        return float(result["amplitude"])

    def _recorded_amplitude(self, name, axis, iteration):
        """Half kick of the latest recorded pair of this actuator (plane) and iteration, or None."""
        if self.record is None:
            return None
        for entry in reversed(self.record.data.get("excitations") or []):
            if entry.get("actuator") == name and entry.get("axis") == axis and entry.get("iteration") == iteration:
                return float(entry["half_kick"]) if entry.get("half_kick") else None
        return None

    def _restore_after(self, label, moved, restore):
        """Put the actuator back; a corrector that does not go back stops the run (as before)."""
        if not moved:
            return True
        try:
            ok = restore()
        except Exception as exc:
            print(f"WARNING: failed to restore {label} ({exc})")
            ok = False
        if ok is False and ":" not in label:
            print(f"Stopping SysID: {label} did not return to its initial value")
            self._abort_reason = f"{label} did not return to its initial value"
            self.running = False
            return False
        return True

    def _drop_old_half_pair(self, files, label, settings):
        """A half pair (only + or only -) older than pair_max_gap_s is moved out: both halves are taken again."""
        present = [path for path in files.values() if os.path.isfile(path)]
        if len(present) != 1:
            return
        age = time.time() - os.path.getmtime(present[0])
        if age > settings.pair_max_gap_s:
            moved = ab.move_pair_out(self.output_dir, present, "old half pair", "half")
            print(f"  {label}: half pair from {age:.0f} s ago moved to {ab.REJECTED_FOLDER}/; both sides are taken again")
            if self.record is not None:
                self.record.add_event("old half pair", {"actuator": label, "age_s": round(age), "moved": moved})

    def _set_amplitude(self, index, axis, name, amplitude):
        if axis == "x" or (axis is None and name in self.hcorrs):
            self.hkicks[index] = amplitude
        else:
            self.vkicks[index] = amplitude
        self._save_kicks(self.hkicks, self.vkicks)

    def _report_bounds(self, label, attempt, settings, result, unit, plus=None, minus=None, before=None):
        """One line per judged pair in the log, and the monitor plot in the window."""
        frac = result.get("fraction")
        up = result.get("upstream_median_snr")
        top = result.get("max_reading") or {}
        change = (f" | max |dO| {result['max_change']:.3g} {self.bpm_unit} at {result.get('max_change_at')}"
                  if result.get("max_change") is not None else "")
        print(f"  {label} try {attempt}: {result['decision']} - {result['reason']}{change} | downstream "
              f"{result.get('n_ok')}/{result.get('n_downstream')} at S/N >= {settings.snr_min:g}"
              + (f" ({frac:.0%})" if frac is not None else "")
              + (f", median S/N {result['median_snr']:.2f}" if result.get("median_snr") is not None else "")
              + (f" | upstream median S/N {up:.2f} ({result.get('upstream_bpms')} values)" if up is not None else "")
              + f" | max reading {top.get('value', 0):.3g} {self.bpm_unit} at {top.get('at')}"
              + (f" | amplitude cap {result['a_cap']:.4g} {unit} ({result.get('cap_by')}"
                 + (f", {result['limiting_bpm']}" if result.get("limiting_bpm") else "") + ")"
                 if result.get("a_cap") is not None and np.isfinite(result["a_cap"]) else ""))
        info = {key: result.get(key) for key in ("decision", "reason", "names", "d_o", "reading", "upstream", "own",
                                                  "planes", "n_ok", "n_downstream", "median_snr",
                                                  "upstream_median_snr", "max_reading", "limiting_bpm", "a_cap")}
        info.update(label=label, attempt=attempt, max_attempts=settings.max_attempts, amplitude=result["amplitude"],
                    unit=unit, snr_min=settings.snr_min, fraction_min=settings.fraction_min,
                    reading_limit=settings.reading_limit, limit_on=settings.limit_on,
                    sigma_x=self.noise.sigma(self.bpms, "x"),
                    sigma_y=self.noise.sigma(self.bpms, "y"), bpm_unit=self.bpm_unit, criterion=settings.criterion,
                    change_min=settings.change_min, max_change=result.get("max_change"),
                    max_change_at=result.get("max_change_at"), plus=plus, minus=minus, before=before)
        self.bounds_report.emit(info)

    def _report_state(self, label, sign, attempt, settings, amplitude, unit, planes, upstream, own, state, states):
        """The readings of one state for the monitor, as soon as it is taken (the pair is judged after '-')."""
        try:
            orbits = {key: ab.state_orbit(value, self.bpms) for key, value in states.items()}
        except Exception:
            return
        self.state_report.emit({
            "label": label, "sign": sign, "attempt": attempt, "max_attempts": settings.max_attempts,
            "amplitude": amplitude, "unit": unit, "planes": list(planes), "names": [str(n) for n in self.bpms],
            "upstream": np.asarray(upstream, bool), "own": np.asarray(own, bool), "bpm_unit": self.bpm_unit,
            "reading_limit": settings.reading_limit, "limit_on": settings.limit_on, "criterion": settings.criterion,
            "change_min": settings.change_min, "snr_min": settings.snr_min, "plus": orbits.get("+"), "minus": orbits.get("-"),
            "before": dict(self._baseline) if self._baseline is not None else None, "partial": True})

    def _finish_actuator(self, label, iteration, info, measured_now):
        self.outcomes.append((label, iteration, info.get("decision"), info.get("reason", ""), info.get("attempts", 0),
                              info.get("amplitude"), info.get("n_ok"), info.get("n_downstream"), info.get("max_change")))
        self.progress_value += 1
        self.progress.emit(int(min(self.progress_value / max(self._total_steps, 1), 1.0) * 100))
        if measured_now:
            self._pause_after_measurement(0.2)

    def _print_outcomes(self):
        if not self.outcomes:
            return
        print("Response bounds summary (one line per actuator):")
        for label, iteration, decision, reason, attempts, amplitude, n_ok, n_down, change in self.outcomes:
            counts = f"{n_ok}/{n_down}" if n_down else "-"
            amp = f"{amplitude:.5g}" if isinstance(amplitude, (int, float)) else "-"
            biggest = f"{change:.3g}" if isinstance(change, (int, float)) else "-"
            print(f"  {label:<12} it {iteration}  {decision:<38} tries {attempts}  amplitude {amp:<10} "
                  f"max |dO| {biggest:<7} downstream S/N ok {counts:<7} {reason}")
        accepted = sum(1 for o in self.outcomes if ab.is_accepted(o[2]))
        print(f"  {accepted} of {len(self.outcomes)} accepted; rejected pairs are in {ab.REJECTED_FOLDER}/ (not used for R)")
        skipped = [o[0] for o in self.outcomes if str(o[2]).startswith("skipped")]
        if skipped:
            print(f"  {len(skipped)} skipped ({', '.join(skipped)}): press 'Retake skipped actuators' to take them again "
                  f"in this folder")

    # --- correctors (same procedure as SysID_GUI.Worker) --------------------------------
    def _measure_corrector(self, index, corrector, iteration):
        interface = self.interface
        if corrector in self.hcorrs:
            kick, target, max_current, plane = float(self.hkicks[index]), float(self.max_osc_h), float(self.max_curr_h), "x"
        elif corrector in self.vcorrs:
            kick, target, max_current, plane = float(self.vkicks[index]), float(self.max_osc_v), float(self.max_curr_v), "y"
        else:
            print(f"Corrector {corrector} not in h/v correctors")
            return

        def clamp(value):
            return value if max_current == 0.0 else max(-max_current, min(value, max_current))

        def set_corrector(current):
            return self._write_corrector(corrector, ab.on_grid(current, self._corrector_step()))

        initial = self._read_before(  # no "-0" in the log
            lambda: float(np.asarray(interface.get_correctors(corrector)["bdes"], dtype=float).ravel()[0]) + 0.0, corrector)
        if not np.isfinite(initial):
            print(f"Skipping {corrector}: its setting gave no value in {SETTING_READS} reads; nothing written")
            return
        changed = measured = skipped = False
        states = {}
        for sign in "+-":
            filename = self._file(corrector, None, sign, iteration)
            if os.path.isfile(filename):
                states[sign] = self.state_class(filename=filename)
                continue
            if not self._checkpoint():
                break
            value = clamp(initial + (kick if sign == "+" else -kick))
            print(f"Corrector {corrector} '{sign}' excitation: {initial:+.5g} -> {value:+.5g} {self.corrector_unit} "
                  f"(step {value - initial:+.5g} {self.corrector_unit})")
            if not set_corrector(value):
                print(f"Skipping {corrector}: '{sign}' readback failed after retries")
                skipped = True
                break
            changed = True
            state = interface.get_state()
            state.save(filename=filename)
            states[sign] = state
            measured = True

        if (changed or skipped) and not set_corrector(initial):
            print(f"Stopping SysID: {corrector} did not return to its initial current")
            self._abort_reason = f"{corrector} did not return to its initial current"
            self.running = False
        if skipped or len(states) < 2:
            return

        diff_x, err_x, diff_y, err_y = self._orbit_difference(states["+"], states["-"])
        if measured:
            self._report(diff_x, err_x, diff_y, err_y, corrector)
        observed = finite_abs_max(diff_x if plane == "x" else diff_y)
        new_kick = 0.8 * update_amplitude(kick, observed, target, max_current, self.min_scale, self.max_scale) + 0.2 * kick
        print(f"  {corrector}: max|orbit change| in {plane} = {observed:.4g} {self.bpm_unit} for +/-{kick:.5g} {self.corrector_unit}; "
              f"next excitation {new_kick:.5g} {self.corrector_unit}")
        if measured:
            self._record_pair(corrector, None, iteration, kick, self.corrector_unit, states["+"], states["-"], (plane,), new_kick)
        if plane == "x":
            self.hkicks[index] = new_kick
        else:
            self.vkicks[index] = new_kick
        self._save_kicks(self.hkicks, self.vkicks)
        if measured:
            self._pause_after_measurement(1.0)

    # --- quadrupole movers (same procedure as SysID_QM_GUI.QMWorker) --------------------
    def _measure_mover(self, index, magnet, iteration):
        interface = self.interface
        state0 = self._read_before(lambda: self._quadrupole_state(interface, magnet) or (np.nan,) * 3, magnet)
        if not np.all(np.isfinite(state0)):
            print(f"Skipping {magnet}: its position gave no value in {SETTING_READS} reads; nothing moved")
            return
        x0, y0, roll0 = state0

        for axis in ("x", "y"):
            if not self._checkpoint():
                return
            amplitude = float(self.hkicks[index] if axis == "x" else self.vkicks[index])
            target = float(self.max_osc_h if axis == "x" else self.max_osc_v)
            max_range = self.mover_max_x if axis == "x" else self.mover_max_y
            if max_range > 0:
                amplitude = min(amplitude, max_range)

            states = {}
            moved = measured = False
            try:
                for sign in "+-":
                    filename = self._file(magnet, axis, sign, iteration)
                    if os.path.isfile(filename):
                        states[sign] = self.state_class(filename=filename)
                        continue
                    if not self._checkpoint():
                        break
                    displacement = amplitude if sign == "+" else -amplitude
                    start = x0 if axis == "x" else y0
                    print(f"Quadrupole mover {magnet} {axis} '{sign}' excitation: {axis} {start:+.1f} -> {start + displacement:+.1f} um "
                          f"(step {displacement:+.1f} um)")
                    before = self._mover_readback(magnet, axis)
                    moved = True
                    if axis == "x":
                        interface.apply_qmag_xyroll(magnet, x0 + displacement, y0, roll0)
                    else:
                        interface.apply_qmag_xyroll(magnet, x0, y0 + displacement, roll0)
                    self._report_move(magnet, axis, before, self._mover_readback(magnet, axis), start + displacement)
                    state = interface.get_state()
                    state.save(filename=filename)
                    states[sign] = state
                    measured = True
            finally:
                if moved:
                    try:
                        interface.apply_qmag_xyroll(magnet, x0, y0, roll0)
                    except Exception as exc:
                        print(f"WARNING: failed to restore {magnet} mover state ({exc})")
            if len(states) < 2:
                return

            diff_x, err_x, diff_y, err_y = self._orbit_difference(states["+"], states["-"])
            if measured:
                self._report(diff_x, err_x, diff_y, err_y, f"{magnet}:{axis}")
            observed = max(finite_abs_max(diff_x), finite_abs_max(diff_y))
            used = amplitude
            amplitude = 0.8 * update_amplitude(amplitude, observed, target, max_range, self.min_scale, self.max_scale) + 0.2 * amplitude
            print(f"  {magnet}:{axis}: max|orbit change| x = {finite_abs_max(diff_x):.4g}, y = {finite_abs_max(diff_y):.4g} {self.bpm_unit} "
                  f"for +/-{used:.1f} um; next excitation {amplitude:.1f} um")
            if measured:
                self._record_pair(magnet, axis, iteration, used, "um", states["+"], states["-"], ("x", "y"), amplitude)
            if axis == "x":
                self.hkicks[index] = amplitude
            else:
                self.vkicks[index] = amplitude
            self._save_kicks(self.hkicks, self.vkicks)
            if measured:
                self._pause_after_measurement(0.2)


class MainWindow(CorrectorSysIDWindow):
    """SysID window offering correctors and quadrupole movers in one list."""

    ACTUATOR_MODE = CombinedMode.KickerQM

    def __init__(self, interface, dir_name):
        self.mover_names = usable_movers(interface)
        self._mover_settings = None
        self._bounds_settings = None
        self._noise_file = ""
        self._reference_folder = ""
        self._last_bounds_info = None
        super().__init__(interface, dir_name)
        self._add_mover_controls()
        self._add_bounds_controls()
        self._make_options_scrollable()
        self.setWindowTitle(f"{self._window_title_prefix()} - {self.interface.get_name()} [Idle]")
        self.save_correctors_button.setText("Save actuators")
        self.load_correctors_button.setText("Load actuators")
        self.clear_correctors_button.setText("Clear actuators")
        self.pattern_corrs_input.setPlaceholderText("e.g. ZH*, ZV*, QM1*FF, QD*FF")
        # Own save/load: an exception in a Qt slot aborts the whole application (PyQt6), and the
        # selection may be split between correctors.txt and quadrupole_movers.txt.
        for button, slot in ((self.save_correctors_button, self._save_actuators_clicked),
                             (self.load_correctors_button, self._load_actuators_clicked)):
            button.clicked.disconnect()
            button.clicked.connect(slot)

    def WORKER_CLASS(self, *args, **kwargs):  # called by MainWindow._launch_worker like a class
        initial_x, initial_y, range_x, range_y = self._mover_settings
        worker = CombinedWorker(*args, movers=self.mover_names, mover_initial_um=(initial_x, initial_y),
                                mover_max_range_um=(range_x, range_y), corrector_unit=self.corrs_unit,
                                bpm_unit=self.bpm_unit, record=None, bounds=self._bounds_settings,
                                noise_file=self._noise_file, reference_folder=self._reference_folder, **kwargs)
        # The record is begun once the worker knows the initial amplitude of every actuator.
        worker.record = self._begin_record(correctors=list(args[2]), bpms=list(args[3]), niter=args[10], folder=args[11],
                                           initial_amplitudes=worker.initial_amplitudes_used)
        worker.bounds_report.connect(self._on_bounds_report)
        worker.state_report.connect(self._on_state_report)
        worker.beam_lost.connect(self._on_beam_lost)
        return worker

    # --- the record of each run (sysid_settings.json, sysid_log.txt) ---------------------
    def _settings_snapshot(self, correctors, bpms, niter, folder, initial_amplitudes=None):
        def text(name):
            widget = getattr(self, name, None)
            return widget.text() if widget is not None else None

        def value(name):
            widget = getattr(self, name, None)
            return widget.value() if widget is not None else None

        initial_x, initial_y, range_x, range_y = self._mover_settings
        method = getattr(self, "beam_change_method_combo", None)
        low, high = self._amplitude_scale
        used = {}
        for label, entry in (initial_amplitudes or {}).items():
            used[label] = {**entry, "unit": "um" if label.split(":")[0] in self.mover_names else self.corrs_unit}
        return {
            "interface": self.interface.get_name(),
            "interface_id": f"{type(self.interface).__module__}.{type(self.interface).__name__}",
            "folder": folder,
            "measuring_mode": self._mode_label(self.current_mode),
            "beam_change_method": method.currentText() if method is not None and method.count() else None,
            "actuators": [str(name) for name in correctors],
            "correctors": [str(name) for name in correctors if name not in self.mover_names],
            "quadrupole_movers": [str(name) for name in correctors if name in self.mover_names],
            "bpms": [str(name) for name in bpms],
            "corrector_unit": self.corrs_unit,
            "bpm_unit": self.bpm_unit,
            "initial_hkick": text("initial_hkick_settings"),
            "initial_vkick": text("initial_vkick_settings"),
            "target_orbit_excursion": [value("horizontal_excursion_spinbox"), value("vertical_excursion_spinbox")],
            "max_current": [value("max_horizontal_current_spinbox"), value("max_vertical_current_spinbox")],
            "mover_initial_um": [initial_x, initial_y],
            "mover_max_range_um": [range_x, range_y],
            "initial_amplitude_file": self._amplitude_file or None,
            "initial_amplitudes": used,
            "amplitude_factor_limits": [low, high],
            "amplitude_smoothing": AMPLITUDE_SMOOTHING,
            "amplitude_step_limits": [round(step_factor(low), 6), round(step_factor(high), 6)],
            "niter": int(niter),
            "bpm_samples": int(getattr(self.interface, "nsamples", 1) or 1),
            "mover_tolerance_um": MOVER_TOLERANCE_UM,
            "low_snr_flag": LOW_SNR,
            "response_bounds": self._bounds_settings.as_record() if self._bounds_settings is not None else None,
            "noise_table_file": self._noise_file or None,
            "reference_folder": self._reference_folder or None,
            "code": code_versions(),
        }

    def _begin_record(self, correctors, bpms, niter, folder, initial_amplitudes=None):
        try:
            resumed = any(name.startswith("DATA_") for name in os.listdir(folder))
            record = SysIDRecord(folder)
            record.begin(self._settings_snapshot(correctors, bpms, niter, folder, initial_amplitudes), resumed)
            print(f"SysID record: {record.path}" + (" (resumed run)" if resumed else ""))
            return record
        except Exception as exc:  # the record must never stop the measurement
            print(f"WARNING: SysID settings not recorded ({exc})")
            return None

    def _launch_worker(self, correctors, bpms):
        # Everything printed from here (mode change, restore, excitations) also goes to sysid_log.txt.
        try:
            install_log(self.mode_dirs[self.modes_to_do[self.counter]])
        except Exception as exc:
            print(f"WARNING: no sysid_log.txt ({exc})")
        started = False
        try:
            started = super()._launch_worker(correctors, bpms)
        finally:
            if not started:
                remove_log()
        return started

    def _switch_off_sextupoles(self):
        # the worker switches them off right before the noise measurement, with the values written to the record first
        # and the readback waited for (CombinedWorker._switch_off_sextupoles, 2026-12-11)
        return

    def _reset_sextupoles(self):
        """Set the sextupoles back to the values the worker recorded, wait for the readback, say so when not reached."""
        worker = self.worker
        targets = getattr(worker, "sextupoles_to_restore", None)
        if not targets:
            return
        worker.sextupoles_to_restore = None
        record = getattr(worker, "record", None)

        def wait(seconds):
            QApplication.processEvents()
            time.sleep(seconds)

        try:
            ok, _now, waited, off = sx.set_and_wait(self.interface, targets, sleep=wait)
            problem = "" if ok else sx.off_text(targets, off)
        except Exception as exc:
            ok, waited, problem = False, 0.0, str(exc)
        if ok:
            print(f"Sextupoles set back (all within {sx.TOLERANCE:g} after {waited:.1f} s): {sx.text(targets)}")
            if record is not None:
                record.update_sextupoles({"restored_at": now_text()})
                record.add_event("sextupoles set back", {"values": targets})
            return
        print(f"WARNING: the sextupoles were not confirmed back at their values: {problem}")
        if record is not None:
            record.add_event("sextupoles not set back", {"values": targets, "problem": problem})
        QMessageBox.warning(self, "Sextupoles",
                            f"The FF sextupoles were not confirmed back at the values they had before SysID "
                            f"({sx.WAIT_S:g} s):\n{problem}\n\nSet them by hand to:\n{sx.text(targets)}\n\n"
                            f"(The values are also in sysid_settings.json of the data folder, under 'sextupoles'.)")

    def _on_mode_finished(self):
        super()._on_mode_finished()
        if self.worker is None:  # no further mode was started
            remove_log()
        self._refresh_retake_label()

    def _pick_and_load_data_dir(self):
        super()._pick_and_load_data_dir()
        folder = os.path.expanduser(os.path.expandvars(self.working_directory_input.text()))
        try:
            record = read_record(folder) if folder else None
        except Exception as exc:
            QMessageBox.warning(self, "SysID settings", f"Could not read the settings record:\n{exc}")
            return
        if record:
            message = self._restore_settings(record)
            print(message.replace("\n", " | "))
            show_message(self, "information", "SysID settings", message)

    def _restore_settings(self, record):
        s = record.get("settings") or {}
        restored, missing = [], []
        for widget, key in (("initial_hkick_settings", "initial_hkick"), ("initial_vkick_settings", "initial_vkick")):
            if s.get(key) is not None:
                getattr(self, widget).setText(str(s[key]))
                restored.append(key)
        for widgets, key in ((("horizontal_excursion_spinbox", "vertical_excursion_spinbox"), "target_orbit_excursion"),
                             (("max_horizontal_current_spinbox", "max_vertical_current_spinbox"), "max_current"),
                             (("mover_range_x_spinbox", "mover_range_y_spinbox"), "mover_max_range_um"),
                             (("amplitude_min_scale_spinbox", "amplitude_max_scale_spinbox"), "amplitude_factor_limits")):
            values = s.get(key) or []
            for widget, value in zip(widgets, values):
                if value is not None:
                    getattr(self, widget).setValue(float(value))
            if values:
                restored.append(key)
        for widget, value in ((self.mover_initial_x_input, (s.get("mover_initial_um") or [None, None])[0]),
                              (self.mover_initial_y_input, (s.get("mover_initial_um") or [None, None])[1])):
            if value is not None:
                widget.setText(f"{float(value):g}")
        # the initial amplitudes file is not used on 12/11 (not in the window): a record's file is not restored
        if s.get("niter") is not None:
            self.niter_number.setText(str(s["niter"]))
            restored.append("niter")
        if s.get("bpm_samples") and hasattr(self, "nsamples_input"):
            self.nsamples_input.setText(str(int(s["bpm_samples"])))
            restored.append("bpm_samples")
        if "response_bounds" in s:
            self._restore_bounds_controls(s.get("response_bounds"), s.get("noise_table_file"), s.get("reference_folder"))
            restored.append("response_bounds")
        if s.get("interface") and s["interface"] != self.interface.get_name():
            missing.append(f"recorded on {s['interface']}, this window uses {self.interface.get_name()}")
        runs = record.get("runs") or []
        lines = [f"Settings restored from {os.path.basename(os.path.normpath(s.get('folder') or ''))}: "
                 + ", ".join(restored) + " (and the actuator and BPM selection)."]
        if runs:
            last = runs[-1]
            lines.append(f"Last run: started {last.get('started_at')}, ended {last.get('ended_at', 'never (program did not finish)')}, "
                         f"{last.get('status')}, {last.get('pairs_measured', 0)} pair(s) measured"
                         + (f" - {last['reason']}" if last.get("reason") else ""))
        decisions = record.get("decisions") or {}
        if decisions:
            final = [d for d in decisions.values() if d.get("final")]
            accepted = sum(1 for d in final if ab.is_accepted(d.get("decision")))
            skipped = [key.split("#")[0] for key, d in decisions.items()
                       if d.get("final") and str(d.get("decision", "")).startswith("skipped")]
            open_ = [key.split("#")[0] for key, d in decisions.items() if not d.get("final")]
            lines.append(f"Response bounds: {accepted} accepted, {len(skipped)} skipped"
                         + (f" ({', '.join(skipped[:12])}{' ...' if len(skipped) > 12 else ''})" if skipped else "")
                         + (f", unfinished: {', '.join(open_)}" if open_ else ""))
        weak = [e for e in record.get("excitations", [])
                if "bounds" not in e and (e.get("best_snr") or {}).get("snr", 99) < LOW_SNR]
        if weak:
            lines.append(f"Excitations with signal/noise below {LOW_SNR:g}: "
                         + ", ".join(f"{e['actuator']}{':' + e['axis'] if e.get('axis') else ''}" for e in weak[:15])
                         + (" ..." if len(weak) > 15 else ""))
        lines += [f"Note: {m}" for m in missing]
        return "\n".join(lines)

    def _window_title_prefix(self):
        return "SYSID Correctors + QM"

    def _add_mover_controls(self):
        grid = self.options_grid
        row = grid.rowCount()
        self.mover_initial_x_label = QLabel("Mover initial X [um]")
        self.mover_initial_x_input = QLineEdit(str(DEFAULT_MOVER_STEP_UM))
        self.mover_initial_y_label = QLabel("Mover initial Y [um]")
        self.mover_initial_y_input = QLineEdit(str(DEFAULT_MOVER_STEP_UM))
        self.mover_range_label = QLabel("Max mover range [um]")
        self.mover_range_x_label = QLabel("X:")
        self.mover_range_y_label = QLabel("Y:")
        self.mover_range_x_spinbox = QDoubleSpinBox()
        self.mover_range_y_spinbox = QDoubleSpinBox()
        for spinbox in (self.mover_range_x_spinbox, self.mover_range_y_spinbox):
            spinbox.setMaximum(1e6)
            spinbox.setSingleStep(10.0)
            spinbox.setValue(DEFAULT_MOVER_RANGE_UM)
        grid.addWidget(self.mover_initial_x_label, row, 0)
        grid.addWidget(self.mover_initial_x_input, row, 1)
        grid.addWidget(self.mover_range_label, row, 2)
        grid.addWidget(self.mover_range_x_label, row, 3)
        grid.addWidget(self.mover_range_x_spinbox, row, 4)
        grid.addWidget(self.mover_range_y_label, row, 5)
        grid.addWidget(self.mover_range_y_spinbox, row, 6)
        grid.addWidget(self.mover_initial_y_label, row + 1, 0)
        grid.addWidget(self.mover_initial_y_input, row + 1, 1)
        visible = bool(self.mover_names)
        for widget in (self.mover_initial_x_label, self.mover_initial_x_input, self.mover_initial_y_label,
                       self.mover_initial_y_input, self.mover_range_label, self.mover_range_x_label,
                       self.mover_range_y_label, self.mover_range_x_spinbox, self.mover_range_y_spinbox):
            widget.setVisible(visible)

    def _available_actuators(self):
        return super()._available_actuators() + list(self.mover_names)

    def _sort_actuators(self, names):
        names = [str(name) for name in names]
        movers = [name for name in self.mover_names if name in names]
        correctors = self._sort_elements([name for name in names if name not in self.mover_names], which="corrs")
        return correctors + movers

    def _refresh_actuator_labels(self):
        super()._refresh_actuator_labels()
        self.correctorsGroup.setTitle("Correctors and quadrupole movers")

    def _validate_start(self):
        try:
            initial_x = float(self.mover_initial_x_input.text())
            initial_y = float(self.mover_initial_y_input.text())
        except ValueError:
            QMessageBox.critical(self, "Invalid mover setting", "Mover initial X and Y must be numbers (um).")
            return False
        if initial_x <= 0 or initial_y <= 0:
            QMessageBox.critical(self, "Invalid mover setting", "Mover initial X and Y must be positive (um).")
            return False
        self._mover_settings = (initial_x, initial_y, self.mover_range_x_spinbox.value(), self.mover_range_y_spinbox.value())
        selected = {item.text() for item in self.correctors_list.selectedItems()}
        if selected & set(self.mover_names) and not hasattr(self.interface, "apply_qmag_xyroll"):
            QMessageBox.critical(self, "Movers not available", "This interface does not expose quadrupole-mover controls.")
            return False
        return self._read_bounds_settings()

    # --- response bounds: controls ------------------------------------------------------
    def _add_bounds_controls(self):
        box = QGroupBox("Response bounds (12/11): raise each actuator until the largest downstream |dO| reaches the target")
        grid = QGridLayout(box)
        grid.setContentsMargins(6, 6, 6, 6)

        def spin(value, low, high, step, decimals=2, tip=""):
            widget = QDoubleSpinBox()
            widget.setDecimals(decimals)
            widget.setRange(low, high)
            widget.setSingleStep(step)
            widget.setValue(value)
            widget.setToolTip(tip)
            return widget

        def ispin(value, low, high, tip=""):
            widget = QSpinBox()
            widget.setRange(low, high)
            widget.setValue(value)
            widget.setToolTip(tip)
            return widget

        d = ab.BoundsSettings()
        corrector_limit = d.corrector_limit if str(self.corrs_unit).strip() == "A" else 0.0
        unit_um = ab.UNIT_PER_UM.get(str(self.bpm_unit), 1e-3)
        # Only what the 12/11 method uses is in the window (decisions of 2026-12-10 evening). Fixed, not shown:
        # accept by the largest downstream |dO| (not the S/N share), a pair below the target at a limit or at the last
        # try is kept, no jump / no-beam / ICT checks, sigma always measured at START, no first amplitudes from an
        # earlier folder, no retry of skipped actuators, no noise measurement at the end (_read_bounds_settings).
        self.change_min_spinbox = spin(
            1000.0 * unit_um, 1e-6, 1e6, 0.1 * 1000.0 * unit_um, 3,
            f"A pair is accepted when the largest |dO| = |O+ - O-| / 2 over the downstream BPMs in the plane the actuator "
            f"moves reaches this [{self.bpm_unit}] (1 mm). The readings of every selected BPM of that pair are recorded; "
            "the BBA keeps the responses at S/N >= 3. Can be changed while running: used from the next pair.")
        self.change_max_raise_spinbox = spin(
            d.change_max_raise, 1.1, 1000.0, 1.0, 1,
            "Below the target, the next amplitude is the one that gives 1.1 x the target in proportion, but at most this "
            "many times the last amplitude.")
        self.max_attempts_spinbox = ispin(d.max_attempts, 1, 20,
                                          "Pairs (+/-) per actuator. A pair still below the target at the last try is kept.")
        self.reading_limit_spinbox = spin(d.reading_limit, 0.01, 1000.0, 0.1, 3,
                                          f"Upper bound at any selected BPM while an actuator is moved [{self.bpm_unit}]: "
                                          "of the reading itself or of its change, as 'BPM limit on' says.")
        self.limit_on_combo = QComboBox()
        self.limit_on_combo.addItem("reading itself |O0 +/- dO|", ab.LIMIT_READING)
        self.limit_on_combo.addItem("change |dO| from before", ab.LIMIT_CHANGE)
        self.limit_on_combo.setCurrentIndex(max(0, self.limit_on_combo.findData(d.limit_on)))
        self.limit_on_combo.setToolTip(
            "reading itself: |reading| <= limit while moved; a BPM already beyond the limit before is left out. "
            "change: |reading - orbit before| <= limit at every BPM (the orbit before is read again before each "
            "actuator).")
        self.margin_spinbox = spin(d.margin, 0.1, 1.0, 0.05, 2,
                                   "The amplitude may use this share of the room between a reading and the reading limit "
                                   "(0.8 = 80%).")
        self.corrector_limit_spinbox = spin(corrector_limit, 0.0, 1e6, 0.5, 3,
                                            f"|corrector setting| limit [{self.corrs_unit}]; both sides of +/- stay inside. "
                                            "0 = none.")
        self.mover_limit_spinbox = spin(d.mover_limit_um, 0.0, 1e6, 50.0, 1,
                                        "|mover position| limit [um]; both sides of +/- stay inside. 0 = none.")
        self.probe_shots_spinbox = ispin(d.probe_shots, 0, 20,
                                         "Shots read right after each setting, before the state is recorded: when one reads "
                                         "above the reading limit, the actuator goes back and the amplitude is lowered "
                                         "(0 = no probe).")
        self.noise_shots_spinbox = ispin(d.noise_shots, 3, 100000,
                                         "Shots of the BPM noise measurement at START: sigma of each BPM for S/N "
                                         "(100 = 32 s at 3.12 Hz; 1800 = 10 min).")
        rule = QLabel(f"Below the target at a limit or at the last try, the pair is kept. Every selected BPM is recorded; "
                      f"the BBA keeps the responses at S/N >= {self.SNR_LINE_CHANGE:g}.")
        rule.setWordWrap(True)

        rows = (
            (f"Accept at max downstream |dO| [{self.bpm_unit}] (live)", self.change_min_spinbox,
             "Raise per try at most (x)", self.change_max_raise_spinbox, "Tries per actuator", self.max_attempts_spinbox),
            (f"BPM limit [{self.bpm_unit}]", self.reading_limit_spinbox, "BPM limit on", self.limit_on_combo,
             "Margin to the limit", self.margin_spinbox),
            ("Probe shots", self.probe_shots_spinbox, f"Corrector |setting| limit [{self.corrs_unit}]",
             self.corrector_limit_spinbox, "Mover |position| limit [um]", self.mover_limit_spinbox),
            ("Noise at START: shots", self.noise_shots_spinbox),
        )
        for r, row in enumerate(rows):
            for col, item in enumerate(row):
                grid.addWidget(QLabel(item) if isinstance(item, str) else item, r, col)
        grid.addWidget(rule, len(rows), 0, 1, 5)
        self.plot_window_button = QPushButton("Plot in own window")
        self.plot_window_button.setToolTip("Opens the monitor plot in a separate window that follows every judged pair "
                                           "(for a small screen). Double-clicking the plot does the same.")
        self.plot_window_button.clicked.connect(self._open_live_plot_window)
        grid.addWidget(self.plot_window_button, len(rows), 5)
        # 2026-12-10 evening: the actuators skipped in the data folder (e.g. while the beam was off) are taken again by
        # one button, with a list to confirm; START alone never takes them again
        self.retake_label = QLabel("")
        self.retake_label.setWordWrap(True)
        self.retake_button = QPushButton("Retake skipped actuators")
        self.retake_button.setToolTip("Takes again, in the data folder above, the actuators that were skipped there (e.g. "
                                      "while the beam was off). Each starts again from the initial amplitude, with the "
                                      "tries of this panel. Accepted actuators are kept as they are; the BPM noise of the "
                                      "first START of the folder is used.")
        self.retake_button.clicked.connect(self._retake_skipped_clicked)
        grid.addWidget(self.retake_label, len(rows) + 1, 0, 1, 5)
        grid.addWidget(self.retake_button, len(rows) + 1, 5)
        self.working_directory_input.textChanged.connect(self._refresh_retake_label)
        self._retake_skipped = False
        self._refresh_retake_label()

        self.change_min_spinbox.valueChanged.connect(self._live_bounds_changed)
        self.bounds_group = box
        options = self.options_grid
        options.addWidget(box, options.rowCount(), 0, 1, max(options.columnCount(), 1))
        self._refresh_bounds_enabled()

    # S/N line in the monitor: the BBA keeps the responses at S/N >= 3 (2026-12-10)
    SNR_LINE_CHANGE = 3.0

    # the controls of the earlier method that the bounds do not use: the auto-adjust factor (clip 0.8 ... 2.0, one step
    # x0.84 ... x1.80) and the target orbit excursion. With the bounds the amplitude comes from the |dO| target and the
    # reading / hardware limits, and one step is at most 'Raise per try'.
    EARLIER_METHOD_CONTROLS = ("amplitude_scale_label", "amplitude_min_scale_spinbox", "amplitude_max_scale_spinbox",
                               "excursion_label", "horizontal_excursion_label", "horizontal_excursion_spinbox",
                               "vertical_excursion_label", "vertical_excursion_spinbox")

    def _refresh_bounds_enabled(self, *_):
        """The bounds are always used (12/11): the controls of the earlier method and the initial amplitudes file are
        greyed out and not shown (decision of 2026-12-10 evening: only what is used is in the window)."""
        for name in self.EARLIER_METHOD_CONTROLS:
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setEnabled(False)
                widget.setVisible(False)
        for name in ("amplitude_scale_label", "amplitude_file_label"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setVisible(False)
        for name in ("amplitude_min_scale_spinbox", "amplitude_file_input"):  # the rows that hold them
            widget = getattr(self, name, None)
            if widget is not None and widget.parentWidget() is not None:
                widget.parentWidget().setVisible(False)
        self._refresh_amplitude_step_label()

    def _read_amplitude_settings(self):
        """No initial amplitudes file on 12/11 (not in the window): every actuator starts from the common values."""
        self.amplitude_file_input.setText("")
        return super()._read_amplitude_settings()

    def _refresh_amplitude_step_label(self, *_):
        if getattr(self, "bounds_group", None) is not None:
            self.amplitude_step_label.setText("(not used with response bounds: one step is at most 'Raise per try' below)")
            return
        super()._refresh_amplitude_step_label()

    def _live_bounds_changed(self, *_):
        change = self.change_min_spinbox.value()
        worker = self.worker
        if worker is not None and getattr(worker, "bounds", None) is not None:
            worker.set_live_bounds(change_min=change)
            print(f"Changed while running: target max |dO| {change:g} {self.bpm_unit} (used from the next pair)")

    def _read_bounds_settings(self):
        """BoundsSettings of the 12/11 method from the controls (always True). The rules that are not in the window are
        fixed here: see _add_bounds_controls."""
        self._noise_file, self._reference_folder = "", ""
        self._bounds_settings = ab.BoundsSettings(
            criterion=ab.CRITERION_CHANGE, change_min=self.change_min_spinbox.value(),
            change_max_raise=self.change_max_raise_spinbox.value(), keep_at_limit=True, snr_min=self.SNR_LINE_CHANGE,
            reading_limit=self.reading_limit_spinbox.value(), limit_on=self.limit_on_combo.currentData(),
            margin=self.margin_spinbox.value(),
            corrector_limit=self.corrector_limit_spinbox.value(), mover_limit_um=self.mover_limit_spinbox.value(),
            max_attempts=self.max_attempts_spinbox.value(), probe_shots=self.probe_shots_spinbox.value(),
            noise_shots=self.noise_shots_spinbox.value(), jump_and_beam_checks=False, ict_check=False,
            retry_skipped=bool(self._retake_skipped), noise_at_end=False,
            check_frozen=not getattr(self.interface, "is_simulation", False))
        self._tag_folder_with_snr()
        return True

    # --- response bounds: taking the skipped actuators again (2026-12-10 evening) -------------------
    def _data_folder(self):
        text = self.working_directory_input.text().strip()
        return os.path.expanduser(os.path.expandvars(text)).rstrip(os.sep) if text else ""

    def _skipped_in_folder(self, folder=None):
        """(label, decision, reason) of the actuators skipped in the data folder, from its record."""
        folder = self._data_folder() if folder is None else folder
        try:
            with open(os.path.join(folder, SETTINGS_FILE)) as f:
                decisions = json.load(f).get("decisions") or {}
        except (OSError, ValueError):
            return []
        return [(key.split("#")[0], str(d.get("decision", "")), str(d.get("reason", ""))) for key, d in decisions.items()
                if d.get("final") and str(d.get("decision", "")).startswith("skipped")]

    def _refresh_retake_label(self, *_):
        label = getattr(self, "retake_label", None)
        if label is None:
            return
        skipped = self._skipped_in_folder()
        if skipped:
            names = ", ".join(s[0] for s in skipped[:self.RETAKE_NAMES_SHOWN])
            if len(skipped) > self.RETAKE_NAMES_SHOWN:
                names += f", ... and {len(skipped) - self.RETAKE_NAMES_SHOWN} more"
            label.setText(f"Skipped in this folder: {len(skipped)} ({names}). "
                          "START does not take them again; 'Retake skipped actuators' does.")
        else:
            label.setText("Skipped in this folder: none.")

    def _retake_skipped_clicked(self):
        """Shows the skipped actuators of the data folder; on Yes, takes them again (START on the same folder)."""
        title = "Retake skipped actuators"
        if self.thread is not None:
            QMessageBox.information(self, title, "A run is in progress. Press this after it ends (or after STOP).")
            return
        folder = self._data_folder()
        skipped = self._skipped_in_folder(folder)
        if not skipped:
            QMessageBox.information(self, title, f"No actuator was skipped in\n{folder or '(no data folder)'}")
            self._refresh_retake_label()
            return
        # short enough for any screen (2026-12-10 evening: a list of 63 lines went off the screen with its buttons):
        # up to RETAKE_NAMES_SHOWN names, one line per reason; the whole list under "Show Details..."
        labels = [label for label, _, _ in skipped]
        shown = ", ".join(labels[:self.RETAKE_NAMES_SHOWN])
        if len(labels) > self.RETAKE_NAMES_SHOWN:
            shown += f", ... and {len(labels) - self.RETAKE_NAMES_SHOWN} more"
        counts = collections.Counter(decision for _, decision, _ in skipped)
        why = "\n".join(f"  {n} x {decision}" for decision, n in counts.most_common())
        text = (f"Take {len(skipped)} skipped actuator(s) again in this folder?\n{folder}\n\n{shown}\n\n"
                f"Why they were skipped:\n{why}")
        info = (f"Each starts again from the initial amplitude of the window, with {self.max_attempts_spinbox.value()} "
                "tries (the same as an actuator not taken yet). Accepted actuators are kept as they are, and the BPM "
                "noise measured at the first START of this folder is used. Esc or Cancel: nothing is taken.")
        details = "\n".join(f"{label}: {decision}" + (f" ({reason})" if reason else "") for label, decision, reason in skipped)
        if self._ask_retake(text, info, details):
            self._start_retake()

    RETAKE_NAMES_SHOWN = 10

    def _ask_retake(self, text, info, details):
        """The question of 'Retake skipped actuators': True only for the Retake button (Esc and Cancel: False)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Retake skipped actuators")
        box.setText(text)
        box.setInformativeText(info)
        box.setDetailedText(details)
        retake = box.addButton("Retake", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is retake

    def _start_retake(self):
        """START on the data folder with the skipped actuators taken again (the flag is used once)."""
        print(f"Retake skipped actuators: {', '.join(s[0] for s in self._skipped_in_folder())}")
        self._retake_skipped = True
        try:
            self._start_button_clicked()
        finally:
            self._retake_skipped = False

    def _tag_folder_with_snr(self):
        """A new data folder gets the target at START at the end of its name (..._Orbit_dO1mm). A folder that already
        holds files (a resumed run) keeps its name; a target changed while running is in the record."""
        text = self.working_directory_input.text().strip()
        if not text or self._bounds_settings is None:
            return
        folder = os.path.expanduser(os.path.expandvars(text)).rstrip(os.sep)
        if os.path.isdir(folder) and os.listdir(folder):
            return
        s = self._bounds_settings
        tag = f"_dO{s.change_min:g}{self.bpm_unit}" if s.criterion == ab.CRITERION_CHANGE else f"_SN{s.snr_min:g}"
        tagged = re.sub(r"_(SN[0-9.]+|dO[0-9.]+[a-z]*)$", "", folder) + tag
        if tagged != folder:
            self.working_directory_input.setText(tagged)
            print(f"Data folder: {tagged} (acceptance at START in the name)")

    def _restore_bounds_controls(self, settings, noise_file=None, reference_folder=None):
        """The numbers of an earlier record that are in the window; the fixed rules stay as they are."""
        if not settings:
            return
        for widget, key in ((self.change_min_spinbox, "change_min"), (self.change_max_raise_spinbox, "change_max_raise"),
                            (self.reading_limit_spinbox, "reading_limit"), (self.margin_spinbox, "margin"),
                            (self.corrector_limit_spinbox, "corrector_limit"),
                            (self.mover_limit_spinbox, "mover_limit_um"), (self.max_attempts_spinbox, "max_attempts"),
                            (self.probe_shots_spinbox, "probe_shots"), (self.noise_shots_spinbox, "noise_shots")):
            if settings.get(key) is not None:
                value = settings[key]
                widget.setValue(int(round(value)) if isinstance(widget, QSpinBox) else float(value))
        # a record from before the switch (2026-12-10 evening) was taken with the limit on the reading itself
        index = self.limit_on_combo.findData(settings.get("limit_on") or ab.LIMIT_READING)
        if index >= 0:
            self.limit_on_combo.setCurrentIndex(index)

    # --- response bounds: monitor ---------------------------------------------------------
    def _on_beam_lost(self, reason):
        self.setWindowTitle(f"{self._window_title_prefix()} - {self.interface.get_name()} [PAUSED: no beam]")
        QMessageBox.warning(self, "No beam",
                            f"{reason}\n\nNothing was saved for this state and the actuator is back at its value.\n"
                            "Press RESUME when the beam is back: the same pair is taken again from '+'.\n"
                            "Or press STOP, and START later on the same folder to continue from here.")

    def _on_state_report(self, info):
        """One state was taken: draw its readings at once (the pair is judged after '-')."""
        self._on_bounds_report(info)

    def _on_bounds_report(self, info):
        self._last_bounds_info = info
        self._draw_bounds_plot(self.plot_widget, info)
        if self.sysid_plot_popup is not None and self.sysid_plot_popup.isVisible():
            self._draw_bounds_plot(self.sysid_plot_popup.plot, info)

    # --- small screens ------------------------------------------------------------------------
    PLOT_MIN_HEIGHT = 300

    def _make_options_scrollable(self):
        """On a small screen the options (with the bounds group) took all the height and the plot was squashed:
        the options now scroll, and the plot keeps at least PLOT_MIN_HEIGHT pixels."""
        options = getattr(self, "options_groupbox", None)
        parent_layout = getattr(self, "topGroupsLayout", None)
        if options is None or parent_layout is None or parent_layout.indexOf(options) < 0:
            return
        index = parent_layout.indexOf(options)
        parent_layout.removeWidget(options)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(options)
        scroll.setMinimumHeight(120)
        parent_layout.insertWidget(index, scroll, 1)
        self.options_scroll = scroll
        self.plot_widget.setMinimumHeight(self.PLOT_MIN_HEIGHT)

    def _open_live_plot_window(self):
        """The plot in its own window; it is drawn again for every judged pair (or pair of the earlier method)
        while it is open."""
        from SysID_GUI import PlotPopup
        if self.sysid_plot_popup is None:
            self.sysid_plot_popup = PlotPopup("SysID monitor (live)", parent=self)
            screen = self.screen().availableGeometry() if self.screen() is not None else None
            if screen is not None:
                self.sysid_plot_popup.resize(min(1100, int(screen.width() * 0.9)), min(700, int(screen.height() * 0.8)))
        plot = self.sysid_plot_popup.plot
        if self._last_bounds_info is not None:
            self._draw_bounds_plot(plot, self._last_bounds_info)
        elif self._last_plot_data is not None:
            self._draw_sysid_plot(plot, *self._last_plot_data)
        else:
            plot.figure.clear()
            axes = plot.figure.add_subplot(111)
            axes.axis("off")
            axes.text(0.5, 0.5, "Waiting for the first pair: this window follows the measurement",
                      ha="center", va="center", fontsize=11)
            plot.draw()
        self.sysid_plot_popup.show()
        self.sysid_plot_popup.raise_()
        self.sysid_plot_popup.activateWindow()

    def _show_sysid_plot_popup(self):
        if self._last_bounds_info is None and self._last_plot_data is None:
            return self._open_live_plot_window()
        if self._last_bounds_info is None:
            return super()._show_sysid_plot_popup()
        from SysID_GUI import PlotPopup
        if self.sysid_plot_popup is None:
            self.sysid_plot_popup = PlotPopup("SysID response bounds", parent=self)
        self._draw_bounds_plot(self.sysid_plot_popup.plot, self._last_bounds_info)
        self.sysid_plot_popup.show()
        self.sysid_plot_popup.raise_()
        self.sysid_plot_popup.activateWindow()

    def _draw_bounds_plot(self, plot, info):
        """Monitor of one actuator, linear axes, one bar or point per BPM (2026-12-10):
        1. dO = (O+ - O-) / 2 [BPM unit] (x and y; the plane the actuator moves in full colour) and the |dO| target;
        2. signed S/N = dO / sigma, with the S/N line (the BBA keeps S/N >= 3) or the S/N lower bound;
        3. the readings themselves in the plane the actuator moves: the orbit before (nothing moved), '+' and '-',
           and the reading limit. Drawn when '+' is taken (only 3 then), and again when the pair is judged.
        The upstream BPMs are shaded (their response should be 0); the dashed line is the actuator."""
        names = [str(n) for n in info["names"]]
        n = len(names)
        idx = np.arange(n)
        unit = info["bpm_unit"]
        partial = bool(info.get("partial"))
        change_mode = info.get("criterion") == ab.CRITERION_CHANGE
        figure = plot.figure
        figure.clear()
        ax_change, ax_snr, ax_read = figure.subplots(3, 1, sharex=True, gridspec_kw={"height_ratios": (1, 1, 1.2)})
        plot.axes = ax_change
        width = 0.4
        device = self._device_position_on_bpm_axis(info["label"].split(":")[0], names)
        upstream = np.asarray(info["upstream"], bool)
        for axes in (ax_change, ax_snr, ax_read):
            if np.any(upstream):
                axes.axvspan(-0.5, max(np.nonzero(upstream)[0]) + 0.5, color="0.5", alpha=0.15, lw=0)
            axes.axvline(device, ls="--", lw=1.2, color="purple")
            axes.grid(color="#EEEEEE")
            axes.axhline(0.0, color="0.3", lw=0.6)
        planes = list(info["planes"])

        if partial:
            for axes in (ax_change, ax_snr):
                axes.text(0.5, 0.5, f"'{info['sign']}' taken; dO and S/N when '-' is taken and the pair is judged",
                          transform=axes.transAxes, ha="center", va="center", fontsize=8, color="0.4")
            title = (f"{info['label']}  try {info['attempt']}/{info['max_attempts']}  +/-{info['amplitude']:.4g} "
                     f"{info['unit']}  ->  '{info['sign']}' taken")
        else:
            d_o = {p: np.asarray(info["d_o"][p], float) for p in "xy"}
            with np.errstate(divide="ignore", invalid="ignore"):
                signed = {"x": d_o["x"] / np.asarray(info["sigma_x"], float), "y": d_o["y"] / np.asarray(info["sigma_y"], float)}
            for offset, plane, color in ((-width / 2, "x", "C0"), (width / 2, "y", "C1")):
                moved = plane in planes
                ax_change.bar(idx + offset, np.nan_to_num(d_o[plane], nan=0.0), width, color=color,
                              alpha=1.0 if moved else 0.35, label=f"{plane}" + (" (moved)" if moved else ""))
                ax_snr.bar(idx + offset, np.nan_to_num(signed[plane], nan=0.0), width, color=color,
                           alpha=1.0 if moved else 0.35)
            if change_mode:
                for sign in (1, -1):
                    ax_change.axhline(sign * info["change_min"], color="C3", lw=1.2)
                ax_change.text(-0.45, -info["change_min"], f"target |dO| {info['change_min']:g} {unit}", color="C3",
                               va="bottom", ha="left", fontsize=7)
            if info.get("max_change") is not None and info.get("max_change_at"):
                at = str(info["max_change_at"]).split(":")[0]
                if at in names:
                    ax_change.plot([names.index(at)], [d_o[str(info["max_change_at"]).split(":")[-1]][names.index(at)]],
                                   "*", ms=10, color="C3", mec="k", mew=0.5, zorder=4)
            for sign in (1, -1):
                ax_snr.axhline(sign * info["snr_min"], color="C3", lw=1.0, ls=(0, (4, 3)))
            ax_snr.text(n - 0.5, info["snr_min"], f" S/N {info['snr_min']:g}" + (" (BBA)" if change_mode else " (lower bound)"),
                        color="C3", va="bottom", ha="right", fontsize=7)
            ax_change.legend(loc="upper left", fontsize=7, ncol=2, framealpha=0.6)
            if change_mode:
                biggest = info.get("max_change")
                result = (f"max |dO| {biggest:.3g} {unit} at {info.get('max_change_at')}" if biggest is not None
                          else "no downstream BPM")
            else:
                result = (f"{info.get('n_ok')}/{info.get('n_downstream')} downstream {'/'.join(planes)} at S/N >= "
                          f"{info['snr_min']:g}" if info.get("n_downstream") else "no downstream count")
            title = (f"{info['label']}  try {info['attempt']}/{info['max_attempts']}  +/-{info['amplitude']:.4g} "
                     f"{info['unit']}  ->  {info['decision']}  ({result})")

        # the readings in the moved plane: before, '+', '-'
        limit = info["reading_limit"]
        for plane in planes:
            before = info.get("before")
            if before is not None:
                ax_read.plot(idx, np.asarray(before[plane], float), "-", color="0.45", lw=1.2, marker=".", ms=4,
                             label=f"{plane} before")
            # '+' state: a cross, '-' state: a bar; the reading is at the crossing / at the height of the bar
            # (2026-12-10 evening; triangles left the user unsure whether the tip or the middle was the reading)
            for key, marker, color in (("plus", "+", "C3"), ("minus", "_", "C2")):
                orbit = info.get(key)
                if orbit is not None:
                    ax_read.plot(idx, np.asarray(orbit[plane], float), marker, color=color, ms=9, mew=1.8, ls="none",
                                 label=f"{plane} {'+' if key == 'plus' else '-'}")
        before = info.get("before")
        if info.get("limit_on") == ab.LIMIT_CHANGE and before is not None:
            # the limit is on the change: +/- limit around the orbit before, BPM by BPM (2026-12-10 evening)
            for plane in planes:
                base = np.asarray(before[plane], float)
                for sign in (1, -1):
                    ax_read.plot(idx, base + sign * limit, "--", color="C3", lw=0.9, drawstyle="steps-mid")
            ax_read.text(n - 0.5, float(np.nanmax(np.asarray(before[planes[0]], float))) + limit,
                         f" change limit +/-{limit:g} {unit} from before", color="C3", va="top", ha="right", fontsize=7)
        else:
            for sign in (1, -1):
                ax_read.axhline(sign * limit, color="C3", lw=1.0)
            ax_read.text(n - 0.5, limit, f" limit {limit:g} {unit}", color="C3", va="top", ha="right", fontsize=7)
        ax_read.legend(loc="lower left", fontsize=7, ncol=3, framealpha=0.6)
        ax_read.set_xticks(idx)
        ax_read.set_xticklabels(names, rotation=90, fontsize=7)
        for axes in (ax_change, ax_snr):
            axes.tick_params(labelbottom=False)
        ax_change.set_title(title, fontsize=9)
        ax_change.text(0.995, 0.95, f"+/-{info['amplitude']:.4g} {info['unit']}", transform=ax_change.transAxes,
                       ha="right", va="top", fontsize=10, fontweight="bold",
                       bbox={"boxstyle": "round,pad=0.25", "fc": "white", "ec": "0.6", "alpha": 0.9})
        ax_change.set_ylabel(f"dO [{unit}]", fontsize=8)
        ax_snr.set_ylabel("S/N", fontsize=8)
        ax_read.set_ylabel(f"reading {'/'.join(planes)} [{unit}]", fontsize=8)
        try:
            figure.tight_layout(pad=0.4, h_pad=0.2)
        except Exception:  # a very small window: keep the default layout
            pass
        plot.draw()
        plot.repaint()

    def _actuator_selection_filename(self):
        return "actuators.txt"

    # --- saving and loading the selection ------------------------------------------------
    SPLIT_SELECTION_FILES = ("correctors.txt", "quadrupole_movers.txt")

    def _selection_folder(self):
        folder = os.path.expanduser(os.path.expandvars(self.working_directory_input.text().strip()))
        return folder if os.path.isdir(folder) else os.path.expanduser("~/CERN-Flight_Simulator-Data")

    @staticmethod
    def _read_names(path):
        with open(path) as file:
            return [line.strip() for line in file if line.strip()]

    def _save_actuators_clicked(self):
        try:
            names = [item.text() for item in self.correctors_list.selectedItems()] or self._available_actuators()
            names = self._sort_actuators(names)
            start = os.path.join(self._selection_folder(), self._actuator_selection_filename())
            filename, _ = QFileDialog.getSaveFileName(self, "Save actuators", start, "Text (*.txt)")
            if not filename:
                return
            os.makedirs(os.path.dirname(filename) or ".", exist_ok=True)
            with open(filename, "w") as file:
                file.writelines(f"{name}\n" for name in names)
            movers = sum(name in self.mover_names for name in names)
            QMessageBox.information(self, "Save actuators",
                                    f"Saved {len(names) - movers} correctors and {movers} quadrupole movers to\n{filename}")
        except Exception as exc:
            QMessageBox.critical(self, "Save actuators", f"Could not save the selection:\n{exc}\n\n"
                                 "Choose a folder you can write to (e.g. under ~/CERN-Flight_Simulator-Data).")

    def _load_actuators_clicked(self):
        try:
            start = os.path.join(self._selection_folder(), self._actuator_selection_filename())
            filename, _ = QFileDialog.getOpenFileName(self, "Load actuators", start, "Text (*.txt)")
            if not filename:
                return
            names = read_selection_file(filename)
            folder = os.path.dirname(filename)
            if os.path.basename(filename) in self.SPLIT_SELECTION_FILES:
                # correctors.txt and quadrupole_movers.txt of one SysID folder are loaded together
                for other in self.SPLIT_SELECTION_FILES:
                    path = os.path.join(folder, other)
                    if other != os.path.basename(filename) and os.path.isfile(path):
                        names += read_selection_file(path)
            names = list(dict.fromkeys(names))
            items = {self.correctors_list.item(i).text(): self.correctors_list.item(i) for i in range(self.correctors_list.count())}
            quadrupoles = getattr(self.interface, "quadrupoles", None) or getattr(self.interface, "Qmagnames", None) or []
            found, ignored = match_selection(names, items, self.mover_names, quadrupoles)
            print(selection_report(filename, found, ignored, self.mover_names))
            if not found:
                show_message(self, "warning", "Load actuators", f"No actuator of this window is listed in\n{filename}\n\n"
                             + _ignored_text(ignored))
                return
            if self.pattern_corrs_input.text().strip():
                # A pattern would re-select the list the next time it is applied
                self.pattern_corrs_input.blockSignals(True)
                self.pattern_corrs_input.clear()
                self.pattern_corrs_input.blockSignals(False)
            self.correctors_list.clearSelection()
            for name in found:
                items[name].setSelected(True)
            show_message(self, "information", "Load actuators", selection_report(filename, found, ignored, self.mover_names))
        except Exception as exc:
            QMessageBox.critical(self, "Load actuators", f"Could not load the selection:\n{exc}")

    def _actuator_label(self):
        return "Actuator"

    def _save_names_if_missing(self, base_dir, filename, names):
        super()._save_names_if_missing(base_dir, filename, names)
        if filename == self._actuator_selection_filename():
            # Selection files of the corrector and QM response-matrix GUIs
            names = [str(name) for name in names]
            correctors = [name for name in names if name not in self.mover_names]
            movers = [name for name in names if name in self.mover_names]
            if correctors:
                super()._save_names_if_missing(base_dir, "correctors.txt", correctors)
            if movers:
                super()._save_names_if_missing(base_dir, "quadrupole_movers.txt", movers)

    def _device_position_on_bpm_axis(self, device_name, bpm_names):
        # Movers are named after their quadrupole (QM15FF); the sequence may list the BPM on it (MQM15FF).
        sequence = list(self.interface.get_sequence())
        for candidate in (device_name, f"M{device_name}"):
            if candidate in sequence:
                return super()._device_position_on_bpm_axis(candidate, bpm_names)
        return -0.5


def main():
    app = QApplication(sys.argv)
    from machine_interfaces.Backend import SelectInterface

    interface = SelectInterface.choose_acc_and_interface()
    if interface is None:
        return 1

    time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    dir_name = os.path.expanduser(f"~/CERN-Flight_Simulator-Data/{interface.get_name()}_{time_str}_KickerQM")
    window = MainWindow(interface, dir_name)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
