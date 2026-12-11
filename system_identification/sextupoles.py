"""Switch the FF sextupoles off for a measurement and set them back afterwards (2026-12-11).

Why not only the interface's switch_off_sextupoles / reset_sextupoles: they keep the values to set back in memory and
wait 1 s per magnet without stopping. On 11/19 the sextupoles were at their nominal currents up to 16:20 (SF6FF
15.794 A, SD4FF 29.014 A, ...) and 0 in every data folder from 16:54 on, also all of 11/20: a run switched them off
and they were not set back. Here
  - the values to set back are written to the record of the data folder before anything is switched;
  - when every sextupole reads 0 at START and the record of the folder says an earlier run switched them off and did
    not set them back, the recorded values are the ones set back (the 0 read now is not taken as "before");
  - the readback is waited for (all within TOLERANCE, up to WAIT_S), and the caller stops when it is not reached.
"""
import time

import numpy as np

TOLERANCE = 0.01  # |readback - target| [A on ATF2; on 11/19 the readback equalled the setpoint to 1 mA]
WAIT_S = 60.0     # the sextupole supplies are large; the interface itself waits 1 s per magnet
POLL_S = 0.5


class SextupoleError(RuntimeError):
    """The sextupoles did not reach the requested currents."""


def names_of(interface):
    """Sextupoles this interface can read and set ([] if none)."""
    names = getattr(interface, "sextupoles", None)
    if names is None or not hasattr(interface, "get_sextupoles") or not hasattr(interface, "set_sextupoles"):
        return []
    return [str(n) for n in list(names)]


def read(interface, names):
    """{name: (setpoint, readback)} of the sextupoles in names."""
    values = interface.get_sextupoles(list(names))
    order = {str(n): i for i, n in enumerate(values["names"])}
    bdes = np.asarray(values["bdes"], dtype=float).ravel()
    bact = np.asarray(values.get("bact", values["bdes"]), dtype=float).ravel()
    return {n: (float(bdes[order[n]]), float(bact[order[n]])) for n in names if n in order}


def unread(values):
    """Names whose value is not a number: the PV gave no value (2026-12-11). Such a value is never written."""
    return [str(n) for n, v in values.items() if not np.isfinite(float(v))]


def all_zero(values, tolerance=TOLERANCE):
    values = [float(v) for v in values]
    return bool(values) and all(abs(v) <= tolerance for v in values)


def text(values):
    return ", ".join(f"{name} {float(value):+.4g}" for name, value in values.items())


def values_to_restore(setpoints, earlier, tolerance=TOLERANCE):
    """The values to set back at the end: the setpoints read now, or, when they are all 0 and the record of the
    folder says an earlier run switched the sextupoles off without setting them back, the values recorded then.

    setpoints: {name: setpoint now}; earlier: the "sextupoles" block of the folder record (or None).
    Returns (values, where they come from)."""
    before = (earlier or {}).get("before") or {}
    if (before and not (earlier or {}).get("restored_at") and all_zero(setpoints.values(), tolerance)
            and not all_zero(before.values(), tolerance)):
        return ({n: float(before.get(n, setpoints[n])) for n in setpoints},
                f"the record of this folder (switched off at {earlier.get('off_at')} and not set back)")
    return dict(setpoints), "read at START"


def set_and_wait(interface, targets, *, tolerance=TOLERANCE, wait_s=WAIT_S, poll_s=POLL_S, sleep=time.sleep,
                 clock=time.monotonic):
    """Write targets {name: value} and wait until every readback is within tolerance.

    Returns (ok, {name: (setpoint, readback)}, seconds waited, {name: readback} of those still off)."""
    names = list(targets)
    missing = unread(targets)
    if missing:  # 2026-12-11: a value that could not be read is never written
        raise SextupoleError(f"no value to set for {', '.join(missing)} (not read); nothing written")
    interface.set_sextupoles(names, np.array([float(targets[n]) for n in names], dtype=float))
    t0 = clock()
    while True:
        now = read(interface, names)
        off = {n: now.get(n, (np.nan, np.nan))[1] for n in names
               if not abs(now.get(n, (np.nan, np.nan))[1] - float(targets[n])) <= tolerance}
        if not off:
            return True, now, clock() - t0, {}
        if clock() - t0 >= wait_s:
            return False, now, clock() - t0, off
        sleep(poll_s)


def off_text(targets, off):
    return ", ".join(f"{n} target {float(targets[n]):+.4g}, readback {float(v):+.4g}" for n, v in off.items())
