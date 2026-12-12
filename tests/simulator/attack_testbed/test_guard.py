"""Unit test guard subnet: từ chối đích ngoài subnet testbed khai báo."""
import unittest

from simulator.attack_testbed import guard


class TestGuard(unittest.TestCase):
    def test_allow_inside(self):
        self.assertEqual(guard.assert_allowed("10.77.0.5", "10.77.0.0/16"),
                         "10.77.0.5")
        self.assertTrue(guard.is_allowed("10.77.1.2", "10.77.1.0/24"))

    def test_refuse_outside_subnet(self):
        with self.assertRaises(guard.TargetRefused):
            guard.assert_allowed("10.88.0.1", "10.77.0.0/16")
        self.assertFalse(guard.is_allowed("192.168.1.1", "10.77.0.0/16"))

    def test_refuse_public_target(self):
        # Public IP luôn bị từ chối, kể cả nếu ai đó khai subnet rộng.
        with self.assertRaises(guard.TargetRefused):
            guard.assert_allowed("8.8.8.8", "10.77.0.0/16")

    def test_refuse_non_private_subnet(self):
        # Subnet khai báo phải nằm trong dải riêng.
        with self.assertRaises(guard.TargetRefused):
            guard.assert_allowed("8.8.8.8", "8.8.0.0/16")

    def test_refuse_hostname(self):
        with self.assertRaises(guard.TargetRefused):
            guard.assert_allowed("example.com", "10.77.0.0/16")

    def test_host_with_port(self):
        self.assertEqual(guard.assert_allowed("10.77.1.2:80", "10.77.1.0/24"),
                         "10.77.1.2")

    def test_assert_many_refuses_any(self):
        with self.assertRaises(guard.TargetRefused):
            guard.assert_many(["10.77.1.2", "10.99.1.2"], "10.77.1.0/24")

    def test_cli_exit_codes(self):
        self.assertEqual(guard.main(["--cidr", "10.77.1.0/24", "10.77.1.5"]), 0)
        self.assertEqual(guard.main(["--cidr", "10.77.1.0/24", "10.88.1.5"]), 2)


if __name__ == "__main__":
    unittest.main()
