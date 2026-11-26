# Architecture

Human UI → REST routes → shared business services → SQLAlchemy database.
MCP client → MCP tools → restricted REST identity → proposed operations → owner review → the same services → database.

The MCP bridge adapts requests from external clients. No model calls run inside the application. The agent identity can read records and submit proposals but cannot directly mutate records or approve changes.

Each proposal is one transaction. Records, approval state, and audits commit together. SQLAlchemy version counters reject lost updates. PostgreSQL approval paths additionally use row-level locks; the test suite also runs against disposable PostgreSQL. A workspace-wide advisory transaction lock serializes writes to prevent dependency write skew across records. Local tests do not claim hosted verification.

UI and MCP paths share schema validation, project boundaries, dependencies, and decimal calculations. Reads include record versions. The UI strips derived cost totals before edits.

Validated JSON envelopes support rapid initial iteration. Services enforce reference integrity; direct database writes are unsupported. Dedicated tables are a future migration when scale or domain constraints justify them.

Stdio and Streamable HTTP use the same tool registry and private agent REST identity. The standalone HTTP listener supports an owner-bound OAuth client over Secure MCP Tunnel or direct HTTPS, and a separate token for loopback protocol testing. OAuth identity authorization is separate from the restricted REST agent role. See the README for account authorization and the live read, propose, approve, and read-back check.

Production uses a non-root container with private REST/MCP listeners behind nginx, managed PostgreSQL, explicit migrations and an HTTPS frontend served from the same origin. Owner bearer sessions have server-side revocation rows; login throttling is shared in the database. See `production.md`.
