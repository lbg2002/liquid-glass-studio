"""Synthetic shared deadline and no unbounded command timeout."""
import unittest
from unittest.mock import patch
import p2p_cleanup_budget as n
class Tests(unittest.TestCase):
    def test_deadline_shared_and_clamped(self):
        with patch.object(n.time,"monotonic",side_effect=[100,101,116.8,117.1]):
            with n.budget(17):
                self.assertEqual(n.remaining(2),2)
                self.assertAlmostEqual(n.remaining(2),.2)
                with self.assertRaises(n.CleanupTimeout):n.remaining(2)
        self.assertEqual(n.remaining(2),2)
