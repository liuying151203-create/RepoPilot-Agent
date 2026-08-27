# RepoPilot Repository Intelligence Extraction Plan

## Decision

Extract Repository Intelligence as a small, independently versioned service and
keep OpenHands as the first thin integration. Do not move code immediately. First
freeze the current behavior with characterization tests, introduce a stable
repository identity, then move one local-only vertical slice behind a client
interface.

The intended product boundary is:

```text
OpenHands / OpenCode / Pi / SWE-agent
             |
       thin host adapter
             |
       REST (first) / MCP (optional)
             |
       RepoPilot server
      /       |        \
 local map  Sourcebot  Potpie
```

REST is the initial contract because the existing OpenHands UI and server already
use HTTP-shaped models and because indexing is a long-running lifecycle, not just
a collection of synchronous tools. MCP can later expose the four query operations
for hosts that support it, while repository registration, credentials, indexing,
progress, cancellation, and administration remain server APIs.

## Evidence from the Current Tree

The repository is an imported OpenHands SDK snapshot with an unrelated Git
history. `git merge-base main upstream/main` returns no common ancestor. The
current feature work is 43 files and about 5,420 added lines after the import
root. Therefore this repository must not directly merge `upstream/main`.

Current responsibilities are distributed as follows:

| Current location | Responsibility | Target |
| --- | --- | --- |
| `openhands-tools/.../repository_intelligence/models.py` | Pydantic commands, results, provider and task status | Portable contracts |
| `.../service.py` | Repository identity, persisted state, local scan, search, context and impact orchestration | Core application service |
| `.../adapters.py` | Sourcebot HTTP/snapshot management and Potpie CLI/daemon calls | Provider adapters |
| `.../definition.py`, `impl.py` | OpenHands Action, Observation, ToolDefinition and executor | OpenHands adapter only |
| `openhands-sdk/.../repopilot_agent.py` | Prompt policy and tool injection | OpenHands adapter only |
| `agent-server/.../router.py` | REST routes and OpenHands secret storage | Split into generic API plus OpenHands configuration adapter |
| `agent-server/.../task_manager.py` | Persistent async index jobs, retry, progress and cancellation | Generic server job service |
| `conversation_service.py` changes | Automatic tool injection into OpenHands agents | OpenHands integration policy |
| `evaluation/` | A/B agent runner, tests, latency, tokens, cost and tool calls | Separate evaluation package |

The portable code already has a good starting boundary: `models.py` depends only
on Pydantic, and most of `service.py`, `adapters.py`, and `task_manager.py` depends
only on Python, Pydantic, HTTPX and Git/subprocesses. The OpenHands-specific code
is concentrated in tool definitions, agent registration, conversation injection,
FastAPI application state, and the OpenHands secret store.

## Important Design Findings

### 1. Repository identity is inconsistent

`RepositoryIntelligenceService._repository_identity()` uses Git's absolute common
directory. This is the correct direction for sharing intelligence across multiple
conversation worktrees. However:

- the local index key uses the common-dir identity;
- Sourcebot snapshot keys use the resolved workspace path;
- Sourcebot queries are scoped only by `repository.name`;
- Potpie baseline keys use the resolved workspace path;
- Potpie graph entity keys use a slug derived only from `repository.name`.

Two worktrees of one repository can therefore build duplicate provider indexes,
while unrelated repositories with the same directory name can collide in queries
or graph keys.

Introduce two explicit identifiers before extraction:

- `repository_id`: stable across conversations and worktrees, derived from the
  canonical remote URL when available, otherwise a hash of Git common-dir;
- `workspace_id`: identifies the concrete checkout/worktree and revision used by
  an agent execution.

All state, provider registrations, logs, and API calls must carry
`repository_id`. Only file reads and diff operations need `workspace_id` or a
server-side workspace path.

### 2. The capability model is useful but provider selection is closed

The three levels (`repository_map`, `code_search`, `context_graph`) provide a good
degradation model. Keep those user-facing capabilities, but replace fixed
`Literal["local", "sourcebot", "potpie"]` branching with provider protocols and a
registry. A provider advertises capabilities and lifecycle support; application
logic selects it without importing a named implementation.

### 3. Core queries silently hide provider failures

Search and context code catches broad exceptions and may report a provider as
used before its call succeeds. This makes demos look resilient but prevents useful
operations and evaluation from distinguishing fallback from successful retrieval.

Return structured provider attempts with `attempted`, `succeeded`, `latency_ms`,
`result_count`, and a sanitized error category. A query may still fall back, but
the result and metrics must say so.

### 4. The local index is a baseline, not yet a language intelligence engine

