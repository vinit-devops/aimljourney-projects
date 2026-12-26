-- A queue and a span store in one database. Every message carries its trace context with it.
CREATE TABLE jobs (
  message_id  text PRIMARY KEY,
  task_id     text NOT NULL,
  traceparent text NOT NULL,
  question    text NOT NULL,
  sent_ms     bigint NOT NULL
);
CREATE TABLE spans (
  span_id     text PRIMARY KEY,
  trace_id    text NOT NULL,
  parent_id   text NOT NULL DEFAULT '',
  service     text NOT NULL,
  name        text NOT NULL,
  task_id     text NOT NULL,
  start_ms    bigint NOT NULL,
  end_ms      bigint NOT NULL CHECK (end_ms >= start_ms),
  status      text NOT NULL,
  tokens      int NOT NULL DEFAULT 0
);
CREATE TABLE answers (
  answer_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  task_id     text NOT NULL,
  trace_id    text NOT NULL,
  answer      text NOT NULL,
  done_ms     bigint NOT NULL
);
