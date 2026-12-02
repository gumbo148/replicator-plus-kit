"""
Color-change pause add-on for kaiten (MakerBot Replicator+), loaded by kaiten_mb.py.

A .makerbot file made by our patched mbotmake lists its color changes in meta.json
(read straight from the file, since kaiten's own metadata reader drops unknown fields):
    "color_change_pauses": [{"index": 1234, "label": "Filament 2"}, ...]
"index" is the toolpath command (0-based position in print.jsontoolpath) of a slow,
non-extruding 1.5 mm Z lift (6 s) that mbotmake puts at each color change. When the
printer starts executing that command, this add-on pauses the print and unloads the
filament, the same way the screen's Unload button does during a pause (kaiten's own
_do_filament(unload=True), which pauses first). You then load the next color from the
screen; when you confirm the new color is coming out, the print resumes by itself
AUTO_RESUME_AFTER_LOAD_S seconds later. The nozzle is kept hot for up to HOLD_HEAT_MIN
minutes of the color-change pause, so loading and resuming don't wait for it to reheat.

Nothing else in kaiten changes. Files without "color_change_pauses" print as usual.
"""
import functools
import json
import time
import logging
import zipfile

import kaiten.processes.printprocess as _pp

_log = logging.getLogger('kaiten.mbpause')
_PP = _pp.PrintProcess
_orig_initialize_file = _PP._initialize_file
_orig_update_progress = _PP._update_progress
_orig_resume = _PP.resume
_orig_stop_filament = _PP.stop_filament
_orig_do_filament = _PP._do_filament
_orig_suspended_generator = _PP._suspended_generator

CHECK_INTERVAL_S = 0.05   # the Z lift lasts ~6 s; kaiten's suspend needs ~2.5 s to stop
AUTO_UNLOAD = True        # False: only pause, like the Pause button
HOLD_HEAT_MIN = 30        # keep the nozzle hot this long during a color-change pause
AUTO_RESUME_AFTER_LOAD_S = 5   # resume this long after you confirm the new color (None: off)


# kaiten's machine manager keeps the heaters on during a pause only while the current
# process says overrides_heater_watchdog (it then resets libmachine's heater watchdog
# once a minute). kaiten sets it during an unload/load and clears it afterwards, which
# lets the heater switch itself off if the swap takes a while. While a color-change
# pause is active (and for at most HOLD_HEAT_MIN) this reports True.
def _ohw_get(self):
    until = self.__dict__.get('_mb_hold_heat_until', 0.0)
    if until and time.monotonic() < until:
        return True
    return self.__dict__.get('_mb_ohw', False)


def _ohw_set(self, value):
    self.__dict__['_mb_ohw'] = value


def _stop_heat_hold(self):
    if self.__dict__.get('_mb_hold_heat_until'):
        self.__dict__['_mb_hold_heat_until'] = 0.0
        _log.info("mbpause: color change done, heater hold off")


def _as_int(value):
    if isinstance(value, (tuple, list)):
        value = value[0]
    return int(getattr(value, 'value', value))


def _read_pauses(path):
    # kaiten's own metadata reader (tinything) keeps only a fixed set of fields,
    # so read meta.json from the .makerbot (a zip) ourselves.
    with zipfile.ZipFile(path) as z:
        meta = json.loads(z.read('meta.json').decode('utf-8'))
    return meta.get('color_change_pauses') or []


def _initialize_file(self):
    result = yield from _orig_initialize_file(self)
    pauses = []
    try:
        for p in _read_pauses(self.filepath):
            pauses.append((int(p['index']), str(p.get('label', ''))))
    except Exception:
        _log.error("mbpause: bad color_change_pauses in meta.json, ignoring", exc_info=True)
        pauses = []
    pauses.sort()
    self._mb_pauses = pauses
    self._mb_total = len(pauses)
    self._mb_last_check = 0.0
    if pauses:
        _log.info("mbpause: %d color change pause(s) at command indices %s",
                  len(pauses), [p[0] for p in pauses])
    return result


