# What may a proposed query do? Input: the tenant from the login, the model's proposal, templates and approvals.
package query

template := input.templates[input.proposal.template]

params := object.get(input.proposal, "params", {})

# The approval is for exactly this template, these values and this tenant.
fingerprint := crypto.sha256(json.marshal({"template": input.proposal.template, "params": params, "tenant": input.tenant}))

approved if {
	some approval in input.approvals
	approval.fingerprint == fingerprint
}

deny contains "not one of our templates" if not template

deny contains sprintf("value missing: %s", [name]) if {
	some name, _ in template.params
	not has(name)
}

deny contains sprintf("value not expected: %s", [name]) if {
	some name, _ in params
	template
	not template.params[name]
}

deny contains sprintf("value not allowed: %s", [name]) if {
	some name, rule in template.params
	has(name)
	not fits(params[name], rule)
}

has(name) if _ = params[name]

fits(value, rule) if value in rule.one_of

fits(value, rule) if regex.match(rule.pattern, value)

fits(value, rule) if {
	is_number(value)
	value >= rule.min
	value <= rule.max
}

default action := "refuse"

action := "run" if {
	count(deny) == 0
	not needs_person
}

action := "ask a person" if {
	count(deny) == 0
	needs_person
}

needs_person if {
	template.private
	not approved
}

decision := {"action": action, "reasons": concat("; ", sort(deny)), "fingerprint": fingerprint}
