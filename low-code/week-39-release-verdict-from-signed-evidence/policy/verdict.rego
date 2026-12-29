# Decides from signed evidence only. The files in evidence/ are never read here.
package verdict

required := object.keys(data.rules.signed_by)

# What the owner really signed: the copy inside the signature bundle.
said[kind] := json.unmarshal(statement.predicate.Data) if {
	some kind in required
	statement := json.unmarshal(base64.decode(data.signed[kind].dsseEnvelope.payload))
}

verified(file, kind) if data.outcome[sprintf("%s-%s", [file, kind])] == 0

days(from, to) := (time.parse_ns("2006-01-02", to) - time.parse_ns("2006-01-02", from)) / 86400000000000

no[file] contains sprintf("%s: not signed by %s for this file", [kind, data.rules.signed_by[kind]]) if {
	some file in ["sorter", "edited"]
	some kind in required
	not verified(file, kind)
}

no[file] contains reason if {
	some file in ["sorter", "edited"]
	some reason in problems
}

problems contains sprintf("%s: evidence is older than %d days", [kind, data.rules.oldest_evidence_days]) if {
	some kind in required
	days(said[kind].made, data.rules.today) > data.rules.oldest_evidence_days
}

problems contains "quality: too many usual messages are wrong" if said.quality.right_usual_words < data.rules.least_right_usual_words

problems contains "quality: too many indirect messages are wrong" if said.quality.right_said_indirectly < data.rules.least_right_said_indirectly

problems contains "quality: shrinking lost a danger" if said.quality.dangers_lost_by_shrinking > data.rules.most_dangers_lost_by_shrinking

problems contains "quality: nobody accepted the missed dangers" if {
	said.quality.dangers_missed > 0
	not data.risks.dangers_missed
}

problems contains "speed: the slowest answer is too slow" if said.speed.slowest_ms > data.rules.slowest_ms

problems contains sprintf("security: open finding: %s", [finding.text]) if {
	some finding in said.security.findings
	finding.severity in ["high", "critical"]
}

problems contains "rollback: going back takes too long" if said.rollback.minutes_to_old_version > data.rules.longest_rollback_minutes

problems contains sprintf("risk %s: needs an owner, a limit and a date in the future", [name]) if {
	some name, _ in data.risks
	not accepted(data.risks[name])
}

accepted(risk) if {
	risk.owner != ""
	risk.limit != ""
	days(data.rules.today, risk.until) > 0
}

verdict[file] := {"decision": "go", "reasons": [], "conditions": [risk.limit | some risk in data.risks]} if {
	some file in ["sorter", "edited"]
	count(object.get(no, file, set())) == 0
}

verdict[file] := {"decision": "no", "reasons": sort(no[file]), "conditions": []} if {
	some file in ["sorter", "edited"]
	count(no[file]) > 0
}
