---
title: Pulse API rate limits
tags: [product, pulse, api]
owner: Platform team
updated: 2026-10-11
---
# Pulse API rate limits

## Limits per plan

The Starter plan allows 60 API requests per minute. The Growth plan allows 300 requests per minute. The Scale plan allows 1,200 requests per minute and can request a higher limit through support.

## When you hit the limit

Requests over the limit get HTTP status 429 with a Retry-After header in seconds. Clients should back off exponentially and retry. Repeated bursts over the limit for more than 10 minutes pause the API key for 15 minutes.

## API keys

Each workspace can create up to 5 API keys. Keys can be scoped to read-only access, and can be rotated without downtime.
