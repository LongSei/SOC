"""Reproduce source-only bằng Python hiện tại; không cài deps hoặc gọi model."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys

GUARD = """import socket
import ipaddress
import pytest
@pytest.fixture(autouse=True)
def offline_guard(monkeypatch):
    original, original_ex = socket.socket.connect, socket.socket.connect_ex
    def check(address):
        if not isinstance(address, tuple) or not ipaddress.ip_address(address[0]).is_loopback:
            raise AssertionError('External network disabled in source-only check')
    def connect(self, address):
        check(address)
        return original(self, address)
    def connect_ex(self, address):
        check(address)
        return original_ex(self, address)
    monkeypatch.setattr(socket.socket, 'connect', connect)
    monkeypatch.setattr(socket.socket, 'connect_ex', connect_ex)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    checkout, output = args.checkout.resolve(), args.output.resolve()
    def git(*values):
        return subprocess.check_output(['git', *values], cwd=checkout, text=True).strip()
    if Path(git('rev-parse', '--show-toplevel')).resolve() != checkout or git('status', '--porcelain'):
        raise SystemExit('Cần checkout Git riêng, sạch.')
    if any((checkout / p).exists() for p in ('.env', 'llm/.env', 'artifacts/corpus')):
        raise SystemExit('Source-only không nhận .env hoặc corpus artifact local.')
    output.mkdir(parents=True, exist_ok=False)
    (output / 'source_network_guard.py').write_text(GUARD, encoding='utf-8')
    env = {k: v for k, v in os.environ.items() if not any(word in k.upper() for word in
        ('API_KEY', 'GEMINI', 'GOOGLE', 'SOC_', 'D_RETRIEVAL', 'D_CORPUS', 'PYTHONPATH'))}
    env['PYTHONPATH'] = str(output)
    commands = [
        ['-X', 'utf8', '-m', 'pytest', 'tests/llm', '-q', '-p', 'no:cacheprovider', '-p', 'source_network_guard'],
        ['-X', 'utf8', '-m', 'llm.offline_replay', '--packet', 'tests/llm/fixtures/offline-replay/packet.json',
         '--output', str(output / 'synthetic-replay.json')],
        ['-X', 'utf8', 'scripts/validate_specs.py'],
        ['-X', 'utf8', 'scripts/test_validate_specs.py'],
    ]
    records = []
    for i, command in enumerate(commands):
        result = subprocess.run([sys.executable, *command], cwd=checkout, env=env, capture_output=True)
        raw = result.stdout + result.stderr
        (output / f'command-{i}.log').write_bytes(raw)
        records.append(dict(args=command, exit_code=result.returncode, log_sha256=hashlib.sha256(raw).hexdigest()))
        print(f'command-{i}: exit={result.returncode}')
    pins = []
    for path in ('prototype/requirements.lock.txt', 'llm/requirements-corpus.txt'):
        for line in (checkout / path).read_text(encoding='utf-8').splitlines():
            if line.startswith('#') or '==' not in line:
                continue
            name, expected = line.split('==')
            try:
                actual = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                actual = None
            pins.append(dict(name=name, expected=expected, actual=actual, matches=actual == expected))
    report = dict(source_commit=git('rev-parse', 'HEAD'), clean_after=not bool(git('status', '--porcelain')),
        python=sys.version, dependency_install_tested=False, dependencies=pins, commands=records,
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        network_policy='pytest blocks non-loopback sockets; loopback allowed for Windows asyncio',
        provider_calls=0, source_only=True)
    (output / 'receipt.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if any(r['exit_code'] for r in records[:3]) or not report['clean_after']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
