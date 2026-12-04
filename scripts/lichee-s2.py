#!/usr/bin/env python3
"""Windows-side S2 GPIO control and continuous LicheePi UART capture."""
import argparse
import json
import os
import pathlib
import sys
import threading
import time

import serial


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['status', 'reset', 'fel', 'capture', 'send'])
    ap.add_argument('--seconds', type=float, default=15)
    ap.add_argument('--log', required=True)
    ap.add_argument('--text', default='')
    ap.add_argument('--hex', dest='hex_data')
    ap.add_argument('--stop-autoboot', action='store_true')
    ap.add_argument('--until', help='stop after this complete UART output line')
    ap.add_argument('--wiring', default=str(pathlib.Path(__file__).with_name('lichee-s2-wiring.json')))
    ap.add_argument('--usbkey-root', default=os.environ.get('S2_USBKEY_ROOT'),
                    help='S2 tools root (or S2_USBKEY_ROOT)')
    args = ap.parse_args()
    if args.usbkey_root is None:
        ap.error('Set --usbkey-root or S2_USBKEY_ROOT')
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    cfg = json.loads(pathlib.Path(args.wiring).read_text())
    sys.path.insert(0, str(pathlib.Path(args.usbkey_root) / 'host'))
    from usbkey import USBKey

    path = pathlib.Path(args.log)
    path.parent.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    with USBKey(cfg['key']['port'], cfg['key']['bridge_port']) as key:
        def cmd(line):
            reply = key.cmd(line)
            print(f'[S2] {line}: {reply}', flush=True)
            if reply.startswith('ERR'):
                raise RuntimeError(reply)
            return reply

        print(key.ident(), flush=True)
        if args.action == 'status':
            print(key.status(), key.cmd('U'), flush=True)
            return
        uart = cfg['uart']
        cmd(f"U {uart['tx']} {uart['rx']} {uart['baud']}")
        miso, reset = cfg['signals']['fel_miso']['gpio'], cfg['signals']['reset']['gpio']
        with serial.Serial(key.bridge_port, uart['baud'], timeout=.1, write_timeout=3) as bridge, path.open('ab', buffering=0) as log:
            def reader():
                recent = b''
                stopped = False
                while not stop.is_set():
                    data = bridge.read(4096)
                    if data:
                        log.write(data)
                        sys.stdout.write(data.decode('utf-8', errors='replace'))
                        sys.stdout.flush()
                        recent = (recent + data)[-256:]
                        if args.stop_autoboot and not stopped and b'Hit any key to stop autoboot' in recent:
                            bridge.write(b' ')
                            bridge.flush()
                            stopped = True
                        if args.until and b'\n' + args.until.encode() + b'\r' in recent:
                            stop.set()

            worker = threading.Thread(target=reader, daemon=True)
            worker.start()
            try:
                cmd(f'Z {miso}')
                cmd(f'Z {reset}')
                if args.action in ('reset', 'fel'):
                    # Assert reset BEFORE inhibiting flash output. Both pulses
                    # auto-release on S2 even if the host process disappears.
                    cmd(f'P {reset} 500')
                    if args.action == 'fel':
                        time.sleep(.05)
                        cmd(f'P {miso} 4000')
                if args.action == 'send':
                    data = bytes.fromhex(args.hex_data) if args.hex_data else (args.text + '\n').encode()
                    bridge.write(data)
                    bridge.flush()
                stop.wait(args.seconds)
            finally:
                cmd(f'Z {miso}')
                cmd(f'Z {reset}')
                stop.set()
                worker.join(timeout=2)
                print('\n[S2] capture saved to', path, flush=True)


if __name__ == '__main__':
    main()
