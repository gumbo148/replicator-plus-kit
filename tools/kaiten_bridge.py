# Runs ON THE PRINTER (Python 3.4), started over SSH by the dashboard.
# Relays bytes both ways between this SSH session (stdin/stdout) and kaiten's
# local control socket. It exits as soon as either side closes, so when the
# dashboard stops or the SSH connection drops, nothing is left running.
import os
import select
import socket
import sys

sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.connect('/tmp/kaiten.socket')
stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
try:
    while True:
        readable, _, _ = select.select([stdin, sock], [], [], 60)
        if stdin in readable:
            data = os.read(stdin, 65536)
            if not data:
                break
            sock.sendall(data)
        if sock in readable:
            data = sock.recv(65536)
            if not data:
                break
            while data:
                n = os.write(stdout, data)
                data = data[n:]
except (OSError, BrokenPipeError):
    pass
finally:
    sock.close()
