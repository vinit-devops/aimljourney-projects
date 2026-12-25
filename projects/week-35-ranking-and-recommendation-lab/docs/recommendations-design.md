# Reference design: "you may also like"

One possible answer to the question "Design recommendations for the home page and item pages." Write your own before you read it.

## Scope and numbers

Example numbers for an invented company: 5 million active people a month, 2 million items, 1,000 page views a second at peak. The block should load within 150 ms at p95 and must never hold up the page.

Goal: courses that people finish. Clicks are easier to count and reward misleading titles, so they are only a supporting measure.

## Main design

```mermaid
flowchart LR
  views[View events] --> batch[Nightly job<br>related items]
  views --> recent[Recent views<br>per person, 30 days]
  batch --> table[(Item to 100 related items)]
  page[Page] --> api[Recommendation API]
  recent --> api
  table --> api
  popular[(Popular per category)] --> api
  api --> rank[Rank, remove what was seen]
  rank --> variety[Variety and rules]
  variety --> page
```

Most of the work happens at night. For each item the job stores the 100 items viewed by the same people, corrected for popularity. A request reads the last few views, collects the related items, ranks them and spreads them over topics. The lookup is cheap and the results are at most a day old, although a person's own latest view counts at once.

## Cold start

| Who is new | What we show |
| --- | --- |
| A person | Popular items in the category they are looking at |
| An item | Items with similar text, until 50 people have viewed it |
| Both | Popular items plus one slot reserved for new ones |

The reserved slot costs a few clicks and buys information. Without it, a new item is never shown, so it never collects the views that would get it shown.

## Risks

- **Feedback loop.** We learn from what we showed. Store the position and the reason with every impression, and give a small share of traffic a random order.
- **Privacy.** Views reveal interests such as health or money trouble. Keep raw events for 30 days, leave sensitive categories out, offer an off switch, and honour deletion in the nightly job.
- **Sameness.** Related items cluster. Measure how many topics a list covers and accept a small loss in clicks if people come back more often.

## How we know it works

Split by time offline: learn from the past and predict the future. A random split lets the model see tomorrow. Online, run an experiment for at least two full weeks, because novelty wears off. If the block fails, the page shows popular items from a cache.

## What we decided against

- **One neural model for everything, on day one.** The table is easy to explain and gives a baseline that a model has to beat.
- **Computing related items on every request.** It adds load and delay, and the answer rarely changes within a day.
