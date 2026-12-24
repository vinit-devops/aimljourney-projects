# ADR 1: When to use a skill, a tool or a remote agent

**Status:** accepted for the data team at Pinecroft Goods (an invented company)

## Context

The CSV check is useful in three places. Our own agents need it while they work. Other teams' agents want to call it. And the warehouse wants to hand over a file and get an answer, even if someone has to ask them a question first. We could offer it as a skill, as an MCP tool or as an agent that speaks the Agent2Agent (A2A) protocol.

## Decision

- **Skill** when our agent does the work itself and needs to know how. The steps, the script and the advice travel together in one folder.
- **MCP tool** when the caller already knows every input and wants one result. The tool has a schema and either returns or fails.
- **A2A agent** when the other side owns the work: it may take time, ask a question, or be run by a team whose internals we shouldn't depend on.

For the CSV check we ship the skill, and the data review agent uses that same skill internally. We add the MCP tool only for callers that can always name the key column.

## Options we rejected

- **A2A for everything.** Every caller would need to store task ids, poll and handle unanswered questions, even for a check that takes milliseconds.
- **MCP tool for everything.** The warehouse often doesn't know which column is the key. A tool can only return an error, so the conversation would end up in every caller.
- **Skill only.** Teams on other platforms would have to run our script with access to their files.

## Consequences

One script serves all three, so a fix lands everywhere. There are three interfaces to test. The remote agent sees whole files, which needs a data agreement that the skill does not.

## Reopen this when

More than a quarter of tool calls fail because the key is missing, or a caller needs results while a large file is still being read.
