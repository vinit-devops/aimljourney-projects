# Follow an agent live without missing a step

**Week 34: Real-time agent events and observability**

## The problem

An assistant books rooms and writes reports, and people watch its steps live. Ana's train went through a tunnel. When her page came back, it showed only new steps, so she never saw that a booking had failed once. Ben opened an old report that began in the middle, and nothing told him so. After a crash, the whole history was gone.

A good result is a live view that continues where it stopped, says what is missing, shows people only their own runs and has its history back after the server process dies.

## What you will learn

- Continue from the last event a viewer has seen.
- Limit the history, and be honest about the gap.
- Give each person the smallest rights that work.
- Find a task that a dead worker left behind.
- Tell a killed process from a power cut, and say what each can cost.

## Architecture

```mermaid
flowchart LR
  A[Agent] -- may only add --> S[(Redis stream<br/>for each run)]
  S -- after event 4 --> V1[Ana: only<br/>the booking]
  S -- after event 2 --> V2[Ben: both runs,<br/>gap 3 to 6]
  X[Cal] -. refused .- S
  T[(Tasks)] --> W1[Worker 1 dies] -. takeover .-> W2[Worker 2]
  S --> F[(File on disk)]
```

Each event has a number that only goes up. The viewer remembers the last number it showed, and asks for everything after it.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Streams that keep events | Redis Pub/Sub | A missed message doesn't matter, like a typing indicator. Pub/Sub forgets at once. |
| Keep the newest events | Keep everything | Rules require a full record. Then copy it to cheaper storage. |
| Viewers read by number | Consumer group | Work that exactly one worker should do. A group shares events out, so two viewers would each see only some. |
| Redis | Kafka, as in week 31 | Many teams read the same events, and you keep them for weeks. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Redis](https://redis.io/docs/latest/develop/data-types/streams/) | 7.4.12 | RSALv2 or SSPLv1 (source-available, not open source) | Events, access rules and tasks |

Node.js runs the checks. [Valkey](https://valkey.io/topics/streams-intro/) is an open-source relative of Redis that also has streams. We didn't test this lab with it.

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-34-follow             # shows what would be downloaded
sh low-code/lab.sh setup week-34-follow --download  # downloads it, about 124 MB
```

## Run it

```sh
sh low-code/lab.sh check week-34-follow
```

Read `steps.txt` first. Results are in `low-code/.lab/week-34-follow-agent-runs-without-gaps/out/`, with one answer on each line.

1. Open `ana-1.jsonl` and `ana-2.jsonl`. Ana got events 1 to 4, lost the connection, and then got 5 to 12.
2. Open `ben.jsonl`. He last saw event 2 of the report. The second line says that 12 events were added and that the oldest one still there is 7:

| Ben has seen | First event still there | Gone |
| --- | --- | --- |
| 1 and 2 | 7 | 3 to 6 |

Redis answers his request with event 7 and doesn't mention a gap. The page must compare the numbers and tell him.

3. Open `refused.txt`. Cal may not read the booking. Ana may not read the report, and she may not add "Yes, book the big room too" to a history that the agent trusts.
4. Open `workers.jsonl`. Worker 1 took three tasks and confirmed two. The third stays on its list until worker 2 takes it over.
5. Compare `before.jsonl` and `after.jsonl`. The server was killed in between.

| File | What it is |
| --- | --- |
| `redis.conf` | How the server saves its data |
| `redis/1-people.redis` | Who may do what |
| `redis/2-…` to `9-…` | What the agent, viewers and workers do |
| `checks.json` | The checks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-34-follow`. `git checkout low-code/week-34-follow-agent-runs-without-gaps` puts the originals back.

### 1. Keep everything

Remove `MAXLEN 6` from every line of `redis/4-agent-goes-on.redis`.

**Done when:** Ben gets events 3 to 12, and only the check about missing events fails. Work out how many events 1,000 runs of 500 steps would keep, and choose a limit.

### 2. Forget the last number

In `redis/5-ana-returns.redis`, change `4-0` to `3-0`, as if her page had saved the number too early.

**Done when:** you have found the event that Ana gets twice. Say when a page should save the number, before or after it shows the event, and which mistake you would rather have.

### 3. Take over too early

In `redis/8-workers.redis`, move the `XAUTOCLAIM` line above the first `XACK`.

**Done when:** you have seen worker 2 receive all three tasks while worker 1 is still busy. Then change its first `0` to `60000`, and it receives nothing. That number is the milliseconds a task must have been idle. Say how you would choose it, and why "send the invitation" needs protection against running twice anyway.

### 4. Save less often

In `redis.conf`, set `appendfsync` to `no`.

**Done when:** all checks still pass after the process was killed, and you can explain why. Killing the program doesn't erase what it already handed to the operating system. Losing power does. Say which of the two this lab tests, and which one your users would notice.

## Failure modes

```sh
sh low-code/lab.sh break week-34-follow only-what-is-new
sh low-code/lab.sh break week-34-follow viewers-may-write
sh low-code/lab.sh break week-34-follow nothing-is-saved
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `only-what-is-new` | After the tunnel, the page asks only for new events. Eight events are missing, and the page looks fine. | The count of events, from 1 to 12 |
| `viewers-may-write` | Ana can add an approval to the run | The check on the history |
| `nothing-is-saved` | Everything is only in memory. After the restart, the server is healthy and empty. | The comparison before and after |

## Verify your work

- `sh low-code/lab.sh check week-34-follow` ends with "all checks passed".
- You can tell a lost connection, a trimmed history and a lost history apart.
- You can say where a viewer's last number is kept, and when it is saved.

## What is real and what is simulated

**Real:** the server, its streams, access rules, takeover and files. The server process is killed without a warning, and we saw the full history again after the restart. We didn't test a power cut, a broken disk or a lost computer.

**Simulated:** the agent, the viewers and the workers. They are files of commands, so nothing happens at the same moment. Event numbers are written by hand to keep the result the same. Normally Redis makes them from the time.

There is one server. If its disk is lost, the history is lost. A real service needs copies on other machines.

> **Two settings are for this lab only.** The users have `nopass`, so any password works, and Redis's own administrator needs none. `protected-mode no` lets other containers connect anyway. This is acceptable here only because nothing outside the lab's closed network can reach the server. In production, give every user a strong password from a secret store, disable or lock down the `default` user, keep protected mode on, use TLS and don't put Redis on a public network. The access rules in `1-people.redis` stay useful, but they protect nothing if anyone can claim to be Ana.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All events are made up.

```sh
sh low-code/lab.sh stop week-34-follow
```

## References

- [Redis: streams](https://redis.io/docs/latest/develop/data-types/streams/)
- [Redis: access control lists](https://redis.io/docs/latest/operate/oss_and_stack/management/security/acl/)
- [Redis: persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)
- [Redis: XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/)
