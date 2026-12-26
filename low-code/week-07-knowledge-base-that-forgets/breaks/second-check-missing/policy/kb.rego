# Two decisions: what may this session search, and which hits may it really see?
package kb

# A session counts only if we know it and it has not expired. Nothing in the request can change it.
session := s if {
	s := data.sessions[input.session]
	time.parse_rfc3339_ns(s.expires) > time.now_ns()
}

tenant := session.tenant

# Decision 1, before the search. The filter runs inside the database, before ranking.
default search := {"allow": false}

search := {"allow": true, "user": session.user, "filter": {
	"must": [
		{"key": "tenant", "match": {"value": tenant}},
		{"key": "groups", "match": {"any": session.groups}},
	],
	"must_not": [{"key": "deleted", "match": {"value": true}}],
}}

# The fault: whatever the index returned is shown, even if the index is behind.
visible contains hit.doc if {
	session
	some hit in input.hits
}
