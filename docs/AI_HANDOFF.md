# RepoPilot-Agent Development Handoff

## Purpose

RepoPilot-Agent is a repository-aware coding-agent prototype built on the
OpenHands Software Agent SDK. Its application scenario is sustained maintenance
of an existing codebase across tasks and conversations: locating relevant code,
understanding dependencies, editing in an isolated workspace, validating the
change, and carrying durable project knowledge forward.

The project is intended to support:

- hands-on study of coding-agent architecture;
- a demonstrable portfolio project for AI engineering interviews;
- reusable repository-context integrations for multiple agent harnesses; and
- focused upstream contributions to OpenHands and related projects.

## Repository status

This repository contains a copy of the OpenHands Software Agent SDK monorepo
plus RepoPilot-specific changes. It should be treated as the complete OpenHands
integration prototype, not as the long-term home of a harness-independent
repository-context service.

At the time this document was created:

- the default branch is `main`;
- the integration baseline is commit `2435138`;
- the repository includes OpenHands SDK, tools, workspace, and agent-server
  packages; and
- RepoPilot-specific functionality is concentrated in repository-intelligence
  tools, agent configuration, agent-server routes, evaluation code, and tests.

Before continuing work, verify these statements against the current Git state.

## Implemented RepoPilot capabilities

### Repository intelligence

- Worktree-aware repository identity based on Git common-dir.
- Persistent repository index and runtime state.
- Local code indexing and search.
- Sourcebot adapter for code search and navigation.
- Potpie adapter for graph-oriented repository context.
- Tiered provider selection and graceful fallback.
- Repository context, dependency, search, graph, and diff-analysis operations.

Relevant implementation areas include:

- `openhands-tools/openhands/tools/repository_intelligence/`
- `openhands-agent-server/openhands/agent_server/repository_intelligence/`

### OpenHands integration

- `RepoPilotAgent` profile and prompt guidance.
- Injection of repository-intelligence tools into the OpenHands agent.
- Agent-server endpoints for repository-intelligence lifecycle operations.
- Canvas/server integration for repository settings and indexing state.

The current RepoPilot agent specialization primarily composes OpenHands with a
prompt and additional tools. The underlying control loop remains the OpenHands
agent loop. Do not describe this as a newly invented planning algorithm.

### Evaluation

- Basic-agent and RepoPilot-agent comparison.
- Separate temporary workspaces for evaluation runs.
- Test result, duration, token, cost, and tool-call reporting.

Relevant implementation areas include `evaluation/` and `tests/evaluation/`.

## Agreed architecture direction

Do not continue expanding harness-independent business logic inside OpenHands
packages. Extract it into a separate project tentatively named
`RepoPilot-Context`.

The intended boundaries are:

```text
RepoPilot Context Core       business boundary
RepoPilot Context Server     deployment boundary
Harness adapters             integration boundary
OpenHands/Pi/OpenCode/mini-SWE-agent
                              execution boundary
```

The context core must not import OpenHands. It should expose the same behavior
through an in-process Python client and remote transports.

Proposed structure:

```text
RepoPilot-Context/
├── src/repopilot_context/
│   ├── domain/
│   ├── providers/
│   ├── services/
│   ├── memory/
│   ├── server/
│   ├── mcp/
│   ├── cli/
│   └── client/
├── adapters/
│   ├── openhands/
│   ├── pi/
│   ├── opencode/
│   └── mini_swe/
├── evaluation/
└── tests/
```

## Responsibilities

### RepoPilot Context Core owns

- repository identity and snapshot identity;
- provider contracts and provider orchestration;
- local, Sourcebot, and Potpie providers;
- context provenance, freshness, deduplication, and fallback;
- durable project-memory models and validation; and
- provider and retrieval telemetry.

### Harness adapters own

- discovering the active harness workspace;
- binding a harness session to a repository and snapshot;
- exposing RepoPilot operations as native tools or commands;
- converting results into harness-specific schemas; and
- notifying the context service when the workspace becomes dirty.

### Agent harnesses continue to own

