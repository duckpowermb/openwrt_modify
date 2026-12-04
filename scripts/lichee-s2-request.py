#!/usr/bin/env python3
"""Send a local request to the Windows S2 service from WSL."""
import argparse
import json
import os
import pathlib
import time

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument('action', choices=['serial', 'gpio', 'autostop', 'status', 'powershell', 'stop'])
ap.add_argument('value', nargs='?', default='')
ap.add_argument('--timeout', type=float, default=20)
ap.add_argument('--root', type=pathlib.Path,
                default=os.environ.get('LICHEE_DEBUG_ROOT'),
                help='Shared service directory (or LICHEE_DEBUG_ROOT)')
args = ap.parse_args()
if args.root is None:
    ap.error('Set --root or LICHEE_DEBUG_ROOT to the shared service directory')
root = args.root
if not (root / 'service-ready.json').exists():
    raise SystemExit('Windows S2 service is not ready')
request = {'action': args.action}
if args.action == 'serial':
    request['text'] = args.value
elif args.action in ('gpio', 'powershell'):
    request['command'] = args.value
elif args.action == 'autostop':
    if args.value not in ('true', 'false'):
        raise SystemExit('autostop requires true or false')
    request['enabled'] = args.value == 'true'
name = f'{time.time_ns()}.json'
temp = root / 'requests' / (name + '.tmp')
temp.write_text(json.dumps(request), encoding='utf-8')
temp.replace(temp.with_suffix(''))
response = root / 'responses' / name
deadline = time.monotonic() + args.timeout
while not response.exists():
    if time.monotonic() >= deadline:
        raise SystemExit(f'Timed out waiting for {response}')
    time.sleep(.1)
result = json.loads(response.read_text(encoding='utf-8'))
print(json.dumps(result, ensure_ascii=False))
if not result['ok']:
    raise SystemExit(1)
