# Two decisions: what may this session search, and which hits may it really see?
package kb

# A session counts only if we know it and it has not expired. Nothing in the request can change it.
session := s if {
	s := data.sessions[input.session]
	time.parse_rfc3339_ns(s.expires) > time.now_ns()
}

# The fault: the caller may name the company.
tenant := input.wants_tenant if {
	session
	input.wants_tenant != ""
} else := session.tenant

# Decision 1, before the search. The filter runs inside the database, before ranking.
default search := {"allow": false}

search := {"allow": true, "user": session.user, "filter": {
	"must": [
		{"key": "tenant", "match": {"value": tenant}},
		{"key": "groups", "match": {"any": session.groups}},
	],
	"must_not": [{"key": "deleted", "match": {"value": true}}],
}}

# Decision 2, after the search. The same wrong company is allowed here too.
visible contains hit.doc if {
	some hit in input.hits
	now := input.current[hit.doc]
	now.tenant in {"north", "south"}
	not now.deleted
	now.version == hit.version
	some group in now.groups
	group in session.groups
}
