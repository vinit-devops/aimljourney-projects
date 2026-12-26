# What the coding agent may do. Anything that is not listed in rules.json is refused.
package agent

reasons contains sprintf("command not allowed: %s", [command]) if not command in data.rules.commands

command := object.get(input, "command", "none given")

reasons contains sprintf("may not change %s", [path]) if {
	some path in input.paths
	not may_write(path)
}

reasons contains sprintf("%s may not import from %s", [edge.from, edge.to]) if {
	some edge in input.imports
	allowed := object.get(data.rules.may_import, edge.from, []) # an unknown layer may import nothing
	not edge.to in allowed
}

may_write(path) if {
	some prefix in data.rules.may_write
	startswith(path, prefix)
	not contains(path, "..")
}
