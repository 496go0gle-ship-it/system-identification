# Changes on branch `atf2-ext-orbit-analysis` (system-identification)

Base: `flight-simulator-framework/system-identification` `master` at `3e7f4ab`.
Japanese version: [CHANGES_atf2-ext-orbit-analysis.ja.md](CHANGES_atf2-ext-orbit-analysis.ja.md)

New file: `SysID_corrector_and_mover_GUI.py`. `SysID_GUI.py` and `SysID_QM_GUI.py` are unchanged.

## What it does
One SysID run excites correctors and quadrupole movers together, in the order of the list (correctors first, then movers in beamline order). Each actuator is measured with the same procedure as the existing applications:

| Actuator | Procedure (as in) | Data file |
|---|---|---|
| Corrector | +/- kick around the current setting, adaptive kick (`SysID_GUI.py`) | `DATA_<corrector>_<p\|m><iter>.pkl` |
| Quadrupole mover | +/- displacement in x, then in y, mover restored after each axis (`SysID_QM_GUI.py`) | `DATA_<quad>_<x\|y>_<p\|m><iter>.pkl` |

All files go to one folder, so `ComputeResponseMatrix_GUI.py` (correctors) and `ComputeResponseMatrix_QM_GUI.py` (quadrupole movers) can both be run on it. The selection is saved as `actuators.txt` (used to resume), `correctors.txt` and `quadrupole_movers.txt`.

## Window
- One list with every corrector and every usable mover; the pattern field accepts both (e.g. `ZH*, QM1*FF`).
- Corrector settings: the existing fields (initial kick, max strength).
- Mover settings: new fields **Mover initial X/Y [um]** (default 100) and **Max mover range X/Y [um]** (default 1000), the same defaults as SysID QM.
- The target orbit excursion, number of cycles, BPM samples and measurement modes (orbit / energy / intensity) apply to both.

## Usable movers
For `ATF2_Ext` and `ATF2_Ext_RFT` only the 22 final-focus quadrupoles are offered: `QM16FF`, `QM15FF`, `QM14FF`, `QM13FF`, `QM12FF`, `QM11FF`, `QD10BFF`, `QD10AFF`, `QF9BFF`, `QF9AFF`, `QD8FF`, `QF7FF`, `QD6FF`, `QF5BFF`, `QF5AFF`, `QD4BFF`, `QD4AFF`, `QF3FF`, `QD2BFF`, `QD2AFF`, `QF1FF`, `QD0FF`.
- These are the quadrupoles whose mover read-backs are present in the 2026-11-19 machine data; the extraction-line quadrupoles `QF1X` ... `QF21X` have none (SysID QM still lists them).
- The research setup (`orbit_correction_setup_1101`) uses 21 of them: every one except `QM16FF`, which is upstream of the last correctors `ZH1FF` / `ZV1FF`.
- Other interfaces get every mover their `get_quadrupole_movers_names()` returns.

## Differences from running SysID and SysID QM separately
- **Resume:** a mover excitation whose DATA file exists is not measured again, in every iteration. SysID QM measures again in iterations after the first.
- **Plot marker:** the position of a mover on the plot falls back to the BPM on the same quadrupole (`QM15FF` → `MQM15FF`), because the ATF2 Ext sequence lists BPM names.

## Verification (RF-Track simulation, `ATF2_Ext_RFT`)
- Worker run with `ZH1X`, `ZV1X`, `QM15FF`, `QD0FF`, 1 iteration: 12 DATA files, 6 plots (`ZH1X`, `ZV1X`, `QM15FF:x`, `QM15FF:y`, `QD0FF:x`, `QD0FF:y`), correctors and movers back at their initial values, a second run measures nothing again.
- From that folder: corrector response matrix (`ZH1X`, `ZV1X`) and quadrupole-mover response matrix (`QM15FF`, `QD0FF`, x and y) are both computed.
- The window opens with 51 actuators (29 correctors + 22 movers) and writes the three selection files.
- Not checked on the real machine or by pressing START in the window.

## Selection files and logs (added)
- **Selection files:** "Load actuators" reads names separated by newlines, spaces or commas, with `#` comments. A mover may be written `QM15FF`, `qm15ff`, `QM15FF:x` or `MQM15FF` (the BPM on the quadrupole). After loading, the selected correctors and movers and the names not selected (quadrupole without a mover, or not in the list) are shown and printed. A leftover name pattern, which would override the selection, is cleared. Same rules as the combined BBA.
- **Terminal log:** a header with the correctors and movers and their units; each excitation prints "start -> excited value (step)", correctors in their strength unit (A on the machine), movers in um; movers also print the position read back after the move (`WARNING` beyond 15 um); after each actuator, the largest orbit change and the next amplitude.
- Checked (RF-Track): 6 correctors + 5 movers measured; the mover x/y DATA files are written and the log above is printed.