Python gets AST-based symbols and imports. Other configured languages use regex
fallbacks. Search is term overlap over symbol names and paths. This is appropriate
for an inexpensive tier, but it should be described and evaluated as a repository
map rather than semantic code search.

Keep this tier small. Later language support should be individual parsers behind a
`LanguageAnalyzer` protocol, with fixtures for Python, TypeScript and Java before
adding more suffixes.

### 5. The server boundary does not exist yet

Every OpenHands tool execution constructs `RepositoryIntelligenceService` in the
agent process and relies on shared filesystem state and environment variables.
The current FastAPI routes expose administration and queries, but tools bypass
those routes. This prevents independent deployment and makes every host inherit
Sourcebot/Potpie process assumptions.

The first adapter change should make the OpenHands executor depend on a
`RepositoryIntelligenceClient` protocol. Provide:

- an in-process client for compatibility and fast unit tests;
- an HTTP client for the independent server;
- a feature flag/config value selecting the client.

### 6. Provider operations assume one host

Sourcebot writes its connection config and creates local Git snapshots. Potpie is
invoked as a CLI, and its daemon URL is intentionally restricted to loopback HTTP.
This is safe for a colocated service but not a remote provider architecture.

For the first deployment, colocate RepoPilot server, Sourcebot, Potpie and indexed
repositories on the same remote host. Do not expose Potpie directly. RepoPilot is
the only public API and owns provider credentials, timeouts and path mapping.

### 7. Automatic injection is too broad for an upstream contribution

The agent server currently injects Repository Intelligence tools into every agent
that supports OpenHands tools. That is useful for a product fork but changes
default behavior globally and is unlikely to be an easy first upstream PR.

Keep explicit `RepoPilotAgent` selection or a configuration flag in this project.
For official OpenHands contributions, first propose a generic external tool/client
extension point, a repository identity utility, or focused compatibility tests.

## Target Repository Layout

Create the independent project later as
`/home/liuying/project/RepoPilot-Context` (a sibling of this repository, never
inside `DVCL`). Suggested minimal layout:

```text
RepoPilot-Context/
  pyproject.toml
  src/repopilot/
    contracts.py
    identity.py
    service.py
    jobs.py
    providers/
      base.py
      local.py
      sourcebot.py
      potpie.py
    server/
      app.py
      routes.py
      settings.py
    clients/
      base.py
      in_process.py
      http.py
  integrations/
    openhands/
    mcp/
  tests/
    contract/
    unit/
    integration/
  evaluation/
```

Avoid creating separate packages for every folder initially. One Python package,
one server process, one SQLite database (or file store during the first slice),
and explicit provider interfaces are enough.

## Initial API Contract

Agent-facing operations:

- `POST /v1/context`: task-focused files, symbols, tests and relationships;
- `POST /v1/search`: indexed code/symbol search;
- `POST /v1/dependencies`: dependency and impact traversal;
- `POST /v1/diff-impact`: changed and potentially impacted files.

Lifecycle operations:

- `POST /v1/repositories`: register canonical repository and workspace metadata;
- `GET /v1/repositories/{repository_id}`: capabilities and provider status;
- `POST /v1/repositories/{repository_id}/index-tasks`;
- `GET /v1/index-tasks/{task_id}`;
- `POST /v1/index-tasks/{task_id}/cancel` and `/retry`;
- `DELETE /v1/repositories/{repository_id}/index`;
- `GET /health` and `GET /ready`.

Do not accept an arbitrary host path on every public query. Registration resolves
and validates the path once, stores the mapping, and returns opaque IDs. This
reduces path confusion and provides a clean future route to Git URL/revision based
registration.

## Safe Extraction Sequence

### Phase 0: Characterize current behavior

Before moving imports, add or preserve tests for:

1. two worktrees share `repository_id` but have different `workspace_id` values;
2. two unrelated repositories with the same directory name do not collide;
3. build local map, restart service, and query the persisted index;
4. provider failure falls back and records the failed attempt;
5. context returns relevant implementation files and tests;
6. diff impact handles add, modify, delete and rename patches;
7. task restart marks interrupted work failed, retry works, and cancellation is
   idempotent at the API boundary.

### Phase 1: Extract contracts and identity

Copy, do not delete, the Pydantic contracts into the new package. Add schema
versioning and JSON golden tests. Implement `RepositoryIdentityResolver` and use
it in local, Sourcebot and Potpie keys. Keep adapters in the OpenHands tree until
contract and identity tests pass independently.

### Phase 2: Extract the local vertical slice

Move the local indexer, persisted state, four query use cases and job lifecycle.
Run it as an independent FastAPI service using only the local provider. Add an
in-process client and an HTTP client that pass the same contract test suite.

