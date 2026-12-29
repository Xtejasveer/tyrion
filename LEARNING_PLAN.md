# Tyrion — A Complete Learning Plan

A guided, bottom-up roadmap for understanding **every** part of this project: the
LLM client layer, the agent loop, the harness, sessions, context management, the
coding tools, the TUI, the CLI, the evaluation harness, and the CI/release
pipeline.

> **How to use this document.** Work through the phases in order — each one builds
> on the last. For every phase: (1) read the listed files in the order given,
> (2) read the "What to understand" notes here, (3) answer the checkpoint
> questions out loud, (4) do the exercise. The whole source tree is ~5,500 lines,
> so this is very doable in a few focused sittings.

### Roadmap at a glance

Tick each box as you finish a phase (checkpoint questions answered + exercise done).

| ✓ | Phase | Topic | Main files | Est. time |
|---|---|---|---|---|
| [ ] | 0 | Big picture + one request end to end | README, this section | 30 min |
| [ ] | 1 | Vocabulary: messages, events, tools | `tyrion_agent/messages.py`, `events.py`, `tools.py` | 45 min |
| [ ] | 2 | Provider layer (HTTP + SSE streaming) | `tyrion_ai/openai_compatible.py`, `model_limits.py` | 1.5 h |
| [ ] | 3 | **Pure agent loop** (most important) | `tyrion_agent/loop.py`, `tool_history.py` | 1.5 h |
| [ ] | 4 | Harness: state, cancellation, listeners | `tyrion_agent/harness.py` | 45 min |
| [ ] | 5 | The four coding tools | `tyrion_coding/tools.py` | 1 h |
| [ ] | 6 | System prompt, AGENTS.md, skills | `system_prompt.py`, `resources.py`, `skills.py` | 30 min |
| [ ] | 7 | Token accounting + compaction | `context_window.py`, `session.py` | 1 h |
| [ ] | 8 | Session persistence (JSONL tree) | `tyrion_agent/sessions/`, `session_coding.py` | 1 h |
| [ ] | 9 | Provider config + credentials | `provider_config.py`, `provider_catalog.py` | 30 min |
| [ ] | 10 | CLI + TUI | `cli.py`, `rendering.py`, `tui/app.py` | 1.5 h |
| [ ] | 11 | Evaluation harness | `evals/` | 1 h |
| [ ] | 12 | Packaging, CI, release | `pyproject.toml`, `.github/workflows/` | 30 min |
| [ ] | 13 | Tests as executable spec | `tests/` | ongoing |
| [ ] | — | Hands-on milestones (bottom of doc) | — | 2–3 h |

Total ≈ 12–14 hours. A comfortable pace is **one week**:

- **Day 1:** Phases 0–1 (vocabulary).
- **Day 2:** Phases 2–3 (provider + loop — the core engine).
- **Day 3:** Phases 4–5 (harness + tools). Milestone 1.
- **Day 4:** Phases 6–8 (prompt, compaction, sessions).
- **Day 5:** Phases 9–10 (config + UI). Milestones 2–3.
- **Day 6:** Phases 11–12 (evals + shipping). Milestone 4.
- **Day 7:** Milestone 5, then re-read Phase 0's end-to-end trace — it should now
  feel obvious.

Phases 1–4 (`tyrion_agent` + `tyrion_ai`) are the reusable agent engine; Phases
5–10 are the coding app built on top of it. If you're short on time, Phases 0–5
alone give you a solid mental model of how any LLM coding agent works.

---

## 0. The big picture (read this first)

Tyrion is a terminal AI coding agent. You type a request; a language model is
given your message + project context + a set of tools; it reads/edits files and
runs shell commands in a loop until it can answer. It works with any
OpenAI-compatible API (OpenAI, OpenRouter, DeepSeek, Ollama, vLLM).

### The five layers (bottom to top)

```
┌─────────────────────────────────────────────────────────────┐
│ Presentation:  TUI (tui/app.py)   |   one-shot CLI (cli.py)   │   tyrion_coding
├─────────────────────────────────────────────────────────────┤
│ Coding domain: CodingSession, 4 tools, system-prompt builder, │   tyrion_coding
│                token accounting + compaction, session mgmt    │
├─────────────────────────────────────────────────────────────┤
│ Harness:       AgentHarness — state, cancellation, listeners, │   tyrion_agent
│                tool-call repair                               │
├─────────────────────────────────────────────────────────────┤
│ Pure loop:     run_agent_loop — stateless async generator     │   tyrion_agent
│                driving the model↔tool cycle, emits events     │
├─────────────────────────────────────────────────────────────┤
│ Provider:      OpenAICompatibleProvider — SSE streaming,      │   tyrion_ai
│                usage accounting, retry                        │
└─────────────────────────────────────────────────────────────┘
```

The three packages map to the layers:

| Package | Depends on | Responsibility |
|---|---|---|
| `tyrion_ai`    | (nothing internal except agent types) | LLM HTTP/SSE client, model limits, env config |
| `tyrion_agent` | `tyrion_ai` types | Provider-neutral message/event models, pure loop, harness, session storage |
| `tyrion_coding`| both above | Tools, prompts, sessions-on-disk, TUI, CLI — the actual app |

**The central design principle** (borrowed from Mario Zechner's "Pi" agent, see
the README Acknowledgements): a strict split between a *pure, stateless* agent
loop and the *stateful* orchestration/persistence around it. The loop is a
generator you can test with a fake provider and no disk; everything mutable
(transcript, cancellation, files) lives above it.

### One request, end to end

Trace this path once now; you'll revisit each hop in later phases.

