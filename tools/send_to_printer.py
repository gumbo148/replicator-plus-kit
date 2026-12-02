"""Send a .makerbot file to the Replicator+ over the network and start it.

Uses the root SSH access set up earlier. It copies the file to the printer and
starts it through kaiten's local control socket, the same way the printer's
own screen does. Stock printers ask for "clear the build plate"
confirmation on its screen first (kaiten's clear_build_plate setting), so with the
prompt on, nothing moves until someone at the printer presses OK.

Usage:
  python send_to_printer.py "path\\to\\file.makerbot"     upload and start
  python send_to_printer.py --upload-only "file.makerbot" upload only (no print)
  python send_to_printer.py --status                       show what the printer is doing
  python send_to_printer.py --cancel                       cancel the current print
  python send_to_printer.py --mod-on | --mod-off | --mod-status
                           switch the color-change add-on (printer-mod/) on or off.
                           Files with color changes switch it on by themselves.

Options:
  --host IP    printer address (default: "host" in printer.json, written by Setup)
"""
import io
import json
import os
import re
import shlex
import subprocess
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, 'printer.json')


def load_config():
    """printer.json next to this folder: {"host": "<printer IP>", "z_default": 0.0}."""
    try:
        with open(CONFIG, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(**changes):
    cfg = load_config()
    cfg.update(changes)
    with open(CONFIG, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=2)
        f.write('\n')


HOST = load_config().get('host') or ''
KEY = os.path.join(os.path.expanduser('~'), '.ssh', 'makerbot_rsa')
KNOWN_HOSTS = os.path.join(os.path.expanduser('~'), '.ssh', 'known_hosts_makerbot')
HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kaiten_call.py')
PRINT_DIR = '/home/current_thing'


def need_host(host):
    if not host:
        raise RuntimeError('No printer address set. Run Setup.cmd first, or pass --host IP.')
    return host


def ssh_options():
    """Options for the printer's old SSH server. The printer's host key is remembered the
    first time (in its own known_hosts file) and checked after that."""
    return ['-i', KEY, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15',
            '-o', 'UserKnownHostsFile=' + KNOWN_HOSTS,
            '-o', 'StrictHostKeyChecking=accept-new',
            '-o', 'PubkeyAcceptedAlgorithms=+ssh-rsa',
            '-o', 'HostKeyAlgorithms=+ssh-rsa',
            '-o', 'LogLevel=ERROR']


def ssh(host, command, stdin_bytes=None, timeout=300):
    args = ['ssh'] + ssh_options() + ['root@' + need_host(host), command]
    p = subprocess.run(args, input=stdin_bytes, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=timeout)
    return p.returncode, p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace')


def call(host, method, params=None):
    """One JSON-RPC call to kaiten on the printer. Returns the result or raises."""
    cmd = 'python - %s %s' % (shlex.quote(method), shlex.quote(json.dumps(params or {})))
    with open(HELPER, 'rb') as f:
        rc, out, err = ssh(host, cmd, f.read(), timeout=60)
    try:
        reply = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError('No answer from the printer. %s' % err.strip())
    if 'error' in reply:
        raise RuntimeError('Printer refused %s: %s' % (method, reply['error'].get('message', reply['error'])))
    return reply.get('result')


def check_file(path):
    if not path.lower().endswith('.makerbot'):
        sys.exit('That is not a .makerbot file: %s' % path)
    try:
        names = zipfile.ZipFile(path).namelist()
    except (zipfile.BadZipFile, OSError) as e:
        sys.exit('Could not read %s: %s' % (path, e))
    if 'print.jsontoolpath' not in names or 'meta.json' not in names:
        sys.exit('%s does not look like a printable .makerbot file.' % path)


def _meta(data):
    try:
        return json.loads(zipfile.ZipFile(io.BytesIO(data)).read('meta.json'))
    except (zipfile.BadZipFile, KeyError, ValueError):
        return {}


def color_changes(data):
    """Number of color-change pauses listed in a .makerbot file's meta.json (bytes in)."""
    return len(_meta(data).get('color_change_pauses') or [])


def color_plan(data):
    """Plain-English swap plan, e.g. 'Load Filament 2 first. Then: Filament 1.'"""
    meta = _meta(data)
    pauses = meta.get('color_change_pauses') or []
    if not pauses:
        return ''
    order = ', '.join(p.get('label') or 'next color' for p in pauses)
    return 'Load Filament %s before starting. Swaps, in order: %s.' % (meta.get('start_filament') or 1, order)


MOD = '/home/mbmod/mbmod.sh'


def mod_status(host):
    """'on', 'off', or 'missing' for the color-change add-on (printer-mod/)."""
    rc, out, err = ssh(host, '[ -x %s ] && %s status || echo missing' % (MOD, MOD), timeout=30)
    return out.strip() or 'missing'


def set_mod(host, mode, log=print):
    """Restart the printer software with the add-on 'on' or stock 'off'. Takes about a minute.
    The printer must be idle."""
    log('Restarting the printer software %s the color-change add-on (about a minute)...'
        % ('with' if mode == 'on' else 'without'))
    rc, out, err = ssh(host, '(nohup %s %s >/dev/null 2>&1 &); i=0; '
                       'while [ $i -lt 300 ]; do sleep 3; i=$((i+3)); '
                       'grep -qE "^DONE|^FAILED" /tmp/mbmod.log 2>/dev/null && break; done; '
                       'tail -1 /tmp/mbmod.log' % (MOD, mode), timeout=360)
    if not out.strip().startswith('DONE'):
        raise RuntimeError('Switching the add-on %s failed: %s %s' % (mode, out.strip(), err.strip()))
    # kaiten takes a few more seconds before it accepts prints
    for _ in range(20):
        try:
            call(host, 'get_system_information')
            break
        except RuntimeError:
            time.sleep(3)
    log('Printer software restarted (add-on %s).' % mode)


def ensure_mod_for(host, data, log=print):
    """Make sure the printer add-on is running before a print: color changes need it, and
    it also gives live Z adjustment (dashboard) on every print. Returns the color-change count."""
    n = color_changes(data)
    status = mod_status(host)
    if status == 'missing':
        if n:
            raise RuntimeError('This file has %d color change(s), but the printer add-on is not '
                               'installed on the printer. Run: python tools/install_printer_mod.py' % n)
        return n
    if status != 'on':
        set_mod(host, 'on', log)
    return n


def describe(info):
    proc = info.get('current_process')
    tool = (info.get('toolheads') or {}).get('extruder', [{}])[0]
    temp = 'extruder %s / %s C' % (tool.get('current_temperature'), tool.get('target_temperature'))
    if not proc:
        return 'Idle (%s).' % temp
    name = proc.get('name', '?')
    step = proc.get('step', '?')
    pct = proc.get('progress')
    fname = proc.get('filename') or ''
    s = '%s: %s' % (name, step)
    if fname:
        s += ', file %s' % os.path.basename(fname)
    if pct is not None:
        s += ', %s%%' % pct
    if proc.get('elapsed_time') is not None:
        s += ', %.1f min elapsed' % (proc['elapsed_time'] / 60)
    return s + ' (%s).' % temp


def main():
    argv = sys.argv[1:]
    host = HOST
    if '--host' in argv:
        i = argv.index('--host')
        host = argv[i + 1]
        del argv[i:i + 2]
    flags = {a for a in argv if a.startswith('--')}
    files = [a for a in argv if not a.startswith('--')]

    if '--status' in flags:
        print(describe(call(host, 'get_system_information')))
        return
    if '--cancel' in flags:
        call(host, 'cancel')
        print('Cancel sent.')
        return
    if '--mod-status' in flags:
        print('Color-change add-on:', mod_status(host))
        return
    if '--mod-on' in flags or '--mod-off' in flags:
        info = call(host, 'get_system_information')
        if info.get('current_process'):
            sys.exit('The printer is busy, so the software was not restarted. ' + describe(info))
        set_mod(host, 'on' if '--mod-on' in flags else 'off')
        return
    if len(files) != 1:
        print(__doc__)
        sys.exit(2)

    path = files[0]
    check_file(path)
    info = call(host, 'get_system_information')
    if info.get('current_process'):
        sys.exit('The printer is busy, so nothing was sent. ' + describe(info))

    # Keep the name simple: kaiten shows it on screen and the shell sees it.
    name = re.sub(r'[^A-Za-z0-9._ -]', '_', os.path.basename(path))
    remote = PRINT_DIR + '/' + name
    data = open(path, 'rb').read()
    size = '%.1f MB' % (len(data) / 1e6) if len(data) >= 1e5 else '%d KB' % max(1, len(data) // 1000)
    print('Uploading %s (%s) to %s...' % (name, size, host))
    rc, out, err = ssh(host, 'mkdir -p %s && cat > %s && wc -c < %s' % (
        PRINT_DIR, shlex.quote(remote), shlex.quote(remote)), data)
    if rc != 0 or out.strip() != str(len(data)):
        sys.exit('Upload failed (%s). %s' % (out.strip(), err.strip()))
    print('Uploaded.')
    if '--upload-only' in flags:
        print('Not starting it (--upload-only). It is at %s on the printer.' % remote)
        return

    n = ensure_mod_for(host, data)
    # No ensure_build_plate_clear: when given, it overrides the printer's own
    # clear_build_plate setting (off here), so the printer decides whether to ask.
    call(host, 'print', {'filepath': name})
    print('Print started. If the printer asks, confirm the build plate is clear on its screen.')
    if n:
        print(color_plan(data))
        print('At each pause the printer unloads by itself: pull the old filament out, choose Load on the screen, feed in the next color, and confirm when it comes out clean. It resumes by itself.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        sys.exit(str(e))
