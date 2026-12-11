"""Switch the FF sextupoles off for a measurement and set them back afterwards (2026-12-11).

Why not only the interface's switch_off_sextupoles / reset_sextupoles: they keep the values to set back in memory and
wait 1 s per magnet. On 11/19 the sextupoles were at their nominal currents up to 16:20 (SF6FF 15.794 A, SD4FF
29.014 A, ...) and 0 in every data folder from 16:54 on, also all of 11/20: a run switched them off and they were not
set back. Here
  - only the sextupoles whose setpoint is not 0 are switched off and set back at the end; the values are written to
    the record of the data folder before anything is switched;
  - a sextupole whose setpoint is already 0, or gives no value, is left as it is: not written, not waited for
    (2026-12-11, the user: the sextupoles are sometimes at 0 or their supplies off; the panel then shows set 0 and
    file 0 while the readback, I(A), need not read 0, and the run stopped after 60 s waiting for it);
  - the readback is waited for (within TOLERANCE, up to WAIT_S): to 0 when switching off, to the readback read at
    START when setting back (a supply that is off reads the same before and after). A readback that gives no value is
    not waited for. A readback that does not get there is a warning, not a stop;
  - a value that was not read (NaN) is never written.
"""
import time
from datetime import datetime

import numpy as np

TOLERANCE = 0.01  # |readback - expected| [A on ATF2; on 11/19 the readback equalled the setpoint to 1 mA]
WAIT_S = 60.0     # the sextupole supplies are large; the interface itself waits 1 s per magnet
POLL_S = 0.5


class SextupoleError(RuntimeError):
    """A sextupole value could not be written."""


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


def plan(now, names=None, tolerance=TOLERANCE):
    """Split the sextupoles read at START, now = {name: (setpoint, readback)}.

    Returns (switch, zero, unread):
      switch  {name: (setpoint, readback)}: setpoint away from 0: set to 0 now, set back at the end;
      zero    [names]: setpoint already 0 (whatever the readback): left as they are;
      unread  [names]: no setpoint read (NaN, or not returned at all): left as they are.
    """
    switch, zero, unread = {}, [], []
    for name in (list(names) if names is not None else list(now)):
        setpoint, readback = now.get(name, (np.nan, np.nan))
        if not np.isfinite(setpoint):
            unread.append(name)
        elif abs(setpoint) <= tolerance:
            zero.append(name)
        else:
            switch[name] = (float(setpoint), float(readback))
    return switch, zero, unread


def all_zero(values, tolerance=TOLERANCE):
    values = [float(v) for v in values]
    return bool(values) and all(abs(v) <= tolerance for v in values)


def text(values):
    """'SF6FF +15.79, ...' from {name: value}, or 'SF6FF +15.79/+15.79' (setpoint/readback) from pairs."""
    parts = []
    for name, value in values.items():
        if isinstance(value, (tuple, list)):
            parts.append(f"{name} {float(value[0]):+.4g}/{float(value[1]):+.4g}")
        else:
            parts.append(f"{name} {float(value):+.4g}")
    return ", ".join(parts)


def left_off_note(zero, earlier, tolerance=TOLERANCE):
    """A line when sextupoles that are 0 now were switched off by an earlier run of this folder and not set back
    (the record says so). Information only: nothing is written (they may be at 0 on purpose)."""
    earlier = earlier or {}
    before = earlier.get("before") or {}
    if earlier.get("restored_at") or not before:
        return ""
    back = {n: float(before[n]) for n in zero if n in before and abs(float(before[n])) > tolerance}
    if not back:
        return ""
    return (f"the record of this folder says an earlier run switched off {', '.join(back)} at {earlier.get('off_at')} "
            f"and did not set them back (then: {text(back)}). They are left at 0; set them by hand if they should be on")


