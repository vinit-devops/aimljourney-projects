# 1. One interface for every model

Date: 2026-12-27

## Status

Accepted

## Context

The office may change its cloud provider, and prices change often. Staff should not notice.

## Decision

All tools ask the gateway. It offers the names "general" and "case-notes" and hides which model answers.

## Consequences

The gateway is one more thing to look after, and if it stops, everything stops.

Checked by: a general question is answered while the cloud is down

We would change this if: the office needs a feature that only one provider has.
