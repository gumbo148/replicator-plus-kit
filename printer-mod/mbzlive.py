"""
Live Z adjust add-on for kaiten (MakerBot Replicator+), loaded by kaiten_mb.py.

Lets you move the nozzle closer to / farther from the build plate while a print runs
(like "baby-stepping" on other printers). Call it through kaiten's process_method:
    {"method": "process_method", "params": {"method": "mb_nudge_z", "params": {"delta": 0.05}}}
delta is in mm: positive = nozzle FARTHER from the plate (more gap, less squish),
negative = nozzle CLOSER to the plate (less gap, more squish).

How: kaiten feeds the toolpath to libmachine one command at a time between scheduler
ticks. Between two commands this shifts libmachine's move-buffer position (the planner's
idea of where the last queued move ends) by -delta on Z, which is what a G92 Z does:
the next queued move then carries the extra delta, and every later move keeps it.
Moves already queued are not changed, so the shift takes effect within a second or so.

A pause puts kaiten's planner back on the motor position. If that position doesn't
follow the shift (checked and logged at the first nudge), the shift is re-applied after
the pause, so the nozzle comes back to the adjusted height when the print resumes.

Only the current print is affected; the dashboard also saves the total as kaiten's
own z_adjusted_offset so later prints start at the same height.
"""
import ctypes
import logging

import kaiten.decorator
import kaiten.error
import kaiten.processes.printprocess as _pp
import mbcoreutils.machine_definitions

_log = logging.getLogger('kaiten.mbzlive')
_PP = _pp.PrintProcess
_orig_update_progress = _PP._update_progress
_orig_do_suspend = _PP._do_suspend

MAX_STEP_MM = 0.1     # biggest single nudge
MAX_TOTAL_MM = 1.0    # biggest total shift for one print, either way


def _state(self):
    st = self.__dict__.get('_mbz')
    if st is None:
        # total: applied shift (mm, + = farther). pending: requested, not yet applied.
        # coupled: None = unknown, True = motor position follows the planner shift,
        # False = it doesn't (then a pause needs the shift re-applied).
        st = self.__dict__['_mbz'] = {'total': 0.0, 'pending': 0.0, 'coupled': None}
    return st


def _set_mbp_now(self, position):
    """libmachine SetMoveBufferPosition without kaiten's generator loop. True when done."""
    pm = self._pymach
    n = mbcoreutils.machine_definitions.constants['axis_count']
    arr = (ctypes.c_float * n)(*position)
    return pm._libmachine.SetMoveBufferPosition(arr, pm._machine_driver) == kaiten.error.ok


def _apply_pending(self):
    st = _state(self)
    d = st['pending']
    if not d:
        return
    if not getattr(self, '_iterating_print_generator', True) or not getattr(self, '_began_toolpath', False):
        return
    if self.step != self._print_steps.printing:
        return
    pm = self._pymach
    before_axes = pm.get_axes_position()
    mbp = pm.get_move_buffer_position()
    old_z = mbp[2]
    mbp[2] = old_z - d          # planner thinks it's lower, so the next move adds +d
    if not _set_mbp_now(self, mbp):
        return                  # libmachine busy; try again next tick
    after_axes = pm.get_axes_position()
    st['pending'] = 0.0
    st['total'] = round(st['total'] + d, 4)
    jump = after_axes[2] - before_axes[2]
    if st['coupled'] is None:
        st['coupled'] = abs(jump + d) < abs(d) / 2
    _log.info("mbzlive: Z shift %+.3f mm (total %+.3f, + = farther); planner z %.4f -> %.4f, "
              "motor z %.4f -> %.4f, motor follows planner: %s",
              d, st['total'], old_z, mbp[2], before_axes[2], after_axes[2], st['coupled'])


def _update_progress(self, progress):
    _orig_update_progress(self, progress)
    try:
        _apply_pending(self)
    except Exception:
        _log.error("mbzlive: applying Z shift failed, live Z off for this print", exc_info=True)
        st = _state(self)
        st['pending'] = 0.0
        st['broken'] = True


def _do_suspend(self, error_dict=None, do_step_change=True):
    # Keep the generator protocol exactly: delegate, then fix up the saved position.
    result = yield from _orig_do_suspend(self, error_dict, do_step_change)
    st = _state(self)
    if st['total'] and st['coupled'] is False:
        # kaiten reset the planner to the motor position (no shift) and saved that as
        # the resume point. Put both back in the shifted frame: the nozzle returns to
        # the same physical spot and later moves keep the shift.
        pos = getattr(self, '_pre_suspend_position', None)
        if pos is not None:
            pos[2] -= st['total']
        mbp = self._pymach.get_move_buffer_position()
        mbp[2] -= st['total']
        yield from self._pymach.set_move_buffer_position(mbp)
        _log.info("mbzlive: re-applied Z shift %+.3f after pause", st['total'])
    return result


@kaiten.decorator.process_method(["printing", "suspended"])
def mb_nudge_z(self, delta):
    """Move the nozzle delta mm farther from (+) or closer to (-) the plate, now."""
    st = _state(self)
    if st.get('broken'):
        raise ValueError('live Z is off for this print after an error (see kaiten log)')
    delta = float(delta)
    if not 0 < abs(delta) <= MAX_STEP_MM:
        raise ValueError('step must be between 0 and %.2f mm' % MAX_STEP_MM)
    new_total = st['total'] + st['pending'] + delta
    if abs(new_total) > MAX_TOTAL_MM + 1e-9:
        raise ValueError('total live shift is limited to %.1f mm' % MAX_TOTAL_MM)
    if self.step == self._print_steps.suspended:
        # Paused: the planner is idle, shift it right away. The resume move goes back
        # to the saved point in the shifted frame, i.e. at the new height.
        pm = self._pymach
        before_axes = pm.get_axes_position()
        mbp = pm.get_move_buffer_position()
        mbp[2] -= delta
        if not _set_mbp_now(self, mbp):
            raise ValueError('printer busy, try again')
        after_axes = pm.get_axes_position()
        st['total'] = round(st['total'] + delta, 4)
        if st['coupled'] is None:
            # The motors are still here, so this measurement is clean.
            st['coupled'] = abs((after_axes[2] - before_axes[2]) + delta) < abs(delta) / 2
        _log.info("mbzlive: Z shift %+.3f while paused (total %+.3f), motor z %.4f -> %.4f, "
                  "motor follows planner: %s", delta, st['total'], before_axes[2], after_axes[2],
                  st['coupled'])
    else:
        st['pending'] = round(st['pending'] + delta, 4)
        _log.info("mbzlive: Z shift %+.3f requested", delta)


_PP._update_progress = _update_progress
_PP._do_suspend = _do_suspend
_PP.mb_nudge_z = mb_nudge_z
_log.info("mbzlive: live Z add-on loaded")
