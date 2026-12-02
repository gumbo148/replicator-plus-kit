"""Enable root SSH on a MakerBot Replicator+ / 5th-gen ("Birdwing") printer from Windows.

A Python port of MakerBot's own enable_ssh.sh:
https://github.com/makerbot/Birdwing-Qt/blob/develop/enable_ssh.sh

What it does, exactly like the original:
  1. Opens MakerBot's JSON-RPC connection to the printer (TLS, port 12309).
  2. Asks for "ssh" authorization. The printer shows a prompt on its screen,
     and nothing happens until someone presses OK there.
  3. Uploads your SSH public key and asks the printer to install it for root.

Usage:  python enable_ssh.py <printer-ip> <path-to-public-key>
"""
import json
import os
import secrets
import socket
import ssl
import sys
import time
import zlib

PORT = 12309


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    ip, pubkey_path = sys.argv[1], sys.argv[2]
    key = open(pubkey_path, 'rb').read()
    size = len(key)
    crc = zlib.crc32(key) & 0xFFFFFFFF

    # The printer uses a self-signed certificate (the original script used
    # `openssl s_client` without verification), so don't verify it.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        ctx.set_ciphers('DEFAULT:@SECLEVEL=0')  # the printer's TLS is from ~2016
    except ssl.SSLError:
        pass
    try:
        ctx.minimum_version = ssl.TLSVersion.TLSv1
    except (ValueError, AttributeError):
        pass

    raw = socket.create_connection((ip, PORT), timeout=15)
    conn = ctx.wrap_socket(raw)
    print('Connected to %s:%d (%s)' % (ip, PORT, conn.version()))

    def send(obj, newline=True):
        data = json.dumps(obj, separators=(',', ':')).encode()
        conn.sendall(data + (b'\n' if newline else b''))

    buf = b''

    def read_messages(timeout):
        """Yield decoded JSON messages as they arrive (the stream has no framing)."""
        nonlocal buf
        conn.settimeout(timeout)
        dec = json.JSONDecoder()
        while True:
            text = buf.decode('utf-8', 'replace').lstrip()
            try:
                obj, end = dec.raw_decode(text)
                buf = text[end:].encode()
                yield obj
                continue
            except ValueError:
                pass
            chunk = conn.recv(65536)
            if not chunk:
                return
            buf += chunk

    nonce = secrets.token_urlsafe(15)
    send({"jsonrpc": "2.0", "method": "authorize", "id": 0, "params": ["ssh", None, nonce]})
    print('>>> Go to the printer and press OK on the screen to authorize access. <<<')
    print('    (waiting up to 3 minutes)')

    authorized = False
    try:
        for msg in read_messages(timeout=180):
            if msg.get('id') == 0:
                if 'error' in msg:
                    print('Authorization refused:', msg['error'])
                    sys.exit(1)
                if 'one_time_token' in json.dumps(msg.get('result')):
                    authorized = True
                    break
                print('Unexpected reply:', msg)
    except socket.timeout:
        print('Timed out waiting for approval on the printer screen.')
        sys.exit(1)
    if not authorized:
        print('Connection closed before authorization.')
        sys.exit(1)
    print('Authorized. Sending public key (%d bytes)...' % size)

    send({"jsonrpc": "2.0", "method": "put_init", "id": 2, "params": ["/id_rsa.pub", 0, size, size]})
    time.sleep(1)
    send({"jsonrpc": "2.0", "method": "put_raw", "id": 3, "params": [0, size]}, newline=False)
    conn.sendall(key)
    send({"jsonrpc": "2.0", "method": "put_term", "id": 4, "params": [0, size, crc]})
    time.sleep(1)
    send({"jsonrpc": "2.0", "method": "copy_ssh_id", "id": 5, "params": ["/home/id_rsa.pub"]})

    # Report the printer's answers to calls 2-5.
    results = {}
    try:
        for msg in read_messages(timeout=10):
            if msg.get('id') in (2, 3, 4, 5):
                results[msg['id']] = msg
                if 5 in results:
                    break
    except socket.timeout:
        pass
    names = {2: 'put_init', 3: 'put_raw', 4: 'put_term', 5: 'copy_ssh_id'}
    ok = True
    for i in (2, 3, 4, 5):
        m = results.get(i)
        if m is None:
            print('  %-12s no reply' % names[i])
        elif 'error' in m:
            ok = False
            print('  %-12s ERROR %s' % (names[i], m['error']))
        else:
            print('  %-12s ok' % names[i])
    conn.close()
    print('SSH access enabled!' if ok and 5 in results else
          'Finished, but not every step confirmed. Try logging in to check.')


if __name__ == '__main__':
    main()