This is the first resume-worthy milestone: an agent-neutral repository context
server with deterministic tests and no container dependency.

### Phase 3: Switch OpenHands through a compatibility seam

Change only `RepositoryIntelligenceExecutor` to call the client protocol. Default
to in-process behavior first. Add HTTP mode, then run the existing OpenHands tool,
SDK agent and agent-server tests unchanged. After parity is demonstrated, remove
duplicated core code in a separate commit.

### Phase 4: Move Sourcebot and Potpie providers

Move each provider independently with recorded HTTP/CLI fixtures and opt-in live
tests. Normalize provider result paths to repository-relative paths. Add timeouts,
circuit state, structured failures and provider-specific health checks.

### Phase 5: Add other agent integrations

Implement adapters after the service contract is stable:

- OpenHands: native ToolDefinition adapter plus HTTP client;
- MCP: expose the four read-only query tools;
- OpenCode/Pi: use MCP when supported by the target version, otherwise a small
  native tool adapter calling the same HTTP client;
- SWE-agent: tool/command wrapper returning bounded JSON or concise text.

Each adapter must contain no indexing or ranking logic. Its responsibilities are
workspace registration, argument conversion, result truncation and host-specific
tool metadata only.

## Evaluation Plan

The existing harness is a useful smoke test: it compares task success, test pass
rate, tokens, tool calls, latency and cost. It is not yet enough to claim an agent
improvement because the example set is tiny and provider failures are hidden.

Use four layers of evaluation:

1. **Contract tests**: in-process and HTTP clients produce equivalent validated
   JSON for the same fixtures.
2. **Retrieval tests**: labeled relevant files/symbols/edges; report Recall@K,
   Precision@K, MRR, provider success and context payload size.
3. **Impact tests**: labeled changed/impacted files; report precision/recall and
   false-negative rate, with rename/delete cases.
4. **Agent A/B tasks**: identical model, prompt, limits, initial revision and test
   command; compare baseline agent versus RepoPilot over multiple runs.

Record index build time separately from agent execution. Also report time-to-first
useful-file, unique files opened, repeated searches, tool errors, fallback rate,
patch size, tests passed, total tokens and cost. Store raw event traces and the
exact Git commit for reproducibility.

Start with 10-20 small, hand-audited tasks over 3-5 repositories. Include tasks
where repository intelligence should help (cross-file change, call-chain impact,
test discovery) and negative controls where it should add little value. Do not run
expensive LLM benchmarks until deterministic retrieval and contract tests pass.

## Git and Upstream Strategy

Use this imported repository as a product prototype, not as the branch from which
OpenHands PRs are opened.

- Product work: feature branches in `RepoPilot-Agent`, with small commits and no
  direct merge from the unrelated `upstream/main`.
- Independent service: its own Git repository under
  `/home/liuying/project/RepoPilot-Context`.
- Official OpenHands contribution: create a clean clone/worktree from
  `OpenHands/software-agent-sdk`, create one issue-linked branch, then manually
  port or cherry-pick only the focused adapter/extension change.
- Keep generated provider code, product UI, and broad automatic injection out of
  the first PR.

A good first upstream issue/PR should be independently valuable to OpenHands, such
as a generic repository-context tool extension seam, stable repository identity
across worktrees, or a focused test/fix discovered during this extraction. The PR
should include one problem statement, minimal code, focused tests, documentation
when public API changes, and the required OpenHands co-author trailer.

## Remote Environment Constraints

The target host currently has enough CPU but is under heavy memory/load pressure,
the root filesystem is about 94% full, and the user cannot access the Docker
daemon without administrator action. Therefore:

- do not start Sourcebot or Potpie containers yet;
- do not run broad `make build` or full benchmark suites during peak load;
- begin with the local provider and focused unit tests;
- request an administrator to grant Docker access (or install an approved rootless
  runtime) before provider deployment;
- place all new work under `/home/liuying/project`, never in
  `/home/liuying/project/DVCL`.

## First Implementation Slice

The next code change should be limited to repository identity characterization:

1. add tests demonstrating current same-repository/multiple-worktree behavior and
   same-name/different-repository collision risk;
2. introduce `RepositoryIdentity` with `repository_id`, `workspace_id`, canonical
   remote and revision fields;
3. make local index, Sourcebot snapshot/config keys and Potpie baseline/entity keys
   consume the same `repository_id`;
4. keep public REST and Tool response schemas backward compatible;
5. run only the focused repository intelligence tests.

Stop and review the resulting interface and test evidence before creating or
moving the independent service repository.
