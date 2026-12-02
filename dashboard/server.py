"""Replicator+ web dashboard (runs on your PC).

Keeps one SSH connection to the printer open, running tools/kaiten_bridge.py
there, and talks to kaiten (the printer's control program) through it.
Serves a page at http://localhost:8765 with live status, camera, upload &
print, pause / resume / cancel, and recent print times.

Usage:  python dashboard/server.py [--host PRINTER_IP] [--port 8765] [--lan]

--lan lets other devices on your network open the dashboard. Anyone on your
network could then control the printer, so only use it on a network you trust.
"""
import http.server
import json
import os
import re
import secrets
import shlex
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), 'tools')
sys.path.insert(0, TOOLS)
import send_to_printer as stp  # noqa: E402
import print_times  # noqa: E402

BRIDGE_SRC = os.path.join(TOOLS, 'kaiten_bridge.py')
REMOTE_BRIDGE = '/tmp/kaiten_bridge.py'
TOKEN = secrets.token_urlsafe(24)   # required on every action, blocks cross-site requests
Z_LIMIT = 1.0     # mm either way; the firmware allows 4, but 1 is plenty for first-layer tuning
# The "Back to" button's value: printer.json "z_default" (0 = as the printer calibrated).
Z_DEFAULT = float(stp.load_config().get('z_default', 0.0))
Z_LIVE_STEP = 0.1 # biggest single change while printing (same limit as printer-mod/mbzlive.py)


class Printer:
    """One persistent JSON-RPC link to kaiten through the SSH bridge."""

    def __init__(self, host):
        self.host = host
        self.lock = threading.Lock()
        self.proc = None
        self.connected = False
        self.last_error = ''
        self.info = None              # latest system info dict from kaiten
        self.info_time = 0.0
        self.frame = None             # latest JPEG bytes
        self.frame_time = 0.0
        self.frame_requested = 0.0
        self.temps = []               # [(t, current, target)] for the chart
        self._next_id = 100
        self._pending = {}            # id -> [event, reply]
        threading.Thread(target=self._run, daemon=True).start()

    # ---- connection -------------------------------------------------------
    def _ssh_args(self, command):
        return (['ssh'] + stp.ssh_options() +
                ['-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3',
                 'root@' + self.host, command])

    def _run(self):
        delay = 2
        while True:
            try:
                rc, _, err = stp.ssh(self.host, 'cat > %s' % REMOTE_BRIDGE,
                                     open(BRIDGE_SRC, 'rb').read(), timeout=60)
                if rc != 0:
                    raise RuntimeError(err.strip() or 'could not reach the printer')
                flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
                self.proc = subprocess.Popen(
                    self._ssh_args('python %s' % REMOTE_BRIDGE), stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
                    creationflags=flags)
                self.connected = True
                self.last_error = ''
                delay = 2
                self.send('get_system_information', {}, wait=False)
                self._read_loop()
            except Exception as e:  # noqa: BLE001 - keep the link alive whatever happens
                self.last_error = str(e)
            finally:
                self.connected = False
                if self.proc:
                    try:
                        self.proc.kill()
                    except OSError:
                        pass
                with self.lock:
                    for ev in self._pending.values():
                        ev[1] = {'error': {'message': 'connection to printer lost'}}
                        ev[0].set()
                    self._pending.clear()
            time.sleep(delay)
            delay = min(delay * 2, 30)

    def _read_loop(self):
        buf = b''
        raw_needed = False
        dec = json.JSONDecoder()
        while True:
            chunk = self.proc.stdout.read(65536)
            if not chunk:
                raise RuntimeError('connection to printer closed')
            buf += chunk
            while True:
                if raw_needed:
                    if len(buf) < 4:
                        break
                    length = struct.unpack('!I', buf[:4])[0]
                    if len(buf) < length:
                        break
                    blob, buf = buf[:length], buf[length:]
                    raw_needed = False
                    self._on_frame(blob)
                    continue
                buf = buf.lstrip()
                if not buf:
                    break
                try:
                    # kaiten's JSON is ASCII, so latin-1 maps characters 1:1 to bytes.
                    obj, end = dec.raw_decode(buf.decode('latin-1'))
                except ValueError:
                    if len(buf) > 4_000_000:
                        buf = b''       # garbage; resync
                    break
                buf = buf[end:]
                if isinstance(obj, dict):
                    if obj.get('method') == 'camera_frame':
                        raw_needed = True
                    self._on_message(obj)

    def _on_frame(self, blob):
        if len(blob) > 16:
            _, w, h, fmt = struct.unpack('!IIII', blob[:16])
            data = blob[16:]
            if data[:2] == b'\xff\xd8':
                self.frame = data
                self.frame_time = time.time()

    def _on_message(self, msg):
        method = msg.get('method')
        if method in ('system_notification', 'state_notification'):
            self._set_info((msg.get('params') or {}).get('info'))
        elif 'id' in msg:
            with self.lock:
                ev = self._pending.pop(msg['id'], None)
            if ev:
                ev[1] = msg
                ev[0].set()
            if isinstance(msg.get('result'), dict) and 'toolheads' in msg['result']:
                self._set_info(msg['result'])

    def _set_info(self, info):
        if not isinstance(info, dict):
            return
        self.info = info
        self.info_time = time.time()
        try:
            th = info['toolheads']['extruder'][0]
            self.temps.append((self.info_time, th.get('current_temperature'), th.get('target_temperature')))
            cutoff = self.info_time - 30 * 60
            while self.temps and self.temps[0][0] < cutoff:
                self.temps.pop(0)
        except (KeyError, IndexError, TypeError):
            pass

    # ---- requests ---------------------------------------------------------
    def send(self, method, params, wait=True, timeout=45):
        if not self.connected or not self.proc:
            raise RuntimeError('Not connected to the printer yet.')
        with self.lock:
            self._next_id += 1
            rid = self._next_id
            ev = [threading.Event(), None]
            if wait:
                self._pending[rid] = ev
            data = json.dumps({'jsonrpc': '2.0', 'method': method, 'params': params, 'id': rid})
            self.proc.stdin.write(data.encode() + b'\n')
            self.proc.stdin.flush()
        if not wait:
            return None
        if not ev[0].wait(timeout):
            with self.lock:
                self._pending.pop(rid, None)
            raise RuntimeError('The printer did not answer in time.')
        reply = ev[1]
        if 'error' in reply:
            err = reply['error']
            raise RuntimeError(err.get('message', str(err)) if isinstance(err, dict) else str(err))
        return reply.get('result')

    def want_frame(self):
        """Ask for a new camera frame if the last one is getting old."""
        now = time.time()
        if self.connected and now - self.frame_requested > 1.5 and now - self.frame_time > 1.5:
            self.frame_requested = now
            try:
                self.send('request_camera_frame', {}, wait=False)
            except (RuntimeError, OSError):
                pass


