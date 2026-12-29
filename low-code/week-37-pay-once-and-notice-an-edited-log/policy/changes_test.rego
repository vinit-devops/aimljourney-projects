package changes_test

import data.changes

small := {"kind": "refund", "amount": 40, "requested_by": "sam", "approved_by": ["lee"]}

test_one_approval_is_enough_for_a_small_refund if changes.decision.allowed with input as small

test_nobody_approves_their_own_request if not changes.decision.allowed with input as object.union(small, {"approved_by": ["sam"]})

test_support_cannot_approve if not changes.decision.allowed with input as object.union(small, {"approved_by": ["tom"]})

test_a_large_refund_needs_two if not changes.decision.allowed with input as object.union(small, {"amount": 101})

test_the_same_person_counts_once if not changes.decision.allowed with input as object.union(small, {"amount": 101, "approved_by": ["lee", "lee"]})

test_a_missing_amount_is_refused if not changes.decision.allowed with input as object.remove(small, ["amount"])

test_unknown_kinds_are_refused if not changes.decision.allowed with input as object.union(small, {"kind": "gift"})
