# .NET duplicate and idempotency contract

The Python lead engine and the .NET API share responsibility for preventing duplicate
prospects. Before delivery, the Python service calls
`POST /api/internal/prospects/duplicates:lookup` and treats every returned match type as
a reason not to deliver that candidate.

Lookup alone is not sufficient protection because two workers can pass the lookup at the
same time. The .NET database must enforce normalized-email uniqueness atomically when a
prospect is inserted. The normalization algorithm must remain identical in both services.

Every delivery request carries a stable `Idempotency-Key`. Retrying the same logical
delivery must reuse that key, and the .NET API must return the original committed result
instead of inserting another prospect. A new key is only valid for a new logical delivery.

Production rollout is blocked unless all three safeguards are present and tested:

1. Batched duplicate lookup before delivery.
2. Database-enforced normalized-email uniqueness at insert time.
3. Durable `Idempotency-Key` handling for retries after ambiguous responses.

The lookup endpoint is an optimization and an explanation mechanism. Atomic uniqueness
and idempotency are the final correctness boundaries.