class History:
    """Recent print times from the printer log, refreshed at most every 2 minutes."""

    def __init__(self, host):
        self.host = host
        self.rows = []
        self.time = 0.0
        self.busy = False
        self.error = ''

    def get(self):
        if not self.busy and time.time() - self.time > 120:
            self.busy = True
            threading.Thread(target=self._load, daemon=True).start()
        return {'rows': self.rows, 'updated': self.time, 'loading': self.busy, 'error': self.error}

    def _load(self):
        try:
            rc, out, err = stp.ssh(self.host, 'cat %s 2>/dev/null' % print_times.LOGS, timeout=300)
            rows = []
            for p in print_times.parse(out)[-20:]:
                minutes = None
                if not p.get('cancelled') and p['jt'] and p['end']:
                    minutes = round((p['end'] - p['jt']).total_seconds() / 60, 1)
                rows.append({'name': p['name'], 'minutes': minutes,
                             'cancelled': bool(p.get('cancelled')), 'jams': p['jams']})
            self.rows = rows[::-1]
            self.error = ''
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
        finally:
            self.time = time.time()
            self.busy = False


PROJECT = os.path.dirname(HERE)
LIBRARY = os.path.join(HERE, 'library')       # a copy of every file sent from the dashboard
SKIP_DIRS = {'printer-backup', 'mbotmake', '.git', '__pycache__', 'node_modules'}


