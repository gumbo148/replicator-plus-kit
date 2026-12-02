"""One-time setup for the Replicator+ add-on kit (run by Setup.cmd).

Steps, each asked or explained before it happens:
  1. Printer address (saved to printer.json).
  2. An SSH key for this PC (~/.ssh/makerbot_rsa), made if missing.
  3. Root SSH access on the printer, using MakerBot's own method: the printer shows a
     prompt and nothing happens until someone presses OK on its screen.
  4. Copies the printer add-on to /home/mbmod (color-change pauses, live Z).
  5. Optionally: OrcaSlicer profiles, and the faster-corners printer setting.

Run it again any time, e.g. when the printer gets a new IP address. Every step can be
repeated safely.
"""
import json
import os
import shutil
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import send_to_printer as stp  # noqa: E402
import install_printer_mod  # noqa: E402

TESTED_FIRMWARE = (2, 6, 2)          # what the add-on was written and tested against
OVERRIDES = os.path.join(stp.ROOT, 'printer-overrides', 'printer_settings.json')
REMOTE_OVERRIDES = '/home/settings/printer_settings.json'


def say(text=''):
    print(text, flush=True)


def ask_yes(question, default):
    hint = '[Y/n]' if default else '[y/N]'
    while True:
        a = input('%s %s ' % (question, hint)).strip().lower()
        if not a:
            return default
        if a in ('y', 'yes'):
            return True
        if a in ('n', 'no'):
            return False


def step(n, title):
    say()
    say('== Step %d: %s ==' % (n, title))


def reachable(host, port=12309, timeout=5):
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def ssh_works(host):
    try:
        rc, out, err = stp.ssh(host, 'echo ok', timeout=30)
    except subprocess.TimeoutExpired:
        return False
    return rc == 0 and out.strip() == 'ok'


def check_tools():
    if sys.version_info < (3, 8):
        sys.exit('Python 3.8 or newer is needed (this is %s).' % sys.version.split()[0])
    missing = [t for t in ('ssh', 'ssh-keygen') if not shutil.which(t)]
    if missing:
        sys.exit('Not found: %s. On Windows 10/11 turn on "OpenSSH Client" in '
                 'Settings > System > Optional features, then run Setup again.' % ', '.join(missing))


def choose_host():
    current = stp.load_config().get('host') or ''
    say('The printer\'s IP address is shown on its screen in the network / Wi-Fi info,')
    say('or in your router\'s list of connected devices. The printer must be on the same')
    say('network as this PC (Wi-Fi or Ethernet).')
    while True:
        prompt = 'Printer IP address%s: ' % (' [%s]' % current if current else '')
        host = input(prompt).strip() or current
        if not host:
            continue
        say('Checking %s ...' % host)
        if reachable(host):
            return host
        say('No MakerBot printer answered at %s (port 12309). Check the address and that the '
            'printer is on and connected.' % host)


def ensure_key():
    key = stp.KEY
    if os.path.exists(key) and os.path.exists(key + '.pub'):
        say('Using the existing key %s' % key)
        return
    os.makedirs(os.path.dirname(key), exist_ok=True)
    # RSA: the printer's SSH server is from 2016 and doesn't know newer key types.
    rc = subprocess.call(['ssh-keygen', '-q', '-t', 'rsa', '-b', '3072', '-N', '',
                          '-C', 'replicator-plus-kit', '-f', key])
    if rc != 0 or not os.path.exists(key + '.pub'):
        sys.exit('Making the SSH key failed.')
    say('Made a new key: %s  (keep it private: it opens the printer as root)' % key)


def ensure_ssh(host):
    if ssh_works(host):
        say('SSH access already works.')
        return
    say('This PC needs root SSH access to the printer. The printer will show a prompt;')
    say('walk over and press OK on its screen. (This is MakerBot\'s own developer method.)')
    if not ask_yes('Ask the printer now?', True):
        sys.exit('Stopped. Nothing else was changed.')
    rc = subprocess.call([sys.executable, os.path.join(stp.ROOT, 'tools', 'enable_ssh.py'),
                          host, stp.KEY + '.pub'])
    if rc != 0:
        sys.exit('The printer did not grant access. Run Setup again to retry.')
    for _ in range(3):
        if ssh_works(host):
            say('SSH access works.')
            return
    sys.exit('The key was sent but logging in still fails. Restart the printer and run Setup again.')


