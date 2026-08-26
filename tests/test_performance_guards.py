import unittest

from terminal_launcher import run_once


class IdleCallbackTests(unittest.TestCase):
    def test_periodic_callback_cannot_keep_idle_loop_alive(self):
        calls=[]

        def periodic_callback():
            calls.append("called")
            return True

        self.assertFalse(run_once(periodic_callback))
        self.assertEqual(calls,["called"])


if __name__ == "__main__":
    unittest.main()
