"""Guard subnet cho mọi script tấn công.

Mọi công cụ tấn công (nmap, hping3, slowloris, fuzzer) phải gọi guard này
trước khi chạm đích. Guard từ chối mọi đích nằm ngoài subnet testbed đã khai
báo, để tấn công không bao giờ rời mạng cô lập của nhóm. Đây là kiểm thử bảo
mật trong mạng của chính nhóm; guard là rào cản kỹ thuật bắt buộc, không phải
tùy chọn.
"""
from __future__ import annotations

import ipaddress
import sys

# Subnet testbed mặc định (mạng cô lập). Có thể hẹp hơn qua tham số, không
# được nới rộng ra ngoài dải riêng (private) này.
DEFAULT_TESTBED_CIDR = "10.77.0.0/16"

# Chỉ cho phép đích trong các dải riêng này; mọi đích public bị từ chối dù
# subnet khai báo có chứa.
PRIVATE_SUPERNETS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
]


class TargetRefused(Exception):
    """Đích bị guard từ chối; không được nuốt lỗi này để chạy tiếp."""


def _parse_network(cidr: str) -> ipaddress._BaseNetwork:
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except (ValueError, TypeError) as exc:
        raise TargetRefused(f"Subnet testbed không hợp lệ: {cidr!r}") from exc
    if not any(network.subnet_of(supernet) for supernet in PRIVATE_SUPERNETS):
        raise TargetRefused(
            f"Subnet testbed {cidr} không nằm trong dải riêng; từ chối để "
            "tránh tấn công mạng thật"
        )
    return network


def _parse_address(target: str) -> ipaddress._BaseAddress:
    text = str(target).strip()
    # Bỏ cổng nếu có dạng host:port (không nhận IPv6 có cổng ở đây).
    if text.count(":") == 1 and "." in text:
        text = text.split(":", 1)[0]
    try:
        return ipaddress.ip_address(text)
    except (ValueError, TypeError) as exc:
        raise TargetRefused(
            f"Đích {target!r} không phải địa chỉ IP literal; guard chỉ nhận IP "
            "trong testbed (không phân giải tên miền để tránh rò ra ngoài)"
        ) from exc


def is_allowed(target: str, testbed_cidr: str = DEFAULT_TESTBED_CIDR) -> bool:
    """True nếu đích nằm trong subnet testbed và trong dải riêng."""
    try:
        assert_allowed(target, testbed_cidr)
        return True
    except TargetRefused:
        return False


def assert_allowed(target: str, testbed_cidr: str = DEFAULT_TESTBED_CIDR) -> str:
    """Trả về IP dạng chuẩn nếu được phép, nếu không raise TargetRefused."""
    network = _parse_network(testbed_cidr)
    address = _parse_address(target)
    if address.version != network.version:
        raise TargetRefused(
            f"Đích {target} khác họ địa chỉ với subnet testbed {testbed_cidr}"
        )
    if address not in network:
        raise TargetRefused(
            f"Đích {target} ngoài subnet testbed {testbed_cidr}; từ chối"
        )
    return str(address)


def assert_many(targets, testbed_cidr: str = DEFAULT_TESTBED_CIDR):
    """Kiểm toàn bộ danh sách đích; bất kỳ đích nào bị từ chối thì raise."""
    checked = []
    for target in targets:
        checked.append(assert_allowed(target, testbed_cidr))
    return checked


def main(argv=None) -> int:
    """CLI tiện cho shell script: `python -m simulator.attack_testbed.guard \
    --cidr 10.77.0.0/16 10.77.0.5 10.77.0.6`.

    Exit 0 nếu mọi đích được phép, 2 nếu có đích bị từ chối. Shell script tấn
    công phải kiểm exit code này trước khi chạy công cụ.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Guard subnet testbed tấn công")
    parser.add_argument("--cidr", default=DEFAULT_TESTBED_CIDR,
                        help="Subnet testbed khai báo (dải riêng)")
    parser.add_argument("targets", nargs="+", help="Các đích IP cần kiểm")
    args = parser.parse_args(argv)
    try:
        allowed = assert_many(args.targets, args.cidr)
    except TargetRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    for address in allowed:
        print(f"ALLOW {address}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
