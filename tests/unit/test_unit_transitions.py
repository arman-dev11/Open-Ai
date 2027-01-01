"""Decision state machine: valid paths, invalid transitions, terminal states."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_bot.domain.enums import DecisionState
from arb_bot.domain.errors import InvalidTransitionError
from arb_bot.domain.models import OpportunityDecision
from arb_bot.domain.transitions import TERMINAL_STATES, DecisionStateMachine


class TestTransitions(unittest.TestCase):
    def setUp(self):
        self.m = DecisionStateMachine()
        self.raw = OpportunityDecision(candidate=None, state=DecisionState.RAW)

    def test_happy_path_simulated_no_edge(self):
        d = self.m.transition(self.raw, DecisionState.SIMULATION_REQUIRED, "gate passed")
        d = self.m.transition(d, DecisionState.SIMULATED_NO_EDGE, "delta below gate")
        d = self.m.transition(d, DecisionState.EXECUTION_DISABLED, "disabled by design")
        self.assertEqual(d.state, DecisionState.EXECUTION_DISABLED)
        self.assertEqual(len(d.reasons), 3)

    def test_raw_cannot_skip_to_execution(self):
        with self.assertRaises(InvalidTransitionError):
            self.m.transition(self.raw, DecisionState.EXECUTION_DISABLED)

    def test_raw_cannot_jump_to_simulated(self):
        with self.assertRaises(InvalidTransitionError):
            self.m.transition(self.raw, DecisionState.SIMULATED_NET_POSITIVE)

    def test_rejections_are_terminal(self):
        for state in (
            DecisionState.REJECTED_INVALID,
            DecisionState.REJECTED_STALE,
            DecisionState.REJECTED_NO_ROUTE,
            DecisionState.REJECTED_NO_NET_EDGE,
            DecisionState.COST_INCOMPLETE,
            DecisionState.EXECUTION_DISABLED,
        ):
            self.assertIn(state, TERMINAL_STATES)
            d = OpportunityDecision(candidate=None, state=state)
            with self.assertRaises(InvalidTransitionError):
                self.m.transition(d, DecisionState.SIMULATION_REQUIRED)

    def test_cost_incomplete_direct_from_raw_only(self):
        d = self.m.transition(self.raw, DecisionState.COST_INCOMPLETE, "no L1 basis")
        self.assertEqual(d.state, DecisionState.COST_INCOMPLETE)
        with self.assertRaises(InvalidTransitionError):
            self.m.transition(d, DecisionState.SIMULATED_NET_POSITIVE)


if __name__ == "__main__":
    unittest.main()
