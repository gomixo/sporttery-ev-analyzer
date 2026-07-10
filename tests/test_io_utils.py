import unittest

from sporttery_ev_analyzer.io_utils import parse_iso_datetime


class IoUtilsTests(unittest.TestCase):
    def test_rejects_datetime_without_timezone(self):
        with self.assertRaisesRegex(ValueError, "timezone offset"):
            parse_iso_datetime("2026-07-10T12:00:00")

    def test_accepts_z_and_explicit_offset(self):
        self.assertEqual(parse_iso_datetime("2026-07-10T12:00:00Z").utcoffset().total_seconds(), 0)
        self.assertEqual(parse_iso_datetime("2026-07-10T20:00:00+08:00").utcoffset().total_seconds(), 28800)


if __name__ == "__main__":
    unittest.main()
