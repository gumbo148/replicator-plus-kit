# Runs ON THE PRINTER (Python 3.4), sent over SSH by send_to_printer.py.
# Makes one JSON-RPC call to kaiten through its local socket and prints the reply.
# Usage on the printer:  python - <method> '<json params>'
import json
import socket
import sys
import time

method = sys.argv[1]
params = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}

s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect('/tmp/kaiten.socket')
s.sendall((json.dumps({"jsonrpc": "2.0", "method": method,
                       "params": params, "id": 1}) + "\n").encode())
s.settimeout(5)
dec = json.JSONDecoder()
buf = ''
deadline = time.time() + 30
while time.time() < deadline:
    try:
        chunk = s.recv(65536)
    except socket.timeout:
        continue
    if not chunk:
        break
    buf += chunk.decode('utf-8', 'replace')
    while True:
        buf = buf.lstrip()
        try:
            obj, end = dec.raw_decode(buf)
        except ValueError:
            break
        buf = buf[end:]
        if isinstance(obj, dict) and obj.get('id') == 1:
            print(json.dumps(obj))
            sys.exit(0)
print(json.dumps({"error": {"message": "no reply from kaiten"}}))
sys.exit(1)
