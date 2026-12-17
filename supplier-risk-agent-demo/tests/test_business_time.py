from datetime import datetime, timedelta, timezone
import unittest

from backend.business_time import utc_storage_timestamp


class BusinessTimeTest(unittest.TestCase):
    def test_sqlite_utc_naive_and_aware_represent_same_instant(self):
        utc = datetime(2026, 11, 6, 2, 46, 22, 123456, timezone.utc)
        self.assertEqual(utc_storage_timestamp(utc.replace(tzinfo=None)), utc_storage_timestamp(utc))
        self.assertEqual(utc_storage_timestamp(utc.astimezone(timezone(timedelta(hours=8)))), utc_storage_timestamp(utc))
        self.assertEqual(datetime.fromisoformat(utc_storage_timestamp(utc)), utc)

    def test_none_is_not_replaced_by_current_time(self):
        self.assertIsNone(utc_storage_timestamp(None))