def _check_pause(self):
    pauses = getattr(self, '_mb_pauses', None)
    if not pauses:
        return
    if not getattr(self, '_iterating_print_generator', True):
        return   # a suspend / resume / filament generator is running
    if not getattr(self, '_began_toolpath', False):
        return
    if self.step != self._print_steps.printing:
        return
    now = time.monotonic()
    if now - self._mb_last_check < CHECK_INTERVAL_S:
        return
    self._mb_last_check = now
    index = _as_int(self._pymach.get_current_command_index())
    if index < pauses[0][0]:
        return
    target, label = pauses.pop(0)
    skipped = []
    while pauses and index >= pauses[0][0]:
        skipped.append(pauses.pop(0)[0])
    number = self._mb_total - len(pauses)
    _log.info("mbpause: color change %d of %d (%s): target index %d, executing %d%s",
              number, self._mb_total, label or 'next color', target, index,
              ", skipped late %s" % skipped if skipped else "")
    self._mb_current = {'number': number, 'total': self._mb_total, 'label': label}
    self.__dict__['_mb_color_change_active'] = True
    if HOLD_HEAT_MIN > 0:
        self.__dict__['_mb_hold_heat_until'] = time.monotonic() + HOLD_HEAT_MIN * 60
    if AUTO_UNLOAD and hasattr(self, '_do_filament'):
        # Same as the screen's Unload button (PrintProcess.unload_filament): pauses the
        # print first, heats if needed, unloads, then waits paused.
        self._set_tasklets(self._do_filament(unload=True, error_dict=None))
    else:
        # Same thing the Pause button does (PrintProcess.suspend).
        self._set_tasklets(self._suspend(None))


def _update_progress(self, progress):
    _orig_update_progress(self, progress)
    try:
        _check_pause(self)
    except Exception:
        _log.error("mbpause: check failed, disabling pauses for this print", exc_info=True)
        self._mb_pauses = []


# kaiten only lets the screen call methods tagged with process_method / available_during
# (attributes on the function), so the wrappers must keep them: functools.wraps.
@functools.wraps(_orig_resume)
def resume(self, *args, **kwargs):
    _stop_heat_hold(self)
    self.__dict__['_mb_resume_at'] = 0.0
    self.__dict__['_mb_color_change_active'] = False
    return _orig_resume(self, *args, **kwargs)


@functools.wraps(_orig_stop_filament)
def stop_filament(self, *args, **kwargs):
    # The screen's "filament is coming out" confirmation during a load. During a
    # color-change pause, resume by itself a few seconds later.
    # Only if the extruder's filament sensor saw filament during this load, so a
    # cancelled or failed load never resumes printing with nothing loaded.
    activity = getattr(self, '_current_activity', None)
    saw_filament = bool(getattr(activity, '_saw_filament', False))
    result = _orig_stop_filament(self, *args, **kwargs)
    if not saw_filament and self.__dict__.get('_mb_last_activity') == 'load':
        _log.info("mbpause: load stopped without filament seen, staying paused")
    if (AUTO_RESUME_AFTER_LOAD_S is not None and saw_filament
            and self.__dict__.get('_mb_color_change_active')
            and self.__dict__.get('_mb_last_activity') == 'load'):
        self.__dict__['_mb_resume_at'] = time.monotonic() + AUTO_RESUME_AFTER_LOAD_S
        _log.info("mbpause: new color loaded, resuming in %d s", AUTO_RESUME_AFTER_LOAD_S)
    return result


@functools.wraps(_orig_do_filament)
def _do_filament(self, unload=False, error_dict=None):
    self.__dict__['_mb_last_activity'] = 'unload' if unload else 'load'
    if not unload:
        self.__dict__['_mb_resume_at'] = 0.0
    return (yield from _orig_do_filament(self, unload=unload, error_dict=error_dict))


@functools.wraps(_orig_suspended_generator)
def _suspended_generator(self):
    # kaiten loops here while paused; this is where the delayed resume starts.
    for value in _orig_suspended_generator(self):
        at = self.__dict__.get('_mb_resume_at', 0.0)
        if at and time.monotonic() >= at and self.step == self._print_steps.suspended:
            self.__dict__['_mb_resume_at'] = 0.0
            _log.info("mbpause: resuming after color change")
            # resume() swaps in kaiten's resume tasklet. Keep yielding like before:
            # ending this generator here makes kaiten think the whole print finished.
            self.resume()
        yield value


_PP._initialize_file = _initialize_file
_PP._update_progress = _update_progress
_PP.resume = resume
_PP.stop_filament = stop_filament
_PP._do_filament = _do_filament
_PP._suspended_generator = _suspended_generator
for _name in ('resume', 'stop_filament'):
    _f = getattr(_PP, _name)
    if not getattr(_f, 'process_method', False):
        _log.error("mbpause: %s lost its process_method tag", _name)
_PP.overrides_heater_watchdog = property(_ohw_get, _ohw_set)
_log.info("mbpause: color change add-on loaded")