## Mover read-back check (added)
- After each move, the setpoint read back and the encoder change are printed. A `WARNING` is printed when the setpoint is more than 15 um from the request, or the encoder moved by an amount more than 15 um different from the request. The encoder is compared by magnitude; a reversed one is reported as "encoder counts opposite to the setpoint" (on the machine: `QF1FF` and `QD0FF` in x).

## Settings, progress and log record, and restoring settings (added)
- **Why:** in the machine SysID of 2026-11-19, many correctors' ±0.01 A excitations were buried in BPM noise, and the ZH7X column was spoiled by an orbit jump during its measurement. Afterwards there was no way to tell which settings were used and how well each excitation worked. The record is the same idea as the combined BBA's.
- **Change** (new file `system_identification/run_record.py`):
  - `sysid_settings.json` in the data folder, written when START is pressed.
    - `settings`: every option of the window:
      - interface, folder, measuring mode
      - actuators, BPMs
      - initial kicks, target orbit excursion, max current
      - mover initial step and range, Niter, BPM samples, units
      - code commits (or git's reason when it cannot tell)
    - `runs`: one entry per START or resume, appended, never overwritten.
      - start and end time, pairs measured
      - how the run ended: finished, stopped (STOP, or a corrector did not return), error (with the reason)
      - still `running` means the program did not reach the end
    - `excitations`: one per measured ± pair, with the kick, the largest orbit change and its BPM, its signal/noise, and the next kick.
  - Each pair prints its `signal/noise`, with a WARNING below 3 ("this response is unreliable; increase the excitation or BPM samples"). The noise is √(σ₊² + σ₋²) / (2√shots) from the shot spread of the two states.
  - Every line printed during the run is appended, with the time, to `sysid_log.txt` (mode change and restore included).
  - Choosing a folder holding `sysid_settings.json` with the folder "…" button puts the last run's settings back in the window. It also shows how that run ended and which excitations were buried in noise.
  - A failure to write the record never stops the measurement (a warning is printed).
- **Checked (RF-Track, `ATF2_Ext_RFT`, 2 correctors and 2 movers):**
  - A finished run gave `finished` with 6 pairs and a 50-line log.
  - STOP after the first pair gave `stopped` (STOP pressed).
  - `set_correctors` raising during the measurement gave `error` with the reason.
  - A resume in the same folder with Niter 2 gave a second `runs` entry (resumed), skipped iteration 0 and measured the 6 pairs of iteration 1.
  - Restoring into a new window brought back the settings and selection.
  - Not yet checked on the machine.
- Noticed, unchanged: `SysID_GUI.py` divides its error bars by the square root of the number of BPMs instead of the number of shots (`nsamples = stdx.size`). This affects the plotted error bars only; the record's signal/noise uses the shot count.

## Amplitude set per actuator by a lower and an upper bound on the response (Response bounds, added 2026-12-09, not committed)
- **Why:** the automatic adjustment matches the largest change among the selected BPMs to a target. On the machine (2026-11-19 and 20), about half of the correctors left more than half of their downstream BPMs below the noise, and a pair with a beam jump (ZH7X) went into R. This follows the requirements of 12/9: an S/N lower bound; upper bounds of 2 mm reading, 5 A corrector and 1000 µm mover; zero upstream; a skip when the bound cannot be reached; and a resume after a beam loss. The review is in `corrector-mover-bba-notes/sysid-requirements-review-1209.md`.
- **Change:**
  - New file `system_identification/amplitude_bounds.py`, with functions that do not use Qt: the noise table, upstream and downstream BPMs, S/N (|ΔO| ÷ σ), the amplitude allowed by the upper bounds, the decision, and the jump and beam checks.
  - A "Response bounds" group in the window, on by default. When it is off, the earlier automatic adjustment runs. The S/N lower bound and the fraction can be changed while running; the change applies from the next pair.
  - At START, the BPMs are read with nothing moved (1800 shots by default). `NOISE_<time>.pkl` and `bpm_noise_<time>.csv` are kept in the folder. A chosen table file is used instead.
  - Each actuator (each plane of a mover) is taken in attempts:
    - right after each setting, 2 shots are read (the probe);
    - with no beam, the actuator goes back and the run pauses;
    - with a reading above the limit, the actuator goes back and the amplitude is lowered.
  - After '+' and '−' are recorded, the pair is checked for beam, the reading limit, a jump and the lower bound, in that order. It is then accepted, taken again (at most 3 attempts, at most ×3 per attempt), or skipped with a reason. A pair that is not used goes to `rejected_pairs/` and never enters R.
  - `sysid_settings.json` gains `decisions` (one per actuator) and `events` (noise, no beam, probe above the limit, old half pair). Each pair's `bounds` holds the S/N per BPM.
  - Resume in the same folder:
    - accepted pairs are neither retaken nor judged again;
    - skipped actuators are measured only with "Retry actuators skipped earlier", and an actuator whose attempts were used up continues from its last amplitude;
    - a half pair older than 60 s is retaken on both sides.
  - Monitor plot: the signed S/N per BPM, with the lower bound and the upstream side shaded, and the largest |reading| of ± with the 2 mm line. Double-click for a separate window.
- **Checked:**
  - `tests/test_amplitude_bounds.py`: all 14 unit tests pass.
  - `tests/sim_bounded_sysid.py`: all 8 checks pass. It runs on RF-Track (`ATF2_Ext_RFT`) with 6 correctors, 2 movers (4 planes) and 24 BPMs, and adds a beam jump and a beam stop. With S/N ≥ 1, 10 of 10 were accepted and the largest recorded reading was 1.89 mm. Only the accepted pairs stayed in the folder, and the response-matrix code built R from it.
  - `tests/gui_bounds_check.py` (window opened offscreen): all 9 checks pass.
  - The simulation found one bug, now fixed: a resume overwrote the record of accepted pairs with the initial amplitude.
  - Not yet checked on the machine.

## No-beam check for scattered readings, first amplitude from an earlier SysID, and a launcher to try the window (added 2026-12-09, not committed)
- **Why:** the experimenter asked four things. Without beam, the readings may jump around rather than read 0. Can the first amplitude be worked out from the chosen S/N? Was the 2.0× cap of the 0.8–2.0 adjustment removed? And they want to run the window on the simulation themselves.
- **Change:**
  - `amplitude_bounds.py`, no-beam checks:
    - `shot_scatter()` and `scatter_check()`: a state counts as no beam when, in half or more of its successive shot pairs, the median over the BPMs of |shot k+1 − shot k| / (√2 σ) is above `beam_scatter_max` (5).
    - `probe_beam_check()`: checks the last two probe shots, and the upstream BPMs against the orbit before moving.
    - `noise_check()`: the noise measured at START is not used when the median σ is above `noise_max` (0.2 mm).
    - `beam_check()` also checks the scatter when σ is given.
    - The default of `probe_shots` is now 3.
  - `amplitude_bounds.py`, first amplitude:
    - `ReferenceResponse.from_folder()` reads the response per unit amplitude from the ± pairs of an earlier SysID folder. The amplitude is half the difference of bdes / xdes / ydes between the two states.
    - `start_amplitude()` takes the smallest of: the amplitude needed for the lower bound × 1.2, the reading limit, the hardware room, and `start_max_factor` (10) × the reference amplitude. When the reference response was inside its noise, it gives an at-least value.
  - New file `system_identification/start_amplitudes.py` prints the table of first amplitudes the day before. `--write` writes an Initial amplitudes file.
  - Window:
    - new fields "No beam: shot-to-shot >", "median sigma <=" and "First amplitudes from";
    - with the bounds on, the Auto-adjust factor (0.8–2.0) and the Target orbit excursion are greyed out.
  - The orbit before moving is read again after RESUME, and is not made from a pair with a jump or without beam.
  - Small screens: the Options group scrolls, and the plot in the window keeps at least 300 pixels. "Plot in own window" opens the plot in a separate window that is redrawn for every pair; it opens even before the first pair. The launcher's `--plot-window` opens it at the start.
- 2026-12-09 (after the first trials on the window)
  - No beam does not pause at once: the actuator is put back, and after 1 s the same pair is taken again from '+'. Only after 3 retakes in a row without beam (field "then take again before pausing") does the run pause. The raw data of 11/20 14:30-14:40 had 8 dips of 1-5 shots in 10 minutes. Each retake is recorded as a "beam dip" event.
  - "No beam: shot-to-shot >" cannot go below 3: at 1 the run stopped with beam (with beam it is about 0.7). The message names the field and the value that was passed.
  - A noise table read from a file is checked right after START against 10 shots: when 30% or more of the BPMs spread more than 3 x their file sigma (median absolute deviation, so one jump does not count), the run stops with the reason. This prevents the run in which the real-machine table was used in the simulation and 0 of 63 planes were accepted. On the 410 states of 11/19-20 it stops only on the one state where the beam was unstable for 8 shots.
  - 20 unit tests, 15 window checks and the simulation checks (with the dip retake) pass.
- 2026-12-09 (after the experimenter's check list)
  - The raw shots of the noise measurement are also written as CSV (`NOISE_<time>_shots.csv`), in the layout of the BPM export xlsx (one row per shot, "<BPM> X (um)", "<BPM> Y (um)"), so that sigma can be computed again in another way.
  - "No beam: ICT" (off by default): when ticked, the ICT read once per state and once after the probe shots also counts as no beam below a threshold (0.05), and the pair is taken again 1 s later. The default name is the DR ICT `BIM:DR:nparticles` (median 0.29 on 11/19-20, lowest with beam 0.115). If the interface does not read that name, the run stops at START with the reason.
  - A new folder gets `_SN<lower bound>` at the end of its name at START (e.g. `..._Orbit_SN1.5`). A folder that already holds files (a resumed run) keeps its name.
  - The monitor plot shows the amplitude +/-A with its unit in the upper right.
  - New file `plot_sysid_responses.py`: for any SysID folder, a figure of R and S/N per actuator (amplitude, decision and time in the upper right), a PDF of all of them and a CSV of the numbers.
  - Simulation: the BPM noise of the model can follow a sigma table BPM by BPM (`sim_bounded_sysid.RealNoise`; the launcher uses the 11/20 14:30-14:40 table by default, `--model-noise` for the earlier 10 um). A simulated DR ICT (`BIM:DR:nparticles`) and a single ICT read near 0 were added.
  - New file `tests/sim_bba_from_sysid.py`: builds R in the BBA window from a simulated SysID folder and checks that it corrects the orbit of the same model.
  - 22 unit tests, 23 window checks, the simulation checks (real noise, ICT) and the window self-test pass.
- 2026-12-09 (item 2: jitter-subtracted readings)
  - New `jitter_subtract_sysid.py`: adds the jitter-subtracted readings `bpms_jitter_subtracted` to every DATA pkl of a SysID folder and writes them to `<folder>_jitter_subtracted` (the raw readings stay in `bpms`). Same method as V4 of the analysis (`analysis-1119-1120/scripts/js_v4.py`, `js_build.py`): the jitter at the other BPMs is fitted from the x and y of the BPMs upstream of the actuator and subtracted; the folder's noise measurement (`NOISE_*.pkl`) is used in the fit too. Prints the cross-validated std after / before per actuator.
  - With "R from jitter-subtracted readings" ticked in the combined BBA (beam-based-alignment), R is built from those readings and `response_readings` is recorded.
  - `tests/sim_bba_from_sysid.py --jitter-subtracted`: also corrects with the R from the subtracted readings.
  - New file `tests/sim_gui_launcher.py`: it opens the window on RF-Track with buttons for a beam stop and a jump, and `--selftest` runs from START to the end unattended. Also new: `tests/sim_selection/`.
  - `tests/sim_bounded_sysid.py` gains `--beam-off scatter|zeros` and `--reference`.
- **Checked:**
  - All 18 unit tests and all 12 window checks pass.
  - Simulation (8 checks): the probe stopped and the pair was retaken whether the readings jumped around or read 0 during the beam stop.
  - With the first amplitude from a reference at S/N 3, 10 of 10 planes were accepted in the first START, and the attempts fell from 21 to 11.
  - Through the window (selftest):
    - at S/N 1, two runs out of three gave 10/10, and in the third ZH8X used up its attempts;
    - at S/N 3 with a reference, the run gave 10/10.
  - `start_amplitudes` read all 63 planes of the 2026-11-20 machine folder.
  - Not yet checked on the machine.

- 2026-12-10 (BBA window in the simulation)
  - New file `tests/sim_bba_gui_launcher.py`: opens the combined BBA window (`BBA_corrector_and_mover_GUI.py` of beam-based-alignment) on the model of the SysID simulation (aligned, QF7FF offset, 11/20 noise table). By default it builds the noise-free R of the model for the actuators and BPMs of the 11/20 SysID and loads it as Trajectory data; `--trajectory` takes R from a SysID folder, `--misalign` starts with the movers offset by 100 um. The 11/20 BBA settings are set, and a "Simulated machine" window shows the true (noise-free) orbit. `--selftest` runs one correction offscreen.
  - Checked: from the orbit as built, 3 steps with the model R took the true orbit rms x/y from 66/332 to 9/79 um; from movers offset by 100 um, 10 steps took it from 716/2478 to 5/18 um.
  - machine-interfaces reversed the corrector polarity of the model (to match the machine). SysID folders taken on the model before 2026-12-10 have corrector columns of the opposite sign and must be taken again; `sim_bba_from_sysid.py` and `sim_bba_gui_launcher.py --trajectory` warn about such folders. The SysID simulation (`sim_gui_launcher.py --selftest`) and the 22 unit tests pass.
  - How to: `corrector-mover-bba-notes/bba-sim-howto.md`.

- 2026-12-10 (linear S/N axes, picking the actuators buried in the noise, files for the data folder)
  - The S/N axes are linear (asked for): the bottom row of `plot_sysid_responses.py` and the top of the monitor plot of the SysID window (they were log and symlog). A folder without a record (such as 11/20) gets a line at S/N 1.
  - `plot_sysid_responses.py`: the machine's sequence has no quadrupoles, only the BPMs on them (MQD4BFF...). The figures did not find a mover there, so for machine folders they had no upstream / own-BPM shading and put the movers last in name order. The mover is now found by the BPM M+name, as the window's check (`amplitude_bounds.bpm_sides`) does. `--noise` takes a noise table.
  - New file `pick_low_snr_actuators.py`: picks from the numbers of the response figures (`responses.csv`) of a SysID folder the actuators buried in the noise: fewer than `--fraction` (default 50%) of the downstream BPMs in the moved plane at S/N >= `--snr` (default 1), the window's lower bound rule. It writes them to `low_snr_actuators.txt` (for "Load actuators" of the window) and prints the factor each amplitude would need. The amplitude itself is left to the window, with the folder in "First amplitudes from".
  - `tests/sim_gui_launcher.py --actuators FILE|all`: opens with only the actuators of a selection file (or all). The `--selftest` verdict counts the selected planes.
  - New folder `data_folder_files/`: `00_options.md` (the first settings of the windows) and `00_commands.md` (commands to copy and paste), to be copied into the data folder (`~/CERN-Flight_Simulator-Data/`).
  - ZX (ZX1X, ZX2X) is treated as a horizontal corrector: `plot_sysid_responses.py`, `pick_low_snr_actuators.py` and `start_amplitudes.py` took the plane as "x for ZH, y otherwise" and judged ZX in y; the window and the interface (`hcorrs`) move ZX in x.
  - **Checked:**
    - On the 2026-11-20 machine folder (with the 11/20 noise table) 11 correctors were buried (all at +/-0.01 A; factors needed 1.4 to 7.1). The movers at 100 um all reached the bound.
    - Simulation: a first pass over 51 actuators (72 planes) at 0.136 G*m (0.01 A) and 100 um, then the 7 buried ones again with the first folder in "First amplitudes from" at S/N 1: 6 accepted (5 at the first attempt). Downstream BPMs at S/N >= 1: ZV1X 11/24 -> 20/24, ZV2X 9/24 -> 22/24, ZV3X 5/23 -> 21/23, ZX2X 7/22 -> 16/22, ZH6X 0/18 -> 9/18, ZH8X 7/17 -> 15/17. ZX1X used up its 3 attempts (2/24 -> 10/24): near the bound the measured S/N contains noise, does not grow in proportion to the amplitude, and the amplitude needed is underestimated.
    - The 22 unit tests pass. Not yet tried on the machine.

## Warning for older model folders (BPM mounted on a mover, 2026-12-10)
- Since 2026-12-10 13:00 the RF-Track model of machine-interfaces moves the BPM mounted on a mover with it. SysID folders taken on the model before that have about 0 (instead of about -1) at the mounted BPM of each mover column.
- `tests/sim_bba_gui_launcher.py` (`--trajectory`) and `tests/sim_bba_from_sysid.py` warn about such folders (as for the corrector polarity).
- Response bounds of the SysID window (`amplitude_bounds.py`) already leaves the mounted BPM out of the lower-bound count and keeps it in the reading upper bound (2 mm); unchanged.
