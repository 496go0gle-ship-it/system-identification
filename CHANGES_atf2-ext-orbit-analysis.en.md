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

## The simple method of 12/11: accept at 1 mm of the largest downstream change, a record of every BPM's readings and S/N, a readings plot (2026-12-10)
- **Decision (2026-12-10):** on 12/11 a pair is accepted when the largest change of the downstream BPM readings in the moved plane exceeds 1 mm, and every BPM's readings and S/N are recorded. The BBA builds R from the responses at S/N >= 3 only (beam-based-alignment, same day). The S/N-share method stays as a point to look at later.
- **"Accept when" in the window (`amplitude_bounds.BoundsSettings.criterion`):**
  - `max downstream |dO| >= target` (the window starts with it, `criterion="change"`): dO = (O+ - O-) / 2 (the change from the setting before to one side). Accepted when the largest |dO| over the downstream BPMs in the moved plane (BPMs with a sigma; not the mover's own BPM, not upstream) reaches the target (`change_min`, 1 mm). Below it the amplitude is raised in proportion to 1.1 x the target (`change_safety`), at most x10 per attempt (`change_max_raise`, "Max raise (x), |dO|"). Limits (2 mm, 5 A, 1000 um), jumps and no-beam as before.
  - `S/N at a share of downstream` (`criterion="snr"`, the method of 12/9): unchanged. A record without `criterion` (older folders) is read back as this one, and it stays the default of `BoundsSettings` so that the older scripts and tests are unchanged.
  - With the 1 mm method the S/N field is "S/N line, shown" (3 by default, as the BBA): drawn and counted, not used to accept. Switching the method swaps 1 and 3 (a value changed by hand is kept).
  - "Keep the pair below the target (at the limit or the last attempt)" (`keep_at_limit`, off by default): on, an actuator whose target needs more than a limit allows is taken at the limit and kept (`accepted: below the target, kept`), as is a pair below the target at the last attempt. Off, such an actuator is skipped as before (no column in R).
  - First amplitudes from a reference folder use "the largest change reaches 1.1 mm" with the 1 mm method.
  - The data folder name ends with `_dO1mm` (`_SN<bound>` with the S/N method).
- **Every BPM's readings and S/N:** each judged pair adds one row per BPM and plane to `bpm_readings.csv` (`amplitude_bounds.append_bpm_table`): time, actuator, iteration, attempt, amplitude, decision, method, largest downstream change and where, BPM, plane, upstream / downstream / own (the BPM on the mover), judged plane or not, readings before / + / -, dO, sigma, S/N. Pairs not used (`rejected_pairs/`) keep their rows with their decision. The per-pair record in `sysid_settings.json` also has `criterion`, `change_min`, `max_change`, `max_change_at`.
- **New `bpm_readings_summary.py`:** one line per accepted pair from `bpm_readings.csv` (decision, amplitude, largest downstream change and BPM, downstream BPMs in the moved plane at S/N >= 3); `--all` also the pairs not used.
- **Monitor plot (three linear panels, as suggested):** dO [mm] (x and y, the moved plane dark, +/-1 mm, a star at the largest change); signed S/N (line at 3); the readings themselves in the moved plane (before, +, -, +/-2 mm). The bottom panel is drawn as soon as '+' is taken, and everything again when the pair is judged (`CombinedWorker.state_report`).
- `tests/sim_gui_launcher.py`: `--criterion change|snr` (default change), `--change-min`, `--keep-at-limit`; `--snr-min` defaults to the window's value.
- **Checked:**
  - 29 unit tests pass (7 new for the 1 mm method).
  - Simulation (RF-Track, 11/20 noise table, MQD4BFF y at -1.3 mm, 51 actuators / 72 planes from 0.136 G*m and 100 um):
    - `Keep` off: 40 of 72 planes accepted; 32 skipped (24 reading limit, 8 hardware limit). **Of the 13 vertical correctors only ZV2X is left:** MQD4BFF y at -1.3 mm leaves 0.7 mm to the 2 mm limit (0.56 mm with margin 0.8), so an actuator that moves MQD4BFF the most cannot reach 1 mm.
    - BBA with that folder's R (S/N >= 3), 10 iterations from movers offset 100 um rms: true orbit rms x / y 1638 / 5911 -> 309 / 4691 um. The noise-free model R (72 columns) gives 15 / 37 um.
    - `Keep` on (before the last-attempt pair was kept): 62 planes accepted (22 kept at a limit); 10 used up their attempts when the pair aimed at the limit read above 2 mm on the probe. BBA: 20 / 60 um with S/N >= 3, 35 / 64 um with every response.
    - `Keep` on (this version: the last-attempt pair is kept too): 71 planes accepted (41 at 1 mm, 30 kept below the target); only ZV3X used up its attempts (the third read above the limit on the probe). BBA (71 columns): 17 / 53 um with S/N >= 3, 17 / 44 um with every response.
    - The window checks (`tests/gui_bounds_check.py`): 25 pass (new: the `_dO1mm` name and the S/N line at 3 for the 1 mm method).
  - Not yet tried on the machine.

## "Keep the pair below the target" on by default (2026-12-10 evening)
- **Decision (2026-12-10 evening):** "Keep the pair below the target (at the limit or the last attempt)" is on by default (there is no reason to turn it off for now). "Accept at 1 mm" means: when the change of any one BPM exceeds 1 mm, the readings of every selected BPM at that amplitude are recorded as the SysID data. Which elements of the column are used is decided only in the BBA, by S/N.
- **Change:** `BoundsSettings.keep_at_limit` defaults to True and the window's box is ticked by default, also when an earlier record has no value. `tests/sim_gui_launcher.py --keep-at-limit` is on by default (`--no-keep-at-limit` to turn it off).
- **Checked:** 31 unit tests (new: the default is on; the last-attempt pair is kept) and 26 window checks pass. The code already records the readings of every selected BPM (24 BPMs x x, y) of the accepted pair in `DATA_<actuator>_p/m<iteration>.pkl` and `bpm_readings.csv` (48 rows each for ZH1X and ZV1X in the simulation).

## Response bounds in the window: only the fields of the 12/11 method (2026-12-10 evening)
- **Instruction (2026-12-10 evening):** keep only what is used, keep the BPM measurement at START, and do not offer "Keep the pair below the target" in the window ("there is no moment to untick it; a judgement that wavers during the run is a nuisance").
- **Left in the window (9):** Accept at max downstream |dO| [mm] (live) (1 mm), Raise per try at most (x) (x10), Tries per actuator (3), BPM reading limit (2 mm), Margin to the limit (0.8), Probe shots (3), Corrector |setting| limit (5 A), Mover |position| limit (1000 um), Noise at START: shots. Renamed so that they say what they do (were Target max |dO|, Max raise (x), |dO|, Max attempts).
- **Taken out of the window (fixed in `_read_bounds_settings`):** Use response bounds (always on), Accept when (1 mm only), the S/N share and the S/N line (fixed at 3), Max raise (x), S/N, Keep the pair below the target (always on), the two jump checks, the no-beam checks (share of BPMs reading, shot-to-shot, retakes, median sigma at START, ICT), the sigma CSV, the noise at the end, First amplitudes from, Retry actuators skipped earlier. The controls of the earlier method (Auto-adjust factor, Target orbit excursion) and Initial amplitudes file are not shown either, and no file is used (not restored from a record).
- **`amplitude_bounds.BoundsSettings.jump_and_beam_checks`** (True by default, False from the window): turns off the jump checks, the no-beam checks (state, probe, ICT) and the median-sigma check at START together. The headless simulation (`tests/sim_bounded_sysid.py`) and earlier scripts keep the checks.
- **Tries used up:** when the last try could not be taken (e.g. above 2 mm on the probe), the complete pair that moved the most is put back from `rejected_pairs/` and kept (`accepted: below the target, kept`); it was skipped before.
- The run print says "no jump / no-beam checks".
- `tests/sim_gui_launcher.py`: `--criterion`, `--keep-at-limit`, `--snr-min`, `--reference`, `--ict` removed; `--selftest` adds no events unless `--auto-events` is given.
- **Checked:** 32 unit tests (new: checks turned off) and 19 window checks (new: fields not in the window, fixed values, keeping the largest pair when the tries run out) pass.
- **All actuators (simulation, 51 actuators / 72 planes, MQD4BFF y at -1.3 mm, no events):** all 72 planes accepted (41 at 1 mm, 31 kept below the target; QM15FF:y through the largest pair when the tries ran out). BBA with that R (S/N >= 3, 801 of 2028 elements), 10 iterations from movers offset 100 um rms: true orbit rms x / y 1638 / 5911 -> 18 / 65 um.
- **What the missing checks mean (simulation, `--auto-events`):** with the beam stopped and not brought back, the window does not stop; the probe reads above 2 mm, so the 6 planes after it were all skipped (no pair saved). A one-read beam dip at ZH8X '+' lowered the amplitude to 1/10, used up the tries and left a 0.11 mm pair.

## Noise shots 100 by default; the skipped actuators retaken by a button (2026-12-10 evening)
- **Instruction (2026-12-10 evening):** 100 shots as the default of "Noise at START: shots"; bring back the retake of skipped actuators, with an operation that is easy to follow.
- **Noise at START: shots:** default 1800 -> 100 (`BoundsSettings.noise_shots`, 32 s at 3.12 Hz); the launcher default 300 -> 100. On the 11/20 14:30-14:40 readings (1851 shots), the window's sigma (standard deviation without the readings beyond 10 robust widths) from 100 shots is, against the 10-minute one, median x 0.85, y 0.98 (10-90% of the windows: x 0.56-1.05, y 0.86-1.07); MQF5BFF x (0.45) and MQF13X y (0.19) come out small.
- **Button "Retake skipped actuators":** the bottom row of the panel lists the actuators skipped in the data folder ("Skipped in this folder: ...") next to the button. Pressing it shows the list; Yes starts as START on the same folder, with only the skipped actuators taken again. START alone does not retake them. The summary at the end says "press 'Retake skipped actuators'" when there are skips.
- **Amplitude of a retake:** with the 1 mm method a skipped actuator starts again as one not taken yet, from the initial amplitude (Initial hkick / vkick, Mover initial), with "Tries per actuator" tries. It used to go on from the amplitude where the tries ran out; after a beam stop that amplitude was lowered for nothing (ZV10X in the simulation: 0.073 -> 0.031 -> 0.0043 gauss*m). The S/N method (headless simulation) is unchanged.
- The check of the noise table when START is pressed again on a folder (10 shots spreading much more than the table stops the run) also works in the window without beam checks; its message now says the beam may be off or unstable (it pointed to the "Noise sigma" field that is no longer in the window).
- `tests/sim_gui_launcher.py --retake`: with `--folder` an earlier run's folder (with `_dO1mm`), the script presses the button and Yes.
- **Checked:** 32 unit tests and 22 window checks (default 100, the list, START does not retake, the button retakes only on Yes and once) pass. In a folder where a beam stop had left 6 planes skipped, the retake accepted all 6 in 31 s (5 at 1 mm; ZV10X kept at the limit at 0.54 mm); the 4 accepted actuators were not taken again.

## BPM limit on the reading itself or on the change (2026-12-10 evening)
- **Instruction (2026-12-10 evening):** the readings can be a few mm with nothing touched, so a 2 mm limit is hit easily, yet there is a limit; make it switchable between the reading itself and the change.
- **`BoundsSettings.limit_on`:** `reading` (default, as before): |reading| = |O0 +/- dO| <= limit, room limit - |O0|, a BPM beyond the limit before is left out. `change`: the change from the orbit before, |dO| (on the probe |reading - O0|) <= limit at every BPM, room = the limit. Used in `evaluate_pair`, `probe_check`, `start_amplitude` and the record.
- **Window:** "BPM reading limit" is now "BPM limit", with "BPM limit on" (reading itself |O0 +/- dO| / change |dO| from before) next to it; a record from before the switch is restored as reading itself. With `change` the orbit before is read again right before each actuator (probe shots). The monitor's bottom panel draws the orbit before +/- the limit as dashed lines for `change`. Reasons say "changed ... > 2" and "change limit at ...".
- `tests/sim_gui_launcher.py`: `--limit-on reading|change`, `--offset-mm` (MQD4BFF y before moving, default -1.3).
- **Checked:** 36 unit tests (new: an offset BPM can move with the change limit, the change limit still limits, the probe) and 23 window checks pass.
- **Simulation (all 72 planes, no events):** MQD4BFF y at -1.3 mm: reading 41 at 1 mm + 31 kept below (23 by MQD4BFF y), change 64 + 8 (all by the 1000 um mover limit); largest MQD4BFF y reading 1.98 / 2.90 mm; BBA 1638/5911 -> 18/65 um (reading) and 15/38 um (change). At -2.5 mm: reading 61 + 10 kept, change 63 + 8; MQD4BFF y read up to 3.81 mm with the reading limit (beyond 2 mm before, so left out of it) and 4.41 mm with the change limit; QF7FF y skipped in both (moved 1095 um in the model to make the offset, already beyond 1000 um).

## No sigma: stop with an error (2026-12-10 evening)
- **What happened:** START in the window on "ATF2 Extraction Line RFTrack" picked directly. That model has no jitter and no BPM resolution, so all 100 noise shots read the same; the noise table left 99 of 100 out as repeated readings and no BPM got a sigma; all 63 actuators were then skipped as "no downstream BPM with a noise value" within seconds. The user's reading: the simulation launcher (`tests/sim_gui_launcher.py`) was not used.
- **Instruction (2026-12-10 evening):** raise an error and stop.
- **`amplitude_bounds.require_sigma` / `NoNoiseError`:** raises when, in x or in y, none of the selected BPMs has a sigma (finite, > 0). The window calls it right after the noise table of START is ready (measured or from the folder). The error shows in the "SysID error" box and the run stops before any actuator is moved; the record ends with "error". With only some BPMs lacking a sigma the run goes on as before (they are left out of the S/N).
- On the machine, BPMs that repeat the same value during the noise measurement now stop the run too (every actuator used to be skipped).
- `tests/sim_gui_launcher.py`: the summary says "N of M judged" (it said "all M judged" whatever was judged).
- **Checked:** 37 unit tests pass. On a noise-free model (`--model-noise --jitter 0 --resolution 0`) START stops after 2 s with "no BPM noise in x: none of the 24 selected BPMs has a sigma ...", no decision and no DATA file; the usual simulation (8 actuators, 10 planes) accepts all 10.

## The retake question fits on the screen (2026-12-10 evening)
- **What happened:** in a folder with 63 skipped actuators, "Retake skipped actuators" listed one actuator per line; the box was taller than the screen, its buttons were off the screen and it could not be closed (the user).
- **Question:** at most 10 names ("... and 53 more"), one line per reason ("56 x skipped: ..."); the whole list is under "Show Details..." (a box that scrolls). Buttons "Retake" and "Cancel"; Cancel is the default and Esc is Cancel (nothing is taken). About 300 px high for 63 actuators.
- **Panel:** "Skipped in this folder: ..." names at most 10 too.
- **Other long boxes:** `show_message` puts the lines past 20 under "Show Details..."; used for the settings restored from a record and for Load actuators (loaded and not loaded names).
- **Checked:** 25 window checks (new: the 63-actuator question is 8 lines and about 300 px high and Esc does not retake; the panel text) and 37 unit tests pass.

## Readings in the monitor: a cross and a bar (2026-12-10 evening)
- **Why:** the user could not tell whether the tip or the middle of a triangle was the reading (matplotlib puts it at the middle of the triangle's height).
- The bottom panel (the readings themselves) draws the '+' state as a red cross (the crossing is the reading) and the '-' state as a green bar (its height is the reading). The grey line of the orbit before is unchanged.
- **Checked:** 25 window checks pass; the window picture of the usual simulation (all 10 planes accepted) shows the crosses and bars around the line of the orbit before.

## BBA launcher: Triangular on (2026-12-10 evening)
- `tests/sim_bba_gui_launcher.py --triangular` opens the window with "Force triangular matrix" ticked (default off).
- **Result** (the user's `SIM_ATF2_Ext_bounds_20261210_213429_dO1mm`, movers offset 100 um rms, 10 iterations, 3 runs each): true orbit rms x/y 668/3194 um -> 12-13/21-23 um with Triangular off and 12-13/20-22 um on. The 150 upstream elements Triangular zeroes were all below S/N 3 already, so R is the same with it on and off.

## Correctors in whole mA; sextupoles off during SysID and set back (2026-12-11)
- **Instruction (2026-12-11):** round to whole mA; switch the sextupoles off for SysID and set them back when it ends.
- **1 mA:** the ATF2 supplies read back in 1 mA steps and `InterfaceATF2_Ext.set_correctors` gives up when the readback is not within 0.1 mA in 1 s (3 tries). The proportional amplitudes of the 1 mm method are not whole mA, so those correctors were skipped as "setting not confirmed" (on 11/19 the 8 correctors with such amplitudes were not measured in the second round).
  - Correctors in A: the amplitude is rounded to whole mA right before a pair (at least 1 mA, rounded down at the limit, skipped as hardware limit when less than 1 mA of room); the settings written are whole mA.
  - When the interface still gives up, a readback within 1 mA in 10 s is accepted (as BBA, `4e2350c`). gauss*m (RF-Track) is not rounded.
- **Sextupoles:** the window already called `switch_off_sextupoles` / `reset_sextupoles`, but the values were kept in memory only, 1 s per magnet, and nothing stopped. On 11/19 the sextupoles were nominal up to 16:20 and 0 in every folder from 16:54 on and all of 11/20.
  - The combined worker reads them before the noise measurement, writes them to the record (`sextupoles`: before, source, off_at, restored_at), sets 0 and waits up to 60 s for every readback within 0.01 A; otherwise the run stops with an error before anything moves.
  - When the run ends (finished, STOP, error) the window sets the recorded values back and waits up to 60 s; if not reached it shows the values to set by hand.
  - All 0 at START: the values of an earlier run of the folder that switched them off without setting them back are used; otherwise they stay 0 (WARNING in the log). The old window (`SysID_GUI.py`) is unchanged.
- `tests/sim_gui_launcher.py --amps` (supplies as on the machine) and `--no-ma-rounding` (the behaviour before); `tests/sim_bba_gui_launcher.py --sextupoles-on`, and its selftest switches the sextupoles as the window does and prints the orbit before and after they are set back.
- **Checked:** 40 unit tests, 25 window checks; default 10 planes accepted with the sextupoles off and set back; `--amps` 10 accepted (7 roundings); `--amps --no-ma-rounding` 6 of 10 skipped as "setting not confirmed".

## Error bars of the readings plot (2026-12-11)
- The bar of dO = (O+ - O-) / 2 was sqrt(s+^2 + s-^2) / sqrt(number of BPMs): the length of `stdx` was used as the number of shots and the 1/2 was missing (both windows, since `3a494b6`).
- It is now sqrt(s+^2 / N+ + s-^2 / N-) / 2 with N the shots of each state (`amplitude_bounds.difference_error`, used by both windows). Only the plot uses it; S/N and R are unchanged.
- Checked: unit test against 4000 re-reads of a pair (within 5 %); on a sim folder (24 BPMs, 10 shots) the old bar was 1.29 x the new one and the new one is 0.91-1.00 x sigma / sqrt(2N); 25 window checks and the `--amps` selftest pass.

## An actuator whose setting gives no value is skipped and nothing is written (2026-12-11)
- When the interface could not read a corrector it returned NaN; SysID used it as the setting before the move and wrote `+nan -> +nan A` to the supply (shown in the model).
- The corrector current and the mover x / y / roll are read up to `SETTING_READS` = 3 times, 1 s apart; with no value the actuator is "skipped: setting not read" (`ab.SKIP_UNREAD`), nothing written, retakeable. Same in the old method.
- Sextupoles: a sextupole without a value at START stops the run before anything is switched; `sextupoles.set_and_wait` never writes NaN (also in the BBA window).
- The interface side (reads together and read again, NaN never written) is change 8 of machine-interfaces.
- **Checked (model, `--amps`, ZH1X and QD4BFF x / y):** first read NaN only: read again 1 s later, 3 of 3 accepted; every read NaN: 3 of 3 "skipped: setting not read", no NaN written (before the fix NaN was written to ZH1X); default 10 of 10 accepted; 42 unit tests, 25 window checks, BBA selftest pass.

## Sextupoles at 0 or with their supplies off no longer stop SysID (2026-12-11 evening)
- **Report and instruction (2026-12-11):** SysID stopped on the sextupoles on the machine (the panel showed file 0 and set 0); do not stop when they are at 0 or their supplies are off.
- **Why it stopped:** with every setpoint 0, a readback (I(A)) not within 0.01 A of 0 (a supply that is off, or no value) made it set 0 and wait 60 s, then stop; an unread setpoint also stopped it (added at noon).
- **Now (`sextupoles.switch_off` / `set_back`, BBA the same):** only the sextupoles whose setpoint is not 0 are set to 0; those at 0 or without a setpoint are not written or waited for (all 0: nothing written, nothing set back). Readbacks without a value are not waited for; a readback that does not reach 0 in 60 s is a warning and the run goes on. At the end only the switched ones are set back, waiting for their readbacks of START; not reached shows the values. A record of an earlier run that left them off is only a NOTE now (nothing written automatically, the 0 may be on purpose). NaN is never written.
- **Checked:** 66 unit tests (fake supplies: set 0, supply off, no value, not following); model with the sextupoles as on the machine on 12/11 (all setpoints 0, readbacks +0.31 / -0.04 A / none): nothing written, no wait, 2 of 2 accepted in 28 s (before: 60 s wait and a stop); model default: only the 10 SF/SD switched and set back, the 8 SK at 0 untouched, 10 of 10 accepted; BBA the same.
