"""Fuzzer HTTP đơn giản, chỉ nhắm đích trong subnet testbed (qua guard).

Gửi nhiều request HTTP méo mó (method lạ, header dài, path ngẫu nhiên, body
thất thường) tới victim để tạo traffic fuzz. Guard từ chối đích ngoài subnet
testbed trước khi mở bất kỳ kết nối nào.
"""
from __future__ import annotations

import argparse
import random
import socket
import string
import sys

from simulator.attack_testbed.guard import assert_allowed, TargetRefused

METHODS = ["GET", "POST", "PUT", "FUZZ", "HEAD", "OPTIONS", "XxX", "DELETE"]


def random_token(rng, lo, hi):
    length = rng.randint(lo, hi)
    alphabet = string.ascii_letters + string.digits + "/%._-"
    return "".join(rng.choice(alphabet) for _ in range(length))


def build_request(rng):
    method = rng.choice(METHODS)
    path = "/" + random_token(rng, 1, 60)
    headers = [f"Host: testbed", "Connection: close"]
    for _ in range(rng.randint(0, 8)):
        headers.append(f"X-{random_token(rng, 3, 10)}: {random_token(rng, 1, 200)}")
    body = ""
    if method in ("POST", "PUT", "FUZZ"):
        body = random_token(rng, 0, 500)
        headers.append(f"Content-Length: {len(body)}")
    request = f"{method} {path} HTTP/1.1\r\n" + "\r\n".join(headers) + "\r\n\r\n" + body
    return request.encode("latin-1", "replace")


def main(argv=None):
    parser = argparse.ArgumentParser(description="HTTP fuzzer (chi testbed)")
    parser.add_argument("--target", required=True)
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--requests", type=int, default=300)
    parser.add_argument("--cidr", default="10.77.1.0/24")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--timeout", type=float, default=2.0)
    args = parser.parse_args(argv)

    try:
        target = assert_allowed(args.target, args.cidr)
    except TargetRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2

    rng = random.Random(args.seed)
    sent = 0
    for _ in range(args.requests):
        payload = build_request(rng)
        try:
            with socket.create_connection((target, args.port), timeout=args.timeout) as sock:
                sock.sendall(payload)
                try:
                    sock.recv(256)
                except socket.timeout:
                    pass
            sent += 1
        except OSError:
            # Victim có thể không trả lời hết; vẫn tạo traffic tấn công.
            continue
    print(f"fuzz_sent={sent} target={target}:{args.port}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
