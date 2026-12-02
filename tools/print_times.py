"""List real print times from the Replicator+'s own log (over SSH).

For each finished print it shows the toolpath time: from when the printer
starts executing moves to when it finishes them. Heating, homing and waiting
for you to clear the plate are left out, so prints can be compared fairly.

Usage:  python print_times.py [--host IP] [--last N]
"""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from send_to_printer import HOST, ssh  # noqa: E402

LOGS = '/home/logs/kaiten/kaiten.log.2 /home/logs/kaiten/kaiten.log.1 /home/logs/kaiten/kaiten.log'
TS = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)')


def parse(text):
    prints, cur, ts = [], None, None
    for line in text.splitlines():
        m = TS.match(line)
        if m:
            ts = datetime.datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')
            continue
        if 'Beginning print of' in line:
            name = line.split('Beginning print of', 1)[1].split(' from ')[0].strip()
            cur = {'name': os.path.basename(name), 'jams': 0, 'jt': None, 'end': None}
        elif cur is None:
            continue
        elif 'Beginning JT parse' in line:
            cur['jt'] = ts
        elif 'Updating tool usage stats' in line and cur['end'] is None:
            cur['end'] = ts
        elif 'Allowed jam' in line:
            cur['jams'] += 1
        elif line.startswith('Process Finished'):
            cur['cancelled'] = "'cancelled': True" in line
            prints.append(cur)
            cur = None
    return prints


def main():
    argv = sys.argv[1:]
    host, last = HOST, 15
    if '--host' in argv:
        host = argv[argv.index('--host') + 1]
    if '--last' in argv:
        last = int(argv[argv.index('--last') + 1])
    rc, out, err = ssh(host, 'cat %s 2>/dev/null' % LOGS, timeout=300)
    if not out:
        sys.exit('Could not read the printer log. %s' % err.strip())
    rows = parse(out)[-last:]
    print('%-40s %10s  %s' % ('file', 'toolpath', 'notes'))
    for p in rows:
        if p.get('cancelled'):
            t, note = '-', 'cancelled'
        elif p['jt'] and p['end']:
            t, note = '%.1f min' % ((p['end'] - p['jt']).total_seconds() / 60), ''
        else:
            t, note = '?', 'incomplete log'
        if p['jams']:
            note = (note + ', ' if note else '') + '%d jam pause%s' % (p['jams'], 's' if p['jams'] > 1 else '')
        print('%-40s %10s  %s' % (p['name'][:40], t, note))


if __name__ == '__main__':
    main()
