import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'app'))

from device_location import parse_reverse_geocode, parse_static_geolocation


class DeviceLocationTests(unittest.TestCase):
    def test_parse_static_geolocation(self):
        loc = parse_static_geolocation('# comment\n39.9042\n116.4074 # Beijing\n10.0\n')
        self.assertIsNotNone(loc)
        self.assertAlmostEqual(loc['lat'], 39.9042)
        self.assertAlmostEqual(loc['lon'], 116.4074)
        self.assertIsNone(parse_static_geolocation('# only one\n39.9\n'))
        self.assertIsNone(parse_static_geolocation('91.5\n116.4\n'))
        self.assertIsNone(parse_static_geolocation('not-a-number\n116.4\n'))

    def test_parse_reverse_geocode(self):
        cn = parse_reverse_geocode(
            {'address': {'country_code': 'cn', 'state': '广东省', 'city': '深圳市', 'district': '南山区'}},
            22.54,
            114.05,
        )
        self.assertEqual(cn['country'], 'CN')
        self.assertEqual(cn['city'], '广东省 · 深圳市')
        self.assertEqual(cn['district'], '南山区')

        mun = parse_reverse_geocode(
            {'address': {'country_code': 'cn', 'state': '北京市', 'city': '北京市', 'city_district': '海淀区'}},
            39.98,
            116.31,
        )
        self.assertEqual(mun['city'], '北京市 · 海淀区')

        fallback = parse_reverse_geocode({}, 35.68, 139.77)
        self.assertEqual(fallback['city'], '35.68,139.77')


if __name__ == '__main__':
    unittest.main()
