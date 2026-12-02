"""Copy the printer add-on (printer-mod/: color-change pauses, live Z adjust) to the printer's writable storage.

Installs to /home/mbmod on the printer. It does not switch it on; prints sent from this
PC do that by themselves (or use send_to_printer.py --mod-on). The read-only system
files are never touched, and a reboot always starts the stock software.

Usage:  python tools/install_printer_mod.py [--host IP]
        python tools/install_printer_mod.py --uninstall [--host IP]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import send_to_printer as stp  # noqa: E402

FILES = ['mbpause.py', 'mbzlive.py', 'kaiten_mb.py', 'mbmod.sh']
SRC = os.path.join(stp.ROOT, 'printer-mod')


def install(host, log=print):
    rc, out, err = stp.ssh(host, 'mkdir -p /home/mbmod')
    if rc:
        raise RuntimeError('Could not reach the printer: %s' % err.strip())
    for name in FILES:
        data = open(os.path.join(SRC, name), 'rb').read().replace(b'\r\n', b'\n')
        rc, out, err = stp.ssh(host, 'cat > /home/mbmod/%s && wc -c < /home/mbmod/%s' % (name, name), data)
        if rc or out.strip() != str(len(data)):
            raise RuntimeError('Copying %s failed: %s' % (name, err.strip()))
        log('  copied %s' % name)
    rc, out, err = stp.ssh(host, 'chmod +x /home/mbmod/mbmod.sh && cd /home/mbmod && '
                                 'python -m py_compile mbpause.py mbzlive.py kaiten_mb.py && echo ok')
    if out.strip() != 'ok':
        raise RuntimeError('Check failed on the printer: %s' % err.strip())
    return stp.mod_status(host)


def uninstall(host, log=print):
    """Back to stock software and remove /home/mbmod. Only the add-on's own folder is removed."""
    status = stp.mod_status(host)
    if status == 'on':
        info = stp.call(host, 'get_system_information')
        if info.get('current_process'):
            raise RuntimeError('The printer is busy. Try again when it is idle. ' + stp.describe(info))
        stp.set_mod(host, 'off', log)
    if status != 'missing':
        rc, out, err = stp.ssh(host, 'rm -rf /home/mbmod && echo ok')
        if out.strip() != 'ok':
            raise RuntimeError('Removing /home/mbmod failed: %s' % err.strip())
    log('Printer add-on removed; the printer runs its stock software.')


def main():
    host = stp.HOST
    if '--host' in sys.argv:
        host = sys.argv[sys.argv.index('--host') + 1]
    try:
        if '--uninstall' in sys.argv:
            uninstall(host)
            return
        status = install(host)
    except RuntimeError as e:
        sys.exit(str(e))
    print('Installed. Add-on is currently:', status)
    if status == 'on':
        print('It was already on. Run  python tools/send_to_printer.py --mod-on  to load the new copy.')


if __name__ == '__main__':
    main()
