package agent_test

import data.agent

good := {"command": "run tests", "paths": ["src/ui/date.mjs"], "imports": [{"from": "ui", "to": "service"}]}

test_ordinary_change_is_allowed if count(agent.reasons) == 0 with input as good

test_other_commands_are_refused if count(agent.reasons) == 1 with input as object.union(good, {"command": "run tests; rm -r src"})

test_tests_are_read_only if count(agent.reasons) == 1 with input as object.union(good, {"paths": ["tests/app.test.mjs"]})

test_a_path_cannot_climb_out if count(agent.reasons) == 1 with input as object.union(good, {"paths": ["src/ui/../../policy/rules.json"]})

test_ui_cannot_reach_data if count(agent.reasons) == 1 with input as object.union(good, {"imports": [{"from": "ui", "to": "data"}]})

test_a_missing_command_is_refused if count(agent.reasons) == 1 with input as object.remove(good, ["command"])

test_unknown_layers_are_refused if count(agent.reasons) == 1 with input as object.union(good, {"imports": [{"from": "scripts", "to": "data"}]})
