"""Synthetic turn traces for per-task consolidation."""
import unittest

from agent_knowledge.tasks.session_window import Window


class SessionWindowTests(unittest.TestCase):
    def test_same_trace_for_fixed_and_dynamic(self):
        # Three changes by turn two affect the next window. Pressure spikes on turn eight.
        trace = (1, 2, 0, 0, 1, 0, 1, 0, 1, 0, 0, 0)
        for window, expected in ((Window(), [4, 8, 12]), (Window(dynamic=True), [4, 6, 8, 10])):
            triggered = []
            for turn, changes in enumerate(trace, 1):
                pressure = 0.70 if turn == 8 else None
                if window.finish_turn(changes=changes, added_bytes=64 * changes, pressure=pressure):
                    triggered.append(turn)
            self.assertEqual(triggered, expected)
            self.assertEqual(window.runs, len(expected))

    def test_two_empty_windows_then_activity(self):
        window = Window(dynamic=True)
        for interval in (4, 8):
            for _ in range(4):
                self.assertIs(window.finish_turn(changes=0, added_bytes=0), False)
            self.assertEqual((window.interval, window.turns, window.runs), (interval, 0, 0))

        self.assertFalse(window.finish_turn(changes=1, added_bytes=32))
        for _ in range(6):
            self.assertFalse(window.finish_turn(changes=0, added_bytes=0))
        self.assertIs(window.finish_turn(changes=0, added_bytes=0), True)
        self.assertEqual((window.interval, window.turns, window.runs), (4, 0, 1))
        for _ in range(4):
            self.assertFalse(window.finish_turn(changes=0, added_bytes=0))
        self.assertEqual(window.interval, 4)

    def test_pressure_closes_long_window_and_takes_priority_over_quiet(self):
        window = Window(dynamic=True)
        for _ in range(11):
            self.assertFalse(window.finish_turn(changes=0, added_bytes=0, pressure=0.699))
        self.assertEqual((window.interval, window.turns), (8, 3))
        self.assertFalse(window.finish_turn(changes=0, added_bytes=0, pressure=0.70))
        self.assertEqual((window.interval, window.turns, window.runs), (2, 0, 0))

    def test_falling_pressure_cannot_extend_current_window(self):
        for window, due in ((Window(), 4), (Window(dynamic=True), 2)):
            self.assertFalse(window.finish_turn(changes=1, added_bytes=8, pressure=1.0))
            self.assertEqual(window.interval, due)
            for _ in range(due - 2):
                self.assertFalse(window.finish_turn(changes=0, added_bytes=0))
            self.assertTrue(window.finish_turn(changes=0, added_bytes=0, pressure=0.0))
            self.assertEqual((window.interval, window.turns, window.runs), (4, 0, 1))

    def test_byte_limit_closes_once_and_resets_counters(self):
        for window, interval in ((Window(), 4), (Window(dynamic=True), 2)):
            self.assertFalse(window.finish_turn(changes=2, added_bytes=4095))
            self.assertTrue(window.finish_turn(changes=1, added_bytes=1))
            self.assertEqual((window.interval, window.turns, window.runs), (interval, 0, 1))
            self.assertFalse(window.finish_turn(changes=0, added_bytes=1))
            self.assertTrue(window.finish_turn(changes=1, added_bytes=8192))
            self.assertEqual((window.interval, window.turns, window.runs), (4, 0, 2))
            self.assertFalse(window.finish_turn(changes=0, added_bytes=4096))
            self.assertEqual((window.turns, window.runs), (0, 2))

    def test_host_keeps_task_window_across_compaction_and_switch(self):
        first, second = Window(), Window()
        self.assertFalse(first.finish_turn(changes=1, added_bytes=4000))
        # A checkpoint reads progress without completing another turn.
        checkpoint = (first.turns, first.runs)
        self.assertEqual(checkpoint, (1, 0))
        self.assertTrue(second.finish_turn(changes=3, added_bytes=4096))
        self.assertEqual((first.turns, first.runs), checkpoint)
        self.assertTrue(first.finish_turn(changes=1, added_bytes=96))
        self.assertEqual((first.runs, second.runs), (1, 1))

    def test_invalid_input_does_not_advance_or_shorten_window(self):
        with self.assertRaises(ValueError):
            Window(dynamic=1)
        window = Window(dynamic=True)
        self.assertFalse(window.finish_turn(changes=1, added_bytes=4095))
        for bad in (-1, True, 1.5, "1"):
            with self.assertRaises(ValueError):
                window.finish_turn(changes=bad, added_bytes=1, pressure=1)
            with self.assertRaises(ValueError):
                window.finish_turn(changes=1, added_bytes=bad, pressure=1)
        for bad in (-0.1, 1.1, float("nan"), float("inf"), False, "0.7"):
            with self.assertRaises(ValueError):
                window.finish_turn(changes=1, added_bytes=1, pressure=bad)
        self.assertEqual((window.interval, window.turns, window.runs), (4, 1, 0))
        self.assertTrue(window.finish_turn(changes=1, added_bytes=1))
        self.assertEqual((window.interval, window.turns, window.runs), (4, 0, 1))