- model calls and the agent loop;
- conversation history;
- code editing and shell execution;
- approval and sandbox policies;
- workspace/container lifecycle; and
- final patch validation.

The context service should return evidence. It should not edit source code or
execute arbitrary shell commands on behalf of an agent.

## Initial domain contracts

Define these contracts before moving provider implementations:

### `RepositoryIdentity`

- `repository_id`
- `git_common_dir`
- normalized remote identity, when available

### `RepositorySnapshot`

- `snapshot_id`
- `repository_id`
- `head_sha`
- `dirty_hash`
- parser/index schema version
- provider versions
- creation and indexing timestamps

### `ContextItem`

- file path and optional symbol/line range
- relevance reason
- provider and source evidence
- revision/snapshot
- confidence and freshness

### `ProjectMemory`

- type: decision, convention, failure, or task result
- repository and optional path/module scope
- evidence source
- confidence
- creation/update timestamps
- invalidation condition

Permanent memory writes should be proposed by the agent and validated before
commit. Do not persist raw conversation transcripts as project memory.

## Provider roles

### Local provider

- Read the active worktree and dirty overlay.
- Supply deterministic fallback search and basic structure.
- Detect differences between the indexed snapshot and active files.

### Sourcebot provider

- High-recall full-text and regular-expression search.
- Cross-repository and cross-branch navigation.
- Definition/reference-oriented evidence where available.

### Potpie provider

- Context-graph traversal.
- Higher-level component and dependency relationships.
- Durable engineering knowledge and decisions where available.

RepoPilot should orchestrate these providers rather than reimplement their
complete search or graph engines.

## Extraction plan

Proceed in small, reviewable steps:

1. Inventory OpenHands upstream files versus RepoPilot-specific changes.
2. Define provider-neutral domain models and `RepositoryContextProvider`.
3. Add fake-provider contract tests with no model or external service.
4. Extract repository identity and snapshot calculation.
5. Extract the local provider.
6. Extract Sourcebot and Potpie providers behind the same contract.
7. Add in-process Python client behavior.
8. Add REST/OpenAPI and CLI transports.
9. Add an MCP transport for compatible harnesses.
10. Replace the current OpenHands implementation with a thin client adapter.

Do not start by moving every file. Do not make large OpenHands control-loop or
Canvas changes during extraction.

## Testing strategy

Use a staged test pyramid to control cost:

- Every commit: unit tests, provider contract tests, snapshot/freshness tests,
  fake providers, and a small fixture repository; no real model calls.
- Pull request: two or three bounded agent smoke tasks.
- Scheduled evaluation: approximately ten project-specific tasks comparing a
  basic agent with the full RepoPilot configuration.
- Release evidence: repeated runs, targeted provider ablations, and a selected
  external benchmark subset.

Track at least:

- task/test success;
- file and symbol recall;
- stale-context detection;
- token usage and cost;
- wall time and agent steps;
- provider errors and fallback rate; and
- incorrect or expired memory usage.

Pin the repository commit, model configuration, prompts, container image,
provider versions, and budgets for comparative runs.

## Remote development guidance

- Keep Git mirrors, immutable snapshots, and writable agent worktrees separate.
- Run Sourcebot and Potpie as long-lived private services.
- Bind databases and provider daemons to a private network or loopback.
- Never commit API keys, tokens, passwords, private hostnames, or SSH details.
- Pin service/container versions for evaluation runs.
- Check disk, memory, swap, and Docker storage before starting index services.

## Immediate next task

The next development task is analysis and extraction planning, not a broad
refactor.

The next agent should:

1. Read this file, `README.md`, the root `AGENTS.md`, and package-specific
   `AGENTS.md` files for any code it inspects.
2. Run `git status`, identify the current commit, and inspect recent history.
3. Produce a verified inventory of RepoPilot-specific files and their OpenHands
   dependencies.
4. Propose the smallest provider-neutral domain and provider contract.
5. Identify the first files/tests that can be extracted without behavior
   changes.
6. Stop for review before moving or deleting large groups of files.

Do not expose secrets, modify unrelated OpenHands code, deploy heavyweight
services, or perform destructive Git operations as part of this first task.