def check_printer(host):
    info = stp.call(host, 'get_system_information')
    fw = info.get('firmware_version') or {}
    ver = (fw.get('major'), fw.get('minor'), fw.get('bugfix'))
    say('Printer: %s, type %s, firmware %s.%s.%s (build %s)' % (
        info.get('machine_name'), info.get('bot_type'), ver[0], ver[1], ver[2], fw.get('build')))
    problems = []
    if info.get('bot_type') != 'replicator_b':
        problems.append('this kit is for the Replicator+ (type replicator_b)')
    if ver != TESTED_FIRMWARE:
        problems.append('the add-on was tested on firmware %d.%d.%d' % TESTED_FIRMWARE)
    if problems:
        say('Warning: ' + '; '.join(problems) + '.')
        say('If the add-on doesn\'t fit this firmware, the printer simply starts its stock')
        say('software instead (see README), but live Z and color changes won\'t work.')
        if not ask_yes('Continue anyway?', False):
            sys.exit('Stopped.')
    return info


def install_overrides(host):
    data = open(OVERRIDES, 'rb').read().replace(b'\r\n', b'\n')
    json.loads(data)  # never upload a broken file
    rc, out, err = stp.ssh(host, '[ -f %s ] && cat %s || true' % (REMOTE_OVERRIDES, REMOTE_OVERRIDES))
    existing = out.encode()
    if existing.strip() == data.strip():
        say('Already installed.')
        return
    if existing.strip():
        stp.ssh(host, 'cp %s %s.before-kit' % (REMOTE_OVERRIDES, REMOTE_OVERRIDES))
        say('Saved the printer\'s existing file as %s.before-kit' % REMOTE_OVERRIDES)
    rc, out, err = stp.ssh(host, 'cat > %s && wc -c < %s' % (REMOTE_OVERRIDES, REMOTE_OVERRIDES), data)
    if rc or out.strip() != str(len(data)):
        raise RuntimeError('Copying the settings failed: %s' % err.strip())
    say('Installed. It takes effect after the printer is switched off and on.')


def main():
    say('Replicator+ add-on kit setup')
    say('Nothing on the printer is flashed or overwritten: the add-on lives in /home/mbmod and')
    say('a printer restart always comes back to the stock software.')
    check_tools()

    step(1, 'Printer address')
    host = choose_host()
    cfg = stp.load_config()
    stp.save_config(host=host, z_default=cfg.get('z_default', 0.0))
    stp.HOST = host
    say('Saved to printer.json.')

    step(2, 'SSH key for this PC')
    ensure_key()

    step(3, 'Printer access')
    ensure_ssh(host)
    check_printer(host)

    step(4, 'Printer add-on (color-change pauses, live Z)')
    try:
        status = install_printer_mod.install(host)
    except RuntimeError as e:
        sys.exit(str(e))
    if status == 'on':
        say('Installed. The add-on was already running an older copy; it reloads before the next')
        say('print is sent, or now with:  python tools\\send_to_printer.py --mod-on')
    else:
        say('Installed. It switches on by itself when you send a print from this PC (the printer')
        say('software restarts once, about a minute).')

    step(5, 'OrcaSlicer profiles')
    import install_orca_profiles as iop
    if not os.path.isdir(iop.USER):
        say('OrcaSlicer isn\'t set up on this PC yet. Install it, start it once, close it, then')
        say('double-click "Install OrcaSlicer profiles.cmd".')
    elif ask_yes('Install the Replicator+ profiles into OrcaSlicer now? (close OrcaSlicer first)', True):
        try:
            iop.main()
        except SystemExit as e:
            if e.code:
                say(str(e.code))
                say('Skipped. You can run "Install OrcaSlicer profiles.cmd" later.')

    step(6, 'Optional: faster corners')
    say('Raises the printer\'s corner speed from 25 to 35 mm/s and the filament acceleration')
    say('from 10 to 20 mm/s2 (about 8% faster prints in testing). Undo: delete')
    say('%s on the printer and restart it.' % REMOTE_OVERRIDES)
    if ask_yes('Install it?', False):
        try:
            install_overrides(host)
        except RuntimeError as e:
            say(str(e))

    say()
    say('All set. Next:')
    say('  - "Printer dashboard.cmd": live status, camera, send prints, pause/cancel, Z height.')
    say('  - "Send to printer.cmd": drag a .makerbot file onto it to print.')
    say('  - Read README.md, especially "First print" and "Safety".')


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit('\nStopped.')
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        sys.exit(str(e))