1. **TUI** `on_prompt_input_submitted` → `run_agent_loop_worker(text)`
   ([tui/app.py:205](src/tyrion_coding/tui/app.py:205), [:310](src/tyrion_coding/tui/app.py:310)).
2. It may auto-compact first, then calls `session.prompt(text)`
   ([session.py:142](src/tyrion_coding/session.py:142)).
3. `CodingSession` ensures the session is started on disk, then delegates to
   `harness.prompt(text)` ([harness.py:112](src/tyrion_agent/harness.py:112)).
4. The harness appends a `UserMessage`, repairs any dangling tool calls, and runs
   `run_agent_loop(...)` ([loop.py:37](src/tyrion_agent/loop.py:37)).
5. The loop calls `provider.stream_response(...)`
   ([openai_compatible.py:66](src/tyrion_ai/openai_compatible.py:66)), which POSTs
   to `/chat/completions` and parses the SSE stream into events.
6. Events bubble back up: the loop converts provider events → **agent events**,
   the harness notifies listeners (one of them persists to JSONL), and the TUI
   renders them live.
7. If the assistant asked for tool calls, the loop executes each tool, appends a
   `ToolResultMessage`, and loops again. When the assistant stops calling tools,
   the loop ends.

Keep that 7-step list next to you as you read the phases below.

---

## Phase 1 — Shared vocabulary: messages, events, tools, types

**Goal:** learn the data model that every layer speaks. Nothing here *does*
anything; these are the nouns.

**Read in this order:**
1. [types.py](src/tyrion_agent/types.py) — `JSONValue` recursive type alias. Tiny.
2. [messages.py](src/tyrion_agent/messages.py) — the transcript model.
3. [tools.py](src/tyrion_agent/tools.py) — what a tool *is*.
4. [provider_events.py](src/tyrion_agent/provider_events.py) — raw model-stream events.
5. [events.py](src/tyrion_agent/events.py) — higher-level agent events.

**What to understand:**

- **`WireModel`** ([messages.py:14](src/tyrion_agent/messages.py:14)) is a Pydantic
  `BaseModel` with `extra="forbid"` — every wire type rejects unknown fields, so a
  malformed JSONL line or API payload fails loudly.
- **Three message types** form the transcript (`AgentMessage` union, discriminated
  on `role`): `UserMessage`, `AssistantMessage`, `ToolResultMessage`. Note the
  `AssistantMessage` convenience: `content` can be a bare string (normalized to a
  `TextContent` list), and `.text` / `.tool_calls` properties slice the content
  blocks. `stop_reason` is one of `stop | toolUse | error | aborted` — memorize
  these four; the loop branches on them.
- **`AgentTool`** ([tools.py:54](src/tyrion_agent/tools.py:54)) is a frozen
  dataclass: `name`, `description`, JSON-schema `parameters`, and an async
  `execute_fn`. Tools are created by closures (Phase 5) that capture the working
  directory. `AgentToolResult` holds content blocks + optional `details`.
- **Two event vocabularies, and why there are two:**
  - *Provider events* (`provider_events.py`): low-level, what the SSE parser emits
    — `AssistantStartEvent`, `TextDeltaEvent`, `ToolCallStartEvent`,
    `ToolCallDeltaEvent`, `ToolCallEndEvent`, `AssistantDoneEvent`,
    `AssistantErrorEvent`.
  - *Agent events* (`events.py`): the public stream the loop emits —
    `AgentStart/End`, `TurnStart/End`, `MessageStart/Update/End`,
    `ToolExecutionStart/Update/End`. A `MessageUpdateEvent` *wraps* a provider
    event in its `assistant_message_event` field, which is how the UI gets the raw
    text delta while still consuming the agent-level stream.

**Checkpoint questions:**
- Which field distinguishes the three message types in the union? (It's the
  discriminator.) Which distinguishes the event unions?
- When the model streams the text "Hello", which *provider* event carries it, and
  which *agent* event will the loop wrap it in?
- Why does `AssistantMessage` carry a `usage` dict, and who fills it in?

**Exercise:** In a Python REPL (`uv run python`), construct an `AssistantMessage`
from a plain string and from a list containing a `TextContent` and a `ToolCall`;
inspect `.text` and `.tool_calls`.

---

## Phase 2 — The provider layer (`tyrion_ai`)

**Goal:** understand how a provider-neutral request becomes an HTTP streaming call
and how the token-by-token SSE response becomes events.

**Read in this order:**
1. [env.py](src/tyrion_ai/env.py) — `OpenAICompatibleConfig` dataclass + env loader.
2. [http.py](src/tyrion_ai/http.py) — one function: build an `httpx.AsyncClient`
   with the bearer header and timeouts.
3. [model_limits.py](src/tyrion_ai/model_limits.py) — context-window/output limits.
4. [openai_compatible.py](src/tyrion_ai/openai_compatible.py) — **the heart of this
   layer.** Read slowly.