def set_and_wait(interface, targets, *, expect=None, tolerance=TOLERANCE, wait_s=WAIT_S, poll_s=POLL_S,
                 sleep=time.sleep, clock=time.monotonic):
    """Write targets {name: setpoint} and wait until every readback is within tolerance of expect[name]
    (default: the setpoint). A name whose expected readback is not a number is not waited for.

    Returns (ok, {name: (setpoint, readback)}, seconds waited, {name: readback} of those still off).
    Raises SextupoleError, writing nothing, when a target is not a number."""
    names = list(targets)
    missing = [n for n in names if not np.isfinite(float(targets[n]))]
    if missing:  # a value that could not be read is never written
        raise SextupoleError(f"no value to set for {', '.join(missing)} (not read); nothing written")
    if not names:
        return True, {}, 0.0, {}
    expect = dict(targets) if expect is None else dict(expect)
    watched = [n for n in names if np.isfinite(float(expect.get(n, np.nan)))]
    interface.set_sextupoles(names, np.array([float(targets[n]) for n in names], dtype=float))
    t0 = clock()
    while True:
        now = read(interface, names)
        off = {n: now.get(n, (np.nan, np.nan))[1] for n in watched
               if not abs(now.get(n, (np.nan, np.nan))[1] - float(expect[n])) <= tolerance}
        if not off:
            return True, now, clock() - t0, {}
        if clock() - t0 >= wait_s:
            return False, now, clock() - t0, off
        sleep(poll_s)


def off_text(expect, off):
    return ", ".join(f"{n} expected {float(expect[n]):+.4g}, readback {float(v):+.4g}" for n, v in off.items())


def switch_off(interface, names, earlier=None, sleep=time.sleep, log=print, wait_s=WAIT_S, clock=time.monotonic):
    """START: read the sextupoles and set to 0 those whose setpoint is not 0. Never stops the run.

    Returns (switched, record): switched = {name: (setpoint, readback)} for set_back at the end ({} when nothing was
    switched); record = what to write to the run record."""
    now = read(interface, names)
    switch, zero, unread = plan(now, names)
    log(f"Sextupoles at START (setpoint/readback): {text(now) or 'none read'}")
    record = {"read_at_start": {n: list(v) for n, v in now.items()}, "before": {n: v[0] for n, v in switch.items()},
              "left_as_they_are": zero + unread, "off_at": None, "restored_at": None}
    if zero:
        log(f"  setpoint already 0 (left as they are; the readback is not checked): {', '.join(zero)}")
    if unread:
        log(f"  WARNING: no setpoint read for {', '.join(unread)}: left as they are")
    note = left_off_note(zero, earlier)
    if note:
        log(f"  NOTE: {note}")
        record["note"] = note
    if not switch:
        log("Sextupoles: none to switch off (every setpoint is 0 or was not read); nothing written, nothing to set "
            "back at the end")
        return {}, record
    record["off_at"] = datetime.now().isoformat(timespec="seconds")
    expect = {n: (0.0 if np.isfinite(readback) else np.nan) for n, (_s, readback) in switch.items()}
    ok, _reading, waited, off = set_and_wait(interface, {n: 0.0 for n in switch}, expect=expect, sleep=sleep,
                                             wait_s=wait_s, clock=clock)
    if ok:
        log(f"Sextupoles switched off: {', '.join(switch)} (readbacks within {TOLERANCE:g} of 0 after {waited:.1f} s); "
            f"set back when the run ends")
    else:
        log(f"WARNING: setpoints set to 0, but the readback did not come to 0 within {wait_s:g} s: "
            f"{off_text(expect, off)}. The run goes on (a supply that is off can read anything)")
        record["readback_not_at_0"] = {n: float(v) for n, v in off.items()}
    return dict(switch), record


def set_back(interface, switched, sleep=time.sleep, wait_s=WAIT_S, clock=time.monotonic):
    """End: the switched sextupoles back to their setpoints of START, waiting for the readbacks read at START.

    Returns (ok, seconds waited, problem text)."""
    if not switched:
        return True, 0.0, ""
    targets = {n: v[0] for n, v in switched.items()}
    expect = {n: v[1] for n, v in switched.items()}
    ok, _now, waited, off = set_and_wait(interface, targets, expect=expect, sleep=sleep, wait_s=wait_s, clock=clock)
    return ok, waited, ("" if ok else off_text(expect, off))
