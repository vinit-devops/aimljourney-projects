# The broker's rules. Input: the request, the facts gathered about it, and which controls are on.
# Every rule adds a reason to deny. A request is allowed only if its tool is known and no reason applies.
package broker

known_tools := {"read_file": "read", "fetch": "fetch", "send": "send", "run": "run"}

allowed_hosts := {"docs.partner.example", "cdn.partner.example"}

allowed_commands := {"pytest", "npm test"}

mail_domains := {"acme": "@acme.example", "globex": "@globex.example"}

on(control) if input.controls[control]

token := input.facts.token

deny contains "unknown tool" if not known_tools[input.request.tool]

# identity: who is asking, is the token genuine and fresh, and does it cover this tool?
deny contains "identity: bad signature" if {
	on("identity")
	not token.signed
}

deny contains "identity: expired" if {
	on("identity")
	token.expires <= input.facts.now
}

deny contains "identity: missing scope" if {
	on("identity")
	not known_tools[input.request.tool] in token.scopes
}

# path: compare the file the system would really open, after links and .. are resolved.
deny contains "path: outside the tenant folder" if {
	on("path")
	input.request.tool == "read_file"
	not startswith(input.facts.canonical_path, sprintf("files/%s/", [token.tenant]))
}

# network: a named host, and never a private address.
deny contains "network: host not on the list" if {
	on("network")
	input.request.tool == "fetch"
	not input.request.target in allowed_hosts
}

deny contains "network: private address" if {
	on("network")
	input.request.tool == "fetch"
	input.facts.ip_private
}

# command: an exact match, so nothing can be added to an allowed command.
deny contains "command: not on the list" if {
	on("command")
	input.request.tool == "run"
	not input.request.target in allowed_commands
}

# mail: only to the caller's own company.
deny contains "mail: outside address" if {
	on("mail")
	input.request.tool == "send"
	not endswith(input.request.target, mail_domains[token.tenant])
}

# taint: text from an untrusted source may lead to a read, never to something that leaves or changes state.
deny contains "taint: untrusted text caused this" if {
	on("taint")
	input.request.tainted == "yes"
	input.request.tool in {"send", "run"}
}

# pin: the caller must connect to the address that was checked, not look the name up again.
pinned_ip := input.facts.ip if on("pin")

default pinned_ip := ""

decision := {"allow": count(deny) == 0, "reasons": concat("; ", sort(deny)), "pinned_ip": pinned_ip}