5. [fake.py](src/tyrion_ai/fake.py) — the test double.
6. [provider.py](src/tyrion_agent/provider.py) — the `ModelProvider` Protocol the
   adapter satisfies (lives in `tyrion_agent` because it's the *contract*).

**What to understand — `OpenAICompatibleProvider`:**

- **The contract**: one method, `stream_response(*, model, system, messages, tools,
  signal) -> AsyncIterator[AssistantMessageEvent]`. Everything else is private.
- **`_build_payload`** ([:143](src/tyrion_ai/openai_compatible.py:143)) converts
  Tyrion's message union into OpenAI's `messages` JSON: system prompt first, then
  each message. Note two subtleties: an assistant turn with neither text nor tool
  calls is **skipped** (the API rejects it), and tool-call `arguments` are
  re-serialized to a JSON string (OpenAI's format).
- **`stream_options: {include_usage: true}`** asks the server for real token
  counts. `_include_usage` starts `True`; if the server rejects `stream_options`
  with a 400/422, the flag is flipped off permanently and the request is retried
  without it ([:93–:139](src/tyrion_ai/openai_compatible.py:93)). This is the
  "retries automatically if a provider rejects the usage flag" from the README.
- **`_parse_sse_stream`** ([:220](src/tyrion_ai/openai_compatible.py:220)) is the
  core state machine. It accumulates `text_so_far` and a dict of partial tool
  calls keyed by `index`, emitting `AssistantStart` once, then `TextDelta` /
  `ToolCallStart` / `ToolCallDelta` as chunks arrive, and finally `ToolCallEnd` +
  `AssistantDone`. Watch how it keeps reading *past* `finish_reason` to catch the
  trailing usage-only chunk (which has no `choices`).
- **Cancellation**: checked before the request and on every SSE line — but only
  until `finish_reason` arrives, because after that we're just waiting for the
  usage chunk. A cancel produces an `aborted` message with partial text and
  **drops** incomplete tool calls (their arguments are half-streamed and would be
  invalid to replay) — see `_build_aborted` ([:368](src/tyrion_ai/openai_compatible.py:368)).
- **Empty-response guard** ([:339](src/tyrion_ai/openai_compatible.py:339)): if the
  model produced nothing, emit an error rather than a silent empty message.

**What to understand — `model_limits.py`:**
- Single source of truth for `context_window` and `max_output_tokens`.
- Resolution order: user overrides in `~/.tyrion/models.json` → built-in table →
  `DEFAULT_LIMITS` (128k/4096).
- `canonical_name` normalizes `openai/gpt-4o-2024-08-06` → `gpt-4o` by stripping
  the provider prefix, the `:tag`, and a date suffix. `is_known_model` is what
  drives the "unknown model" warning later.
- Overrides are cached; `reload_overrides()` clears the cache (the test fixture in
  [conftest.py](tests/conftest.py) uses this to stay isolated).

**Checkpoint questions:**
- A provider doesn't support `stream_options`. Walk through exactly what happens on
  the first and second request.
- Two tool calls stream interleaved by `index`. How does the parser keep their
  argument fragments separate?
- You run `llama3:8b` locally with a 4k window but the table says 8k. How do you
  fix the token accounting? (Hint: `~/.tyrion/models.json`.)

**Exercise:** Read [test_openai_provider.py](tests/test_openai_provider.py) and
[test_model_limits.py](tests/test_model_limits.py). They're the executable spec for
this layer — note how `FakeProvider` lets the upper layers be tested without a
network.

---

## Phase 3 — The pure agent loop (`tyrion_agent/loop.py`)

**Goal:** the single most important file. Understand the stateless generator that
drives the whole model↔tool cycle.

**Read:** [loop.py](src/tyrion_agent/loop.py) end to end, then
[tool_history.py](src/tyrion_agent/tool_history.py).

**What to understand:**

- **Signature** ([:37](src/tyrion_agent/loop.py:37)): `run_agent_loop` takes the
  provider, model, system, the **mutable** `messages` list (it *appends* to it),
  tools, optional `prompts` to seed, `max_turns`, and a `signal`. It's an
  `AsyncIterator[AgentEvent]`.
- **The main `while True` loop** ([:87](src/tyrion_agent/loop.py:87)):
  1. Enforce `max_turns`.
  2. `_stream_assistant(...)` — stream one model response, capturing the final
     `AssistantMessage`.
  3. Append it to both `messages` (the live transcript) and `new_messages` (what
     this run added, returned in `AgentEndEvent`).
  4. If `stop_reason` is `error`/`aborted` → end.
  5. Otherwise execute each tool call, appending a `ToolResultMessage` per call.
  6. Emit `TurnEndEvent`. **If there were no tool calls, break** (the model is
     done). If cancelled mid-tools, end without asking for another turn.
- **`_stream_assistant`** ([:159](src/tyrion_agent/loop.py:159)) calls
  `repair_tool_history(messages)` first (defensive: never send the provider a
  transcript with an orphaned tool call), then translates *provider* events into
  *agent* events: `AssistantStart` → `MessageStart`, `AssistantDone` →
  `MessageEnd`, everything else → `MessageUpdate` (wrapping the provider event).
- **`_execute_tool_call`** ([:200](src/tyrion_agent/loop.py:200)): emits
  `ToolExecutionStart`, checks cancellation, looks up the tool by name (unknown →
  error result), runs it, emits `ToolExecutionEnd`, then a `MessageStart/End` pair
  for the `ToolResultMessage`. `_run_tool` catches *all* exceptions and turns them
  into error results — **except** `asyncio.CancelledError`, which it re-raises.
  (This is why the bash tool can `raise RuntimeError(...)` on a non-zero exit: the
  loop converts it into an error tool result the model can see.)
- **`repair_tool_history`** ([tool_history.py](src/tyrion_agent/tool_history.py)):
  pure function — for any assistant tool call with no matching
  `ToolResultMessage`, append a synthetic "tool call interrupted" error result.
  Returns a `RepairedHistory(messages, repairs)`. This is the *read-time* repair;
  the harness does a *transcript-mutating* version (Phase 4).

**Why it's "pure":** it has no disk, no UI, no global state. Its only inputs are
arguments; its only outputs are yielded events and appends to the list you passed
in. That's what makes it trivial to test with `FakeProvider`.

**Checkpoint questions:**
- What are the exactly-two conditions that end the loop normally vs. early?
- Why append to *both* `messages` and `new_messages`? Who reads each?
- A tool raises `ValueError`. What does the model see on its next turn? What if it
  raises `asyncio.CancelledError`?
- Why repair tool history *before* streaming, when the harness already repairs on
  cancel?

**Exercise:** Read [test_loop.py](tests/test_loop.py). Script a two-element
`FakeProvider` (first stream asks for a `read` tool call, second stream answers)
and predict the exact sequence of agent events before running it.

---

## Phase 4 — The harness (`tyrion_agent/harness.py`)

**Goal:** understand the stateful wrapper that frontends actually talk to.

**Read:** [harness.py](src/tyrion_agent/harness.py).

**What to understand:**

- **`AgentHarnessConfig`** ([:31](src/tyrion_agent/harness.py:31)) — a mutable
  (`slots=True`) dataclass holding `provider`, `model`, `system`, `tools`,
  `max_turns`. It's mutable on purpose: `/model` swaps `provider` and `model`
  in place ([commands.py:86](src/tyrion_coding/commands.py:86)).
- **`SimpleCancellationToken`** — a boolean flag with `cancel()` / `is_cancelled()`.
  Satisfies the `CancellationToken` protocol from
  [provider.py](src/tyrion_agent/provider.py).
- **The three entry points:** `prompt(str)` (append a user message and run),
  `prompt_message(msg)` (append any message and run), `continue_()` (run without
  appending — used after resume or interruption). All three guard against
  overlapping runs via `_ensure_not_running`.
- **Event fan-out:** `subscribe(listener)` registers an observer and returns an
  unsubscribe closure. During a run, `_run` both `yield`s each event to the
  consumer (the TUI/CLI) **and** `await self._notify(event)`s every listener.
  Listeners can be sync or async (`isawaitable`). This is how persistence watches
  the stream without being the main consumer — `CodingSession` subscribes
  `_persist_event` ([session.py:91](src/tyrion_coding/session.py:91)).
- **Cancellation + repair** ([:187–:229](src/tyrion_agent/harness.py:187)): each
  run gets a fresh signal. In the `finally`, if cancelled, it calls
  `_repair_interrupted_tools()` and then *replays* `MessageStart/End` for the
  newly-appended repair messages so persistence sees them too. Compare this with
  the loop's read-only `repair_tool_history`: here the repair actually mutates the
  stored transcript.
- **Transcript access:** `messages` returns an immutable tuple snapshot;
  `append_message` / `replace_messages` are used by session restore.

**Checkpoint questions:**
- You hit Escape mid-`bash`. Trace every step from `action_cancel_run`
  ([tui/app.py:199](src/tyrion_coding/tui/app.py:199)) to the synthetic tool result
  landing on disk.
- Why does the harness *replay* message events for repair messages instead of just
  appending them silently?
- What stops two prompts from running at once, and where would you see the error?

---

## Phase 5 — The coding tools (`tyrion_coding/tools.py`)

**Goal:** the four capabilities the agent actually has on your machine.

**Read:** [tools.py](src/tyrion_coding/tools.py).

**What to understand — each tool is a closure over `cwd`:**

- **`read`** ([:66](src/tyrion_coding/tools.py:66)): validates `path`, resolves it
  against cwd, enforces 1-indexed `offset`/`limit`, and caps output at
  `MAX_READ_LINES` (2000) / `MAX_READ_BYTES` (50k). When it truncates it tells the
  model how to continue (`offset=…`). Returns `details` with line counts.
- **`write`** ([:183](src/tyrion_coding/tools.py:183)): creates parent dirs,
  overwrites the file, reports characters written.
- **`edit`** ([:245](src/tyrion_coding/tools.py:245)): takes a list of
  `{oldText, newText}` edits. **Validates all edits before applying any** — each
  `oldText` must appear *exactly once* (0 → "not found", >1 → "must be unique").
  This uniqueness check is the safety mechanism that prevents ambiguous edits. Then
  it applies each replacement once. (Note: the README's tool table describes this
  as "replacing exact text"; the actual parameter is a batch `edits` array.)
- **`bash`** ([:368](src/tyrion_coding/tools.py:368)): the most intricate.
  - Spawns via `asyncio.create_subprocess_shell(..., start_new_session=True)` so it
    has its own **process group** — `_kill_process_group`
    ([:37](src/tyrion_coding/tools.py:37)) can `killpg` the whole tree (background
    children included).
  - Polls every `0.2s` for cancellation and the optional `timeout`, killing the
    group on either.
  - Keeps the **tail** of oversized output (last 2000 lines / 50k bytes) and writes
    the full output to a temp `.log` file it references in the message.
  - On non-zero exit / timeout / cancel it builds an error message and **raises
    `RuntimeError`**, which the loop's `_run_tool` converts into an error tool
    result (so the model still sees stdout). Read the long comment at
    [:482](src/tyrion_coding/tools.py:482) explaining this choice.
- **`create_coding_tools(cwd)`** ([:522](src/tyrion_coding/tools.py:522)) bundles
  all four.

**Checkpoint questions:**
- The model sends an `edit` whose `oldText` occurs twice. What happens, and why is
  failing better than guessing?
- A `bash` command starts a server that forks children, then you cancel. Why does
  `start_new_session=True` matter here?
- Why keep the *tail* of a long command's output rather than the head?

**Exercise:** Read [test_tools.py](tests/test_tools.py). Add a mental test case for
`edit` where the file would be unchanged — find the guard that catches it
([:308](src/tyrion_coding/tools.py:308)).

---

## Phase 6 — System prompt, project context, skills

**Goal:** understand what context the model receives besides the conversation.

**Read in this order:**
1. [prompt_templates.py](src/tyrion_coding/prompt_templates.py) — template load +
   `{{var}}` substitution, with a bundled default.
2. [data/system_prompt.md](src/tyrion_coding/data/system_prompt.md) — the actual
   template shipped in the wheel.
3. [resources.py](src/tyrion_coding/resources.py) — discover `AGENTS.md` up the
   directory tree.
4. [skills.py](src/tyrion_coding/skills.py) — discover/parse `SKILL.md` files.
5. [system_prompt.py](src/tyrion_coding/system_prompt.py) — assemble it all.

**What to understand:**

- **`assemble_system_prompt`** ([system_prompt.py:19](src/tyrion_coding/system_prompt.py:19))
  renders the base template (injecting cwd, OS, and a formatted tool list), then
  appends two optional sections: project instructions from `AGENTS.md`, and a
  `# Skills` section.
- **`walk_project_roots`** ([resources.py:6](src/tyrion_coding/resources.py:6)) walks
  from cwd up to the `.git` root (or filesystem root). `AGENTS.md` files are
  concatenated **closest-last** so the nearest file wins.
- **Skills** are `SKILL.md` files with lightweight YAML-ish frontmatter
  (`name`, `description`) parsed *without* PyYAML
  ([skills.py:16](src/tyrion_coding/skills.py:16)). Search order: global
  `~/.tyrion/skills` → each project root's `.agents/skills` → cwd, later wins
  (dedup by name).
- **Important real-world nuance:** only the **TUI** uses this assembled dynamic
  prompt (it passes `system=None` so `CodingSession` builds it — see
  [cli.py:148](src/tyrion_coding/cli.py:148)). The **one-shot CLI** passes a fixed
  `SYSTEM_PROMPT` constant ([cli.py:33](src/tyrion_coding/cli.py:33)) instead.
  Knowing this difference will save you confusion later.

**Checkpoint questions:**
- You have `AGENTS.md` at the git root and another in a subfolder you launch from.
  Which instructions take precedence in the final prompt, and why?
- Where would you drop a reusable skill so it applies to every project?

---

## Phase 7 — Context accounting & compaction (`tyrion_coding/context_window.py` + `session.py`)

**Goal:** how Tyrion tracks token usage and shrinks history before it overflows.

**Read in this order:**
1. [context_window.py](src/tyrion_coding/context_window.py).
2. The compaction half of [session.py](src/tyrion_coding/session.py:179) (`compact`,
   `needs_compaction`, `_compaction_split`, `COMPACTION_KEEP_MESSAGES`).
3. The tree half of
   [sessions/tree.py](src/tyrion_agent/sessions/tree.py:99) (how a `CompactionEntry`
   rewrites the rebuilt transcript).

**What to understand — token accounting:**
- `estimate_tokens` is a crude `len/4` heuristic
  ([context_window.py:16](src/tyrion_coding/context_window.py:16)).
- `estimate_context_tokens` ([:78](src/tyrion_coding/context_window.py:78)) is
  smarter: it finds the **last assistant reply that carried real API `usage`**
  (`_last_measured_context`) and adds only *estimated* tokens for messages after
  it. So the number is exact up to the last model round-trip and estimated for the
  tail. After a new session or a compaction (no usage yet) everything is estimated.
- `unknown_model_notice` produces the warning shown when the model isn't in the
  limits table.

**What to understand — compaction:**
- `needs_compaction(threshold=0.80)` ([session.py:175](src/tyrion_coding/session.py:175))
  compares `context_tokens()` to `0.80 × context_limit()`. The TUI checks this
  before each run ([tui/app.py:313](src/tyrion_coding/tui/app.py:313)) and
  auto-compacts.
- `_compaction_split` ([session.py:35](src/tyrion_coding/session.py:35)) picks the
  index where the kept tail starts (`len - 6`), then moves it **earlier** if the
  tail would start on a `ToolResultMessage` — otherwise its tool call would be
  summarized away and the provider would reject the orphan.
- `compact()` ([:179](src/tyrion_coding/session.py:179)): rebuilds state from disk,
  serializes the to-be-summarized messages, asks the model (via the provider
  directly, no tools) for a summary, and — only if a non-empty summary comes back —
  appends a `CompactionEntry` recording the summary + the ids it replaced, then
  `resume()`s. If summarization fails it **raises and leaves the transcript
  untouched** (never replace history with nothing).
- On rebuild, `reconstruct_state` ([tree.py:99](src/tyrion_agent/sessions/tree.py:99))
  sees the `CompactionEntry`, drops the replaced messages, and injects the summary
  as a single synthetic `UserMessage` ("System Notification: … has been compacted
  …") ahead of the kept tail. It also strips stale `usage` from kept assistant
  messages (`_without_usage`) because those counts described the pre-compaction
  prompt.

**Checkpoint questions:**
- Why is the token count "exact then estimated" instead of fully estimated?
- Why must the kept tail never begin with a tool result?
- Compaction's summary call fails halfway. What state is the session left in?

**Exercise:** [test_compaction.py](tests/test_compaction.py) and
[test_context_window.py](tests/test_context_window.py) are the spec. Trace one
compaction test from messages-in to rebuilt-transcript-out.

---

## Phase 8 — Session persistence (`tyrion_agent/sessions/` + `session_coding.py`)

**Goal:** the append-only, tree-structured, resumable log.

**Read in this order:**
1. [sessions/entries.py](src/tyrion_agent/sessions/entries.py) — the node types.
2. [sessions/jsonl.py](src/tyrion_agent/sessions/jsonl.py) — the on-disk format.
3. [sessions/tree.py](src/tyrion_agent/sessions/tree.py) — rebuild a branch from
   the flat log.
4. [session.py](src/tyrion_coding/session.py) (the persistence half:
   `start`, `resume`, `_persist_event`).
5. [session_coding.py](src/tyrion_coding/session_coding.py) — list/create sessions,
   derive a human title.

**What to understand:**

- **Entries are a parent-pointer tree, not a flat list.** Each `SessionEntry` has
  `id` + `parent_id`. Types: `SessionInfoEntry` (root metadata),
  `MessageEntry`, `ModelChangeEntry`, `CompactionEntry`, `LabelEntry`,
  `LeafEntry`. Sessions **never rewrite old lines** — a branch is a new child under
  an earlier parent. This enables branching/time-travel/lossless restore.
- **`JsonlSessionStorage`** is one `.jsonl` file per session, append-only. `append`
  writes one `model_dump_json()` line; `read_all` validates each line via a
  `TypeAdapter`.
- **`reconstruct_state`** ([tree.py:85](src/tyrion_agent/sessions/tree.py:85)) finds
  the leaf (latest `LeafEntry`, else last line), walks parent pointers to the root,
  reverses, then replays: metadata entries set fields, `MessageEntry`s become the
  transcript, `CompactionEntry`s rewrite it (Phase 7). Output is a `SessionState`
  with `messages` **and** `message_entry_ids` (parallel arrays — compaction needs
  to know which entry each message came from).
- **`CodingSession.start`** ([session.py:103](src/tyrion_coding/session.py:103)):
  first run writes a `SessionInfoEntry` root and records its id as `_parent_id`;
  resuming loads existing entries and restores the transcript into the harness.
  `_persist_event` ([:152](src/tyrion_coding/session.py:152)) is the subscribed
  listener: on every `MessageEndEvent` it appends a `MessageEntry` whose
  `parent_id` chains to the previous one.
- **`SessionManager`** ([session_coding.py:69](src/tyrion_coding/session_coding.py:69))
  owns `~/.tyrion/sessions/`, creates/opens storages, and `list_sessions()` reads
  each file's state for the resume picker. `first_prompt`
  ([:46](src/tyrion_coding/session_coding.py:46)) derives a chat title by skipping
  small talk ("hi", "thanks", …) to find the first *real* request — read from the
  raw entries so a post-compaction summary doesn't hide the original ask.

**Checkpoint questions:**
- Why store `parent_id` on every entry instead of just appending a flat list?
- After a compaction, how does `reconstruct_state` know which messages to drop?
- Where does the `--resume <id>` flow diverge between CLI and TUI? (See
  [cli.py:91](src/tyrion_coding/cli.py:91) vs
  [tui/app.py:267](src/tyrion_coding/tui/app.py:267).)

---

## Phase 9 — Provider configuration & credentials (`provider_config.py`, `provider_catalog.py`)

**Goal:** how a model name turns into an authenticated client.

**Read in this order:**
1. [provider_catalog.py](src/tyrion_coding/provider_catalog.py) — the known
   providers/models table.
2. [provider_config.py](src/tyrion_coding/provider_config.py) — resolution +
   credential storage.

**What to understand:**
- **`PROVIDER_CATALOG`** maps `openai / openrouter / deepseek / local` to a
  `ProviderMeta` (env key, default base URL, model set). Model limits are pulled
  from the one `model_limits` table so there's no second source of truth.
- **`get_provider_for_model`** ([provider_config.py:67](src/tyrion_coding/provider_config.py:67))
  is the resolver: pick the provider that lists the model (fallback OpenAI);
  resolve the API key from env → saved credentials → OpenAI key → OpenRouter
  fallback; resolve the base URL from `<PREFIX>_BASE_URL` → `OPENAI_BASE_URL` →
  the provider default. `allow_unauthenticated=True` (used by the TUI) lets the app
  start without a key and prompt via `/connect`; the one-shot CLI requires a key.
  There's also convenience auto-routing: default model + only OpenRouter creds →
  switch to `google/gemini-2.5-flash`.
- **Credential storage** ([:30–:51](src/tyrion_coding/provider_config.py:30)):
  `_write_private` opens the file `0o600` *before* writing the secret (no window
  where it's world-readable) and tightens loose permissions left by older
  versions. Stored at `~/.tyrion/credentials.json`.
- **`connect_provider`** saves the key, updates `os.environ`, and returns a live
  client + a default model — this is what the `/connect` modal calls.

**Checkpoint questions:**
- You set only `OPENROUTER_API_KEY` and run `tyrion` with no `--model`. Which model
  and provider do you end up on?
- Why open the credentials file with the mode set before writing, rather than
  `chmod`-ing afterward?

---

## Phase 10 — Presentation: the one-shot CLI and the TUI

**Goal:** how the two frontends drive a `CodingSession` and render events.

### 10a. The CLI + print renderer
**Read:** [cli.py](src/tyrion_coding/cli.py), then
[rendering.py](src/tyrion_coding/rendering.py), [display.py](src/tyrion_coding/display.py).

- `cli.py` is a Typer app. Three modes: `--version`; a prompt argument or piped
  stdin → **one-shot** `_run_agent` (streams events through `PrintRenderer`); an
  interactive TTY with no prompt → `_run_tui`. Note the fixed `SYSTEM_PROMPT` and
  the default model `gpt-4.1-mini`.
- `PrintRenderer` ([rendering.py](src/tyrion_coding/rendering.py)) consumes the same
  agent-event stream the TUI does, printing streamed text, a `▸ tool` line per
  call, and an indented result excerpt.
- `display.py` is pure formatting shared by both frontends: `format_tokens`
  (`41.2K`), `token_bar`, `shorten_home` (`~/project`), `tool_summary` (one-line
  "what is this call doing"), `result_excerpt` (the few lines worth showing).

### 10b. The TUI
**Read in this order:** [tui/app.py](src/tyrion_coding/tui/app.py) (the controller),
then skim [tui/widgets.py](src/tyrion_coding/tui/widgets.py),
[tui/welcome.py](src/tyrion_coding/tui/welcome.py),
[tui/picker.py](src/tyrion_coding/tui/picker.py),
[tui/connect_modal.py](src/tyrion_coding/tui/connect_modal.py),
[tui/styles.py](src/tyrion_coding/tui/styles.py), and
[theme.py](src/tyrion_coding/theme.py).

- **`TyrionApp`** is a Textual `App`. `compose` lays out a scrollable transcript, a
  thinking indicator, the welcome header + prompt box, and a status bar.
- **`run_agent_loop_worker`** ([tui/app.py:310](src/tyrion_coding/tui/app.py:310)) is
  the core: a Textual `@work(exclusive=True)` worker that optionally auto-compacts,
  mounts the user's message, then iterates `session.prompt(text)` and mounts/updates
  widgets per event (stream text into a `MessageWidget`, create a `ToolCallWidget`
  on `ToolExecutionStart`, fill it on `ToolExecutionEnd`).
- **Slash commands** are dispatched in `on_prompt_input_submitted`
  ([:205](src/tyrion_coding/tui/app.py:205)) through the
  [commands.py](src/tyrion_coding/commands.py) registry. Read that file: each
  command is a `SlashCommand(name, description, handler)`; the registry also powers
  the auto-complete menu in `widgets.py`.
- **Hot-swapping**: `/model` and `/connect` mutate `harness.config` in place
  ([commands.py:69](src/tyrion_coding/commands.py:69),
  [tui/app.py:126](src/tyrion_coding/tui/app.py:126)) — no restart.
- **Theme**: [theme.py](src/tyrion_coding/theme.py) is the single palette (Lannister
  gold/crimson) shared by the TUI and the print renderer; change colors there to
  retheme everything.

**Checkpoint questions:**
- Which events does the TUI worker turn into which widgets?
- How does the app start unauthenticated and still reach a working state? (Trace
  `check_initial_auth` → `prompt_connect` → `apply_connection`.)
- Where is the 80%-full auto-compaction actually triggered?

---

## Phase 11 — The evaluation harness (`evals/`)

**Goal:** how agent quality is measured reproducibly. The eval deps live in the
`evals` dependency group — but note that `deepeval` is *also* listed in the
runtime `[project].dependencies` in [pyproject.toml](pyproject.toml), so today a
normal install does pull it in (the README claims otherwise). Good thing to spot
and fix once you finish this phase.

**Read in this order:**
1. [evals/sandbox.py](evals/sandbox.py) — copy a fixture into a throwaway `.runs/`
   dir so evals never touch real code.
2. [evals/dataset.py](evals/dataset.py) — the 7 golden tasks (prompt + fixture +
   expected tools + verifier).
3. [evals/verify.py](evals/verify.py) — deterministic checks (`run_pytest`,
   `file_contains`, `file_excludes`, `files_unchanged`, `all_of`).
4. [evals/trace.py](evals/trace.py) — consume the agent-event stream into an
   `AgentTrace` (tool calls, messages, turn count, errors).
5. [evals/runner.py](evals/runner.py) — run one task headlessly in a sandbox.
6. [evals/config.py](evals/config.py) — the **generator** model (what runs Tyrion),
   OpenRouter-backed, `TYRION_EVAL_MAX_TURNS` cap.
7. [evals/adapter.py](evals/adapter.py) — turn a trace into a DeepEval
   `LLMTestCase` + a synthetic span tree.
8. [evals/metrics/code_correctness.py](evals/metrics/code_correctness.py) and
   [tool_correctness.py](evals/metrics/tool_correctness.py) — the deterministic
   metrics.
9. [evals/judge.py](evals/judge.py) — an OpenRouter-backed `DeepEvalBaseLLM` so the
   LLM-judged metrics don't hit `api.openai.com`.
10. [evals/run.py](evals/run.py) — the orchestrator + scorecard printer.

**What to understand:**
- **Two tiers of metrics.** Deterministic (free, reproducible): *code correctness*
  (did the fixture's pytest pass?) and *tool correctness* (were expected tools
  called?). LLM-judged (optional, gated on `TYRION_EVAL_JUDGE=1`): *task
  completion*, *argument correctness*, *step efficiency* via DeepEval.
- **Generator vs. judge are deliberately separate models** (avoid self-preference
  bias). Both go through OpenRouter.
- **The sandbox is the safety boundary**: because Tyrion really runs `bash`/`edit`,
  every task executes in a fresh copy of its fixture; `files_unchanged` can assert a
  read-only task changed nothing.
- `run.py` runs each task, scores it, and prints a scorecard with per-task and
  average scores; `TYRION_EVAL_REASONS=1` dumps the judge's reasoning.

**Run it (needs an OpenRouter key):**
```bash
OPENROUTER_API_KEY=... uv run --group evals python -m evals.run
```
```bash
TYRION_EVAL_JUDGE=1 OPENROUTER_API_KEY=... uv run --group evals python -m evals.run
```

**Checkpoint questions:**
- Why is "did pytest pass" a more trustworthy signal than an LLM score?
- How does a read-only task (`read_only_explain`) get verified?
- Why route the judge through a wrapper instead of DeepEval's default client?

---

## Phase 12 — Packaging, CI, and release

**Goal:** how the project is built, tested in CI, and shipped to PyPI.

**Read in this order:**
1. [pyproject.toml](pyproject.toml) — build backend (hatchling), runtime vs. `dev`
   vs. `evals` deps, the `tyrion` entry point, the force-included
   `system_prompt.md`, pytest/ruff config.
2. [install.sh](install.sh) — the `curl | sh` installer (bootstraps `uv`, installs
   the tool, no `sudo`).
3. [.github/workflows/ci.yml](.github/workflows/ci.yml).
4. [.github/workflows/release.yml](.github/workflows/release.yml).

**What to understand:**
- **CI** has three jobs: `test` (matrix over Ubuntu/macOS × Python 3.12/3.13,
  `uv sync --locked` → `ruff check` → `pytest`), `build` (build the wheel and assert
  it contains `system_prompt.md`, `entry_points.txt`, the license; then install into
  a clean venv and run `tyrion --version`), and `installer` (run `install.sh` on
  several minimal container images + macOS, including running it twice to prove
  updates work).
- **Release** is tag-driven (`v*`). It asserts the tag matches
  `pyproject.toml`'s version, detects pre-releases (`rc`/`a`/`b`/`.dev` → TestPyPI,
  else PyPI), runs the full test suite, builds, and publishes via **trusted
  publishing** (OIDC, no stored token) plus a GitHub release.
- **Lint is intentionally narrow**: ruff `select = ["E4","E7","E9","F"]` —
  real-bug checks only, so CI doesn't churn when ruff changes defaults. Eval
  fixtures are excluded (they're deliberately broken code).

**Checkpoint questions:**
- What exactly must be true for a tag push to publish to real PyPI vs. TestPyPI?
- Why does the build job unzip the wheel and grep for `system_prompt.md`?
- How does the project publish without storing a PyPI token anywhere?

---

## Phase 13 — The test suite as the executable spec

The `tests/` directory (~3,300 lines) is the best companion to this plan — each
file is the contract for a module. Map them to phases:

| Test file | Covers (phase) |
|---|---|
| [test_openai_provider.py](tests/test_openai_provider.py), [test_model_limits.py](tests/test_model_limits.py) | Provider layer (2) |
| [test_loop.py](tests/test_loop.py) | Pure loop (3) |
| [test_tools.py](tests/test_tools.py) | Coding tools (5) |
| [test_system_prompt.py](tests/test_system_prompt.py) | Prompt/skills (6) |
| [test_compaction.py](tests/test_compaction.py), [test_context_window.py](tests/test_context_window.py) | Context/compaction (7) |
| [test_session.py](tests/test_session.py), [test_coding_session.py](tests/test_coding_session.py), [test_session_titles.py](tests/test_session_titles.py) | Sessions (8) |
| [test_credentials.py](tests/test_credentials.py) | Provider config (9) |
| [test_cli.py](tests/test_cli.py), [test_rendering.py](tests/test_rendering.py), [test_display.py](tests/test_display.py) | CLI/print (10a) |
| [test_tui_widgets.py](tests/test_tui_widgets.py), [test_tui_dialogs.py](tests/test_tui_dialogs.py), [test_command_menu.py](tests/test_command_menu.py), [test_theme.py](tests/test_theme.py) | TUI (10b) |
| [test_packaging.py](tests/test_packaging.py) | Packaging (12) |
| [conftest.py](tests/conftest.py) | Shared fixtures (`FakeProvider`, isolated creds/overrides) |

Run the whole thing:
```bash
uv run pytest -q
```

---

## Suggested hands-on milestones

Do these in order; each proves you understand a slice end-to-end.

1. **Trace a run on paper.** Pick `test_loop.py`'s simplest tool-calling case and
   write out every agent event in order, then run the test to check yourself.
2. **Add a trivial tool.** Write a `create_ls_tool(cwd)` in `tyrion_coding/tools.py`
   (list a directory), add it to `create_coding_tools`, and confirm it appears in
   the assembled system prompt. (Revert after — it's a learning exercise.)
3. **Add a slash command.** Register `/pwd` in `commands.py` that prints the
   working directory to the transcript. This exercises the whole TUI command path.
4. **Add an eval task.** Create a new fixture under `evals/fixtures/` and a
   `EvalTask` in `evals/dataset.py` with a `run_pytest` verifier. Run the
   deterministic suite.
5. **Follow a cancellation.** Start a long `bash` (`sleep 30`) and hit Escape; then
   read the resulting `.jsonl` session file and find the synthetic "interrupted"
   tool result.

---

## Quick reference — where things live

| Concept | File |
|---|---|
| Transcript message types | [messages.py](src/tyrion_agent/messages.py) |
| Agent vs. provider events | [events.py](src/tyrion_agent/events.py), [provider_events.py](src/tyrion_agent/provider_events.py) |
| The model↔tool loop | [loop.py](src/tyrion_agent/loop.py) |
| Stateful supervisor | [harness.py](src/tyrion_agent/harness.py) |
| Tool-call repair (read-time) | [tool_history.py](src/tyrion_agent/tool_history.py) |
| SSE streaming client | [openai_compatible.py](src/tyrion_ai/openai_compatible.py) |
| Model context limits | [model_limits.py](src/tyrion_ai/model_limits.py) |
| The 4 tools | [tools.py](src/tyrion_coding/tools.py) |
| System prompt assembly | [system_prompt.py](src/tyrion_coding/system_prompt.py) |
| Token accounting + compaction trigger | [context_window.py](src/tyrion_coding/context_window.py), [session.py](src/tyrion_coding/session.py) |
| Append-only session log | [sessions/](src/tyrion_agent/sessions) |
| Model→client resolution + creds | [provider_config.py](src/tyrion_coding/provider_config.py) |
| One-shot CLI | [cli.py](src/tyrion_coding/cli.py) |
| TUI controller | [tui/app.py](src/tyrion_coding/tui/app.py) |
| Eval harness | [evals/](evals) |
| CI / release | [.github/workflows/](.github/workflows) |

---

*Generated as a study companion for the Tyrion codebase. Pair each phase with the
listed source files and tests; the code is the ground truth.*
