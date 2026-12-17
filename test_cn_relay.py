import unittest
from cn_relay import validate

class TestCnRelay(unittest.TestCase):
    def test_quote(self):
        self.assertEqual(validate("quote", "secid=0.002242&fields=f43%2Cf44")["secid"],"0.002242")

    def test_kline(self):
        got=validate("kline","secid=1.688347&klt=101&fqt=0&lmt=180&fields1=f1%2Cf2&fields2=f51")
        self.assertEqual(got["lmt"],"180")

    def test_ssrf_blocked(self):
        with self.assertRaises(ValueError):
            validate("quote","secid=0.002242&url=https://example.com")

    def test_invalid_secid(self):
        with self.assertRaises(ValueError):
            validate("quote","secid=127.0.0.1")

    def test_fqt_outside_allowlist(self):
        with self.assertRaises(ValueError):
            validate("kline","secid=1.688347&klt=101&fqt=10&lmt=60")

    def test_query_too_big(self):
        with self.assertRaises(ValueError):
            validate("kline","secid=1.688347&klt=101&fqt=0&lmt=20000")

if __name__=="__main__":
    unittest.main()
