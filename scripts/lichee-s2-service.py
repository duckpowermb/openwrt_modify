#!/usr/bin/env python3
"""Keep Windows serial handles open; exchange requests with WSL using files."""
import argparse
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import serial


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=pathlib.Path,
                    default=os.environ.get('LICHEE_DEBUG_ROOT'),
                    help='Shared service directory (or LICHEE_DEBUG_ROOT)')
    ap.add_argument('--usbkey-root', type=pathlib.Path,
                    default=os.environ.get('S2_USBKEY_ROOT'),
                    help='S2 tools directory containing host/usbkey.py (or S2_USBKEY_ROOT)')
    args = ap.parse_args()
    if args.root is None or args.usbkey_root is None:
        ap.error('Set --root and --usbkey-root, or their environment variables')
    root = args.root
    root.mkdir(parents=True, exist_ok=True)
    inbox, outbox = root / 'requests', root / 'responses'
    inbox.mkdir(exist_ok=True)
    outbox.mkdir(exist_ok=True)
    sys.path.insert(0, str(args.usbkey_root / 'host'))
    from usbkey import USBKey
    stop = threading.Event()
    auto = {'enabled': True}
    with USBKey('COM29', 'COM30') as key:
        identity = key.ident()
        reply = key.cmd('U 39 40 115200')
        if not reply.startswith('OK'):
            raise RuntimeError(reply)
        key.cmd('Z 37')
        key.cmd('Z 38')
        with serial.Serial('COM30', 115200, timeout=.1, write_timeout=3) as bridge, (root / 'session-uart.log').open('ab', buffering=0) as log:
            def reader():
                recent = b''
                while not stop.is_set():
                    data = bridge.read(4096)
                    if not data:
                        continue
                    log.write(data)
                    recent = (recent + data)[-256:]
                    if auto['enabled'] and b'Hit any key to stop autoboot' in recent:
                        bridge.write(b' ')
                        bridge.flush()
                        auto['enabled'] = False
            worker = threading.Thread(target=reader, daemon=True)
            worker.start()
            (root / 'service-ready.json').write_text(json.dumps({'identity': identity, 'uart': reply}), encoding='utf-8')
            print('S2_SERVICE_READY', flush=True)
            try:
                deadline = time.monotonic() + 3600
                while not stop.is_set() and time.monotonic() < deadline:
                    for request in sorted(inbox.glob('*.json')):
                        try:
                            args = json.loads(request.read_text(encoding='utf-8'))
                            action = args['action']
                            if action == 'gpio':
                                parts = args['command'].split()
                                if parts[0] not in ('P', 'Z', 'I') or parts[1] not in ('37', '38'):
                                    raise ValueError('Only GPIO 37/38 low pulses, high-Z and input reads are allowed')
                                result = key.cmd(args['command'])
                            elif action == 'serial':
                                data = bytes.fromhex(args['hex']) if 'hex' in args else (args['text'] + '\n').encode()
                                result = bridge.write(data)
                                bridge.flush()
                            elif action == 'autostop':
                                auto['enabled'] = bool(args['enabled'])
                                result = auto['enabled']
                            elif action == 'status':
                                result = [key.ident(), key.status(), key.cmd('U')]
                            elif action == 'powershell':
                                p = subprocess.run(['powershell.exe', '-NoProfile', '-Command', args['command']], capture_output=True, timeout=120)
                                result = {'returncode': p.returncode, 'stdout': p.stdout.decode('utf-8', errors='replace'), 'stderr': p.stderr.decode('utf-8', errors='replace')}
                            elif action == 'stop':
                                stop.set()
                                result = 'stopping'
                            else:
                                raise ValueError(action)
                            response = {'ok': True, 'result': result}
                        except Exception as exc:
                            response = {'ok': False, 'error': str(exc)}
                        target = outbox / request.name
                        temp = target.with_suffix('.tmp')
                        temp.write_text(json.dumps(response, ensure_ascii=False), encoding='utf-8')
                        temp.replace(target)
                        request.unlink()
                    stop.wait(.1)
            finally:
                key.cmd('Z 37')
                key.cmd('Z 38')
                stop.set()
                worker.join(timeout=2)
                (root / 'service-ready.json').unlink(missing_ok=True)


if __name__ == '__main__':
    main()
