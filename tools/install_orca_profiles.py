"""Install the Replicator+ profiles (orca-profile/) into OrcaSlicer as normal user presets.

Why: OrcaSlicer 2.5 keeps an imported .orca_printer bundle as a separate "local bundle"
and renames its printer inside it (e.g. "_local/<id>/MakerBot Replicator+"). The
bundle's print and filament presets are tied to the plain name "MakerBot Replicator+",
so they don't show up. User presets (the kind OrcaSlicer saves itself) don't have
that problem.

Close OrcaSlicer first. Existing presets with the same names are backed up to
orca-profile-backup/<date-time>/ before being replaced.

Usage:  python tools/install_orca_profiles.py
"""
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'orca-profile')
USER = os.path.join(os.environ['APPDATA'], 'OrcaSlicer', 'user', 'default')

# setting_id of the OrcaSlicer system presets these inherit from (from Custom.opc, v2.5.2).
BASE_IDS = {'MyMarlin 0.4 nozzle': '80333z8YjBojDweT',
            '0.20mm Standard @MyMarlin': 'gkXHi7QQxtxIy9V9'}
# OrcaSlicer 2.5 names the generic PLA it ships "Generic PLA @System".
RENAMED_PARENTS = {'My Generic PLA': 'Generic PLA @System'}
# Presets that were renamed; the old copy is backed up and removed so it doesn't linger in OrcaSlicer.
RETIRED = {'process': ['Replicator+ 0.36mm Ultra Fast']}


def _q(path):
    return '"%s"' % path if ' ' in path else path


def post_process_command():
    """OrcaSlicer runs this after every G-code export: this Python + this folder's mbotmake.
    The profiles in orca-profile/ hold the path of the PC they were made on, so it's
    rewritten for wherever this folder is now."""
    py = sys.executable
    if os.path.basename(py).lower() == 'pythonw.exe':
        py = os.path.join(os.path.dirname(py), 'python.exe')
    return '%s %s -orca -RepPlus -SmartExtPlus' % (_q(py), _q(os.path.join(ROOT, 'mbotmake', 'mbotmake')))


def orca_running():
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq orca-slicer.exe'],
                         capture_output=True, text=True).stdout
    return 'orca-slicer.exe' in out.lower()


def main():
    if orca_running():
        sys.exit('OrcaSlicer is open. Save your project, close OrcaSlicer, then run this again.')
    if not os.path.isdir(USER):
        sys.exit('OrcaSlicer user folder not found: %s. '
                 'Start OrcaSlicer once (finish its setup wizard), close it, then run this again.' % USER)
    backup = os.path.join(ROOT, 'orca-profile-backup', time.strftime('%Y-%m-%d_%H%M%S'))
    for src_kind, dst_kind in (('printer', 'machine'), ('process', 'process'), ('filament', 'filament')):
        os.makedirs(os.path.join(USER, dst_kind), exist_ok=True)
        for fn in sorted(os.listdir(os.path.join(SRC, src_kind))):
            if not fn.endswith('.json'):
                continue
            d = json.load(open(os.path.join(SRC, src_kind, fn), encoding='utf-8'))
            d['from'] = 'User'
            d['inherits'] = RENAMED_PARENTS.get(d.get('inherits'), d.get('inherits'))
            if 'post_process' in d:
                d['post_process'] = [post_process_command()]
            dst = os.path.join(USER, dst_kind, fn)
            info = dst[:-5] + '.info'
            for f in (dst, info):
                if os.path.exists(f):
                    os.makedirs(os.path.join(backup, dst_kind), exist_ok=True)
                    shutil.copy2(f, os.path.join(backup, dst_kind, os.path.basename(f)))
            with open(dst, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(d, f, indent=4)
                f.write('\n')
            with open(info, 'w', encoding='utf-8', newline='\n') as f:
                f.write('sync_info = \nuser_id = \nsetting_id = \nbase_id = %s\nupdated_time = 0\n'
                        % BASE_IDS.get(d.get('inherits'), ''))
            print('installed %s/%s' % (dst_kind, fn))
    for dst_kind, names in RETIRED.items():
        for name in names:
            for ext in ('.json', '.info'):
                f = os.path.join(USER, dst_kind, name + ext)
                if os.path.exists(f):
                    os.makedirs(os.path.join(backup, dst_kind), exist_ok=True)
                    shutil.move(f, os.path.join(backup, dst_kind, name + ext))
                    print('removed old preset %s/%s' % (dst_kind, name + ext))
    if os.path.isdir(backup):
        print('Previous versions backed up to', backup)
    print('Post-processing (makes the .makerbot file):', post_process_command())
    print('Done. Start OrcaSlicer and pick printer "MakerBot Replicator+" (the one without a bundle tag).')


if __name__ == '__main__':
    main()
