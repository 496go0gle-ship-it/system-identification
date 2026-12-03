# System Identification

Machine excitation and data acquisition for corrector and quadrupole-mover system identification.

For correctors, the application applies positive and negative kicks relative to their initial settings, records the beam response, and restores the initial settings after each pair of measurements. The acquired data can be used to calculate a response matrix.

## Usage

Select the machine or simulation interface, the correctors to excite and the BPMs to include in the measurements.

In the GUI, configure:

- Initial horizontal and vertical kick amplitudes.
- Optionally, an initial amplitudes file that sets the initial amplitude per actuator (actuators not in the file use the common values above). CSV/text: one `name, amplitude` per line (`#` comments and a header line allowed); JSON: `{"ZH3X": 0.2, "QM15FF": {"x": 50, "y": 80}}`. Amplitudes are in the actuator's own unit (corrector unit, um for movers); a mover plane is written `QM15FF:x` / `QM15FF:y`, a mover name alone sets both planes.
- The limits of the automatic amplitude adjustment (auto-adjust factor min / max, default 0.8 / 2.0).
- Optional beam energy and intensity changes.
- Maximum corrector strengths.
- Target horizontal and vertical orbit excursions.
- Number of iterations and output directory.

During successive SysID cycles, the application adjusts the kick amplitudes to approach the target orbit excursion while respecting the configured corrector limits. After each +/- pair the amplitude is multiplied by target / observed, clipped to [min, max], and smoothed as 0.8 * new + 0.2 * old, so one cycle changes it by x0.84 ... x1.8 with the default limits (0.8 * max + 0.2 in general). With no measurable orbit change the factor is 1.5 (at most the max factor). The amplitudes can increase or decrease depending on the measured response. The combined corrector + mover window (`SysID_corrector_and_mover_GUI.py`) records the file, the initial amplitude used for each actuator and the limits in `sysid_settings.json`.

Monitor the response plots during acquisition. Paired positive/negative measurements are saved as `DATA*.pkl` snapshots for offline reconstruction in Response Matrix.

## GUI variants

- `SysID_GUI.py`: excitation using corrector magnets.
- `SysID_QM_GUI.py`: excitation using horizontal and vertical quadrupole-mover displacements, with configurable displacement ranges and target orbit excursions.

The separate `SysID_rnd_GUI.py` script provides an experimental random-excitation version of the application.

## Development

Development, issues and pull requests are hosted on [GitHub](https://github.com/flight-simulator-framework/system-identification). The [CERN GitLab repository](https://gitlab.cern.ch/flight-simulator/system-identification) receives updates from GitHub through a pull mirror.

## Installation and startup

On a control-room computer, install the applications with the deployment script of your machine: [CLEAR](https://github.com/flight-simulator-framework/machine-interfaces/blob/master/backends/clear/clear_deploy.md), [ATF2](https://github.com/flight-simulator-framework/machine-interfaces/blob/master/backends/atf2/atf2_deploy.md), [ESRF](https://github.com/flight-simulator-framework/machine-interfaces/blob/master/backends/esrf/esrf_deploy.md) or [FACET2](https://github.com/flight-simulator-framework/machine-interfaces/blob/master/backends/facet2/facet2_deploy.md). It creates a shared virtual environment and one launcher per GUI, e.g. `./SysID_GUI.sh`.

For a local installation, use Python 3.11 or newer and keep the repositories in one directory. The commands below clone from GitHub; to clone from CERN GitLab instead, replace `https://github.com/flight-simulator-framework/` with `https://gitlab.cern.ch/flight-simulator/`:

```bash
git clone https://github.com/flight-simulator-framework/machine-interfaces.git
git clone https://github.com/flight-simulator-framework/system-identification.git
python3 -m venv venv
source venv/bin/activate
pip install -e machine-interfaces -e machine-interfaces/backends/esrf -e system-identification
cd system-identification
python SysID_GUI.py
```

Replace `esrf` with `atf2` or `facet2` for another machine. For ATF2, also build the magnet current–strength conversion library from the directory containing the repositories; this requires `gcc`, `gfortran` and `make`:

```bash
make -C machine-interfaces/backends/atf2/machine_interfaces_atf2/libmagnet libmagnet.so CFLAG=-fPIC
```

The CLEAR control-system packages are available only from the CERN Acc-Py index; elsewhere, install only the CLEAR simulation:

```bash
pip install rf-track cpymad
pip install --no-deps -e machine-interfaces/backends/clear
```

For quadrupole-mover measurements, run `python SysID_QM_GUI.py`. For the real ESRF machine, set `TANGO_HOST` before starting the GUI.
