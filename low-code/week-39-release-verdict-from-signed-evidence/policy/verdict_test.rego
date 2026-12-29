package verdict_test

import data.verdict

bundle(content) := {"dsseEnvelope": {"payload": base64.encode(json.marshal({"predicate": {"Data": json.marshal(content)}}))}}

good := {
	"quality": bundle({"made": "2026-12-20", "right_usual_words": 100, "right_said_indirectly": 60, "dangers_missed": 1, "dangers_lost_by_shrinking": 0}),
	"speed": bundle({"made": "2026-12-20", "slowest_ms": 1}),
	"security": bundle({"made": "2026-12-20", "findings": []}),
	"rollback": bundle({"made": "2026-12-20", "minutes_to_old_version": 4}),
}

signed := {"sorter-quality": 0, "sorter-speed": 0, "sorter-security": 0, "sorter-rollback": 0}

risk := {"dangers_missed": {"owner": "A", "limit": "B", "until": "2027-03-31"}}

decision(evidence, outcome, risks) := answer if {
	answer := verdict.verdict.sorter.decision with data.signed as evidence with data.outcome as outcome with data.risks as risks
}

test_complete_evidence_is_a_go if decision(good, signed, risk) == "go"

test_one_missing_signature_is_a_no if decision(good, object.remove(signed, ["sorter-speed"]), risk) == "no"

test_no_evidence_is_a_no if decision({}, {}, risk) == "no"

test_missed_dangers_need_an_owner if decision(good, signed, {}) == "no"

test_an_expired_risk_is_a_no if decision(good, signed, {"dangers_missed": {"owner": "A", "limit": "B", "until": "2026-12-01"}}) == "no"

test_a_high_finding_is_a_no if {
	bad := object.union(good, {"security": bundle({"made": "2026-12-20", "findings": [{"severity": "high", "text": "x"}]})})
	decision(bad, signed, risk) == "no"
}