def local_files():
    """{file name: path} of .makerbot files on this PC: the dashboard's library and the
    project folder. The newest wins when a name appears more than once."""
    found = {}
    for root, dirs, files in os.walk(PROJECT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.lower().endswith('.makerbot'):
                p = os.path.join(root, f)
                try:
                    if os.path.getsize(p) == 0:
                        continue
                    if f not in found or os.path.getmtime(p) > os.path.getmtime(found[f]):
                        found[f] = p
                except OSError:
                    pass
    return found


def make_handler(printer, history):
    page = os.path.join(HERE, 'index.html')

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype='application/json', extra=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split('?', 1)[0]
            if path == '/':
                html = open(page, encoding='utf-8').read().replace('__TOKEN__', TOKEN)
                return self._send(200, html, 'text/html; charset=utf-8')
            if path == '/api/status':
                return self._send(200, {
                    'connected': printer.connected, 'error': printer.last_error,
                    'info': printer.info, 'info_age': time.time() - printer.info_time if printer.info_time else None,
                    'temps': [[round(t - time.time()), c, g] for t, c, g in printer.temps[-600:]],
                    'host': printer.host})
            if path == '/api/camera.jpg':
                printer.want_frame()
                if printer.frame is None:
                    return self._send(204, b'', 'text/plain')
                return self._send(200, printer.frame, 'image/jpeg',
                                  {'X-Frame-Age': '%.1f' % (time.time() - printer.frame_time)})
            if path == '/api/history':
                h = history.get()
                have = local_files()
                for r in h['rows']:
                    r['reprint'] = r['name'] in have
                return self._send(200, h)
            if path == '/api/zoffset':
                try:
                    return self._send(200, {'offset': printer.send('get_z_adjusted_offset', {}, timeout=15),
                                            'limit': Z_LIMIT, 'default': Z_DEFAULT, 'live_step': Z_LIVE_STEP})
                except RuntimeError as e:
                    return self._send(409, {'error': str(e)})
            self._send(404, {'error': 'not found'})

        def do_POST(self):
            if self.headers.get('X-Dashboard-Token') != TOKEN:
                return self._send(403, {'error': 'Reload the dashboard page and try again.'})
            path = self.path.split('?', 1)[0]
            try:
                if path == '/api/print':
                    return self._print()
                if path == '/api/action':
                    length = int(self.headers.get('Content-Length') or 0)
                    req = json.loads(self.rfile.read(length) or b'{}')
                    return self._action(req.get('action'))
                if path == '/api/zoffset':
                    length = int(self.headers.get('Content-Length') or 0)
                    return self._zoffset(json.loads(self.rfile.read(length) or b'{}'))
                if path == '/api/reprint':
                    length = int(self.headers.get('Content-Length') or 0)
                    req = json.loads(self.rfile.read(length) or b'{}')
                    p = local_files().get(os.path.basename(str(req.get('name') or '')))
                    if not p:
                        return self._send(404, {'error': 'That file is no longer on this PC.'})
                    with open(p, 'rb') as f:
                        return self._start_print(os.path.basename(p), f.read(), keep=False)
            except RuntimeError as e:
                return self._send(409, {'error': str(e)})
            except Exception as e:  # noqa: BLE001
                return self._send(500, {'error': 'Unexpected error: %s' % e})
            self._send(404, {'error': 'not found'})

        def _print(self):
            name = os.path.basename(urllib.parse.unquote(self.headers.get('X-Filename') or ''))
            length = int(self.headers.get('Content-Length') or 0)
            if not name.lower().endswith('.makerbot'):
                return self._send(400, {'error': 'Choose a .makerbot file.'})
            if not 0 < length < 200_000_000:
                return self._send(400, {'error': 'That file is empty or too big.'})
            return self._start_print(name, self.rfile.read(length), keep=True)

        def _start_print(self, name, data, keep):
            if data[:2] != b'PK':
                return self._send(400, {'error': 'That does not look like a .makerbot file.'})
            info = printer.send('get_system_information', {})
            if info and info.get('current_process'):
                return self._send(409, {'error': 'The printer is busy. Wait until it is idle.'})
            safe = re.sub(r'[^A-Za-z0-9._ -]', '_', name)
            remote = stp.PRINT_DIR + '/' + safe
            rc, out, err = stp.ssh(printer.host, 'mkdir -p %s && cat > %s && wc -c < %s' % (
                stp.PRINT_DIR, shlex.quote(remote), shlex.quote(remote)), data)
            if rc != 0 or out.strip() != str(len(data)):
                return self._send(502, {'error': 'Upload failed. %s' % err.strip()})
            if keep:   # so it can be printed again from Recent prints
                try:
                    os.makedirs(LIBRARY, exist_ok=True)
                    with open(os.path.join(LIBRARY, safe), 'wb') as f:
                        f.write(data)
                except OSError:
                    pass
            # The printer-mod add-on gives color-change pauses and live Z adjust; switch it on
            # if needed (restarts the printer software, about a minute; the bridge reconnects
            # by itself).
            n = stp.color_changes(data)
            if stp.mod_status(printer.host) != 'on':
                stp.ensure_mod_for(printer.host, data, log=lambda m: None)
                stp.call(printer.host, 'print', {'filepath': safe})
            else:
                printer.send('print', {'filepath': safe})
            msg = 'Sent %s. If the printer asks, confirm the build plate is clear on its screen.' % safe
            if n:
                msg += (' ' + stp.color_plan(data) + ' At each pause the printer unloads by itself:'
                        ' pull the old filament out, choose Load on the printer screen,'
                        ' feed in the next color and confirm when it comes out clean.'
                        ' It resumes by itself.')
            return self._send(200, {'ok': True, 'message': msg})

        def _action(self, action):
            proc = (printer.info or {}).get('current_process') or {}
            if action == 'cancel':
                printer.send('cancel', {})
                return self._send(200, {'ok': True, 'message': 'Cancelling.'})
            mapping = {'pause': 'suspend', 'resume': 'resume',
                       'dismiss': {'completed': 'acknowledge_completed',
                                   'failed': 'acknowledge_failure',
                                   'error_step': 'acknowledge_error'}.get(proc.get('step'))}
            method = mapping.get(action)
            if not method:
                return self._send(400, {'error': 'That action is not available right now.'})
            printer.send('process_method', {'method': method, 'params': {}})
            return self._send(200, {'ok': True})

        def _zoffset(self, req):
            # One number: kaiten's user Z offset, the extra nozzle-to-plate gap it applies
            # each time it homes Z (start of every print). Positive = nozzle farther from
            # the plate, negative = closer. During a print started with the printer add-on,
            # a change also moves the nozzle right away (printer-mod/mbzlive.py).
            try:
                current = printer.send('get_z_adjusted_offset', {}, timeout=15)
                if 'delta' in req:
                    delta = float(req['delta'])
                else:
                    delta = float(req['offset']) - current
            except (KeyError, TypeError, ValueError):
                return self._send(400, {'error': 'Give a number in millimetres.'})
            new = round(current + delta, 3)
            delta = round(new - current, 3)
            if not -Z_LIMIT <= new <= Z_LIMIT:
                return self._send(400, {'error': 'Keep it between %.1f mm closer and %.1f mm farther.'
                                        % (Z_LIMIT, Z_LIMIT)})
            if not delta:
                return self._send(200, {'ok': True, 'offset': current, 'message': 'No change.'})
            proc = (printer.info or {}).get('current_process') or {}   # kept current by notifications
            live = None
            if proc.get('name') == 'PrintProcess' and proc.get('step') in ('printing', 'suspended'):
                if 'mb_nudge_z' not in (proc.get('methods') or []):
                    live = 'This print started without the printer add-on, so it can\'t move now. ' \
                           'Saved for the next print.'
                elif abs(delta) > Z_LIVE_STEP + 1e-9:
                    return self._send(400, {'error': 'During a print, change it at most %.2f mm at a time.'
                                            % Z_LIVE_STEP})
                else:
                    printer.send('process_method', {'method': 'mb_nudge_z', 'params': {'delta': delta}},
                                 timeout=15)
                    live = 'Moving the nozzle %.2f mm %s the plate now. Saved for later prints too.' % (
                        abs(delta), 'farther from' if delta > 0 else 'closer to')
            printer.send('set_z_adjusted_offset', {'offset': new}, timeout=15)
            now = printer.send('get_z_adjusted_offset', {}, timeout=15)
            msg = live or 'Saved. It takes effect when the next print starts.'
            return self._send(200, {'ok': True, 'offset': now, 'message': msg})

    return Handler


def main():
    argv = sys.argv[1:]
    host, port, bind = stp.HOST, 8765, '127.0.0.1'
    if '--host' in argv:
        host = argv[argv.index('--host') + 1]
    if '--port' in argv:
        port = int(argv[argv.index('--port') + 1])
    if '--lan' in argv:
        bind = '0.0.0.0'
    if not host:
        sys.exit('No printer address set. Run Setup.cmd first, or start with --host PRINTER_IP.')
    printer = Printer(host)
    history = History(host)
    server = http.server.ThreadingHTTPServer((bind, port), make_handler(printer, history))
    url = 'http://localhost:%d' % port
    print('Replicator+ dashboard: %s  (printer %s)' % (url, host))
    if bind == '0.0.0.0':
        print('LAN mode: anyone on your network can open it and control the printer.')
    print('Leave this window open. Close it (or press Ctrl+C) to stop the dashboard.')
    if '--no-browser' not in argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
