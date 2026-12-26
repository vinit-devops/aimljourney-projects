# Who may ask, and which documents may be searched for them. The platform calls this before any search.
package access

user := data.users[input.user]

default allow := false

allow if user.role in {"employee", "hr"}

levels := {"employee": ["normal"], "hr": ["normal", "confidential"]}

decision := {"allow": true, "tenant": user.tenant, "levels": levels[user.role]} if allow

decision := {"allow": false, "tenant": "", "levels": []} if not allow
