# Research: simple, maintainable code when working with AI agents

State as of 20 December 2026. Freshness rule: sources published between 20 October and 20 December 2026. The Claude Code and Codex CLI documentation reflects its current state. Exceptions are marked ⚠️.

This file explains why the framework's rules exist. It is not copied into projects: agents do not need it, and extra documents in a repository hurt them (Radar, "AI-driven documentation sprawl").

## Key findings

1. **Checks instead of requests.** A correction a reviewer makes to agent code a second time becomes a lint rule, a test or a hook, not another sentence in AGENTS.md.
2. **The minimal-change instruction works.** Three sentences in the system prompt cut excess code by 40% on average without lowering success rates.
3. **We know what to watch.** Excess code is mostly unrequested tests, rewrites of working logic, scope expansion, defensive code and documentation.
4. **Short AGENTS.md, details on demand.** 40–100 lines, commands at the top, boundaries, examples instead of descriptions. Details live in linked files and skills.
5. **Agents need a pattern.** Conventions in one place and reference code the agent conforms to.
6. **Only tests the agent did not write are evidence.** Tests rewritten by the agent prove nothing.
7. **Clean up continuously.** A single cleanup at the end barely helps; cleanup during the work does.
8. **Refactoring without metrics is cosmetic.** With metrics, agents make structural changes, but in very poor code they break behavior more often.
9. **Agents do not stop by themselves.** Without a measurable definition of done they keep refactoring.
10. **Legacy code: characterization tests first, then small reversible steps, one module at a time.**
11. **Review according to risk.** An approval a person cannot realistically make is theater.

## 1. Research papers

### "Don't Over-Engineer It" (Amazon), 2 Dec 2026

arXiv 2612.04613, accepted at the AgenticSE workshop at AAAI-27.

- 6,790 agent–task pairs, 14 public agents, SWE-bench Verified. The median patch is 0.67× to 8.2× the size of the reference fix, depending on the agent.
- Patches 1–1.5× the reference size resolve 59.6% of tasks; patches above 10× only 34.8%. The authors call this an association, not proof of cause.
- Intervention: three sentences added to the system prompt. Gist: make the minimal change; do not add tests, documentation, type annotations, error handling or refactoring unless asked; change as few lines as possible.
- Effect: excess code fell by 40% on average and dropped for 13 of 14 models. Agents also used fewer tokens. The resolution rate did not change significantly overall (individual models moved both ways).
- Where the excess comes from (770 hunks): unsolicited tests 32.7%, rewritten logic 29.0%, scope expansion 17.3%, defensive code 10.8%, documentation 7.5%, cosmetic changes 2.7%.
- The prompt works mainly by stopping edits to files the task does not concern. Where agents run their own tests, the authors suggest "do not commit unrequested tests" instead (not tested).

**For the framework:** the minimal-change rule in AGENTS.md, the five categories as the review checklist, a script that guards the size and scope of a diff.

### "Evaluating Code Slop in Long-Horizon Coding Agents", 1 Dec 2026

arXiv 2612.01914.

- Slop is code volume, control-flow complexity and maintainability debt beyond what the task needs, measured as the growth of three SonarQube metrics: lines of code, cognitive complexity and estimated time to fix code smells.
- The authors cite causal studies from 2026: adopting assistants and agents gives a short-lived speed-up and a lasting rise in warnings and complexity.
- They tested cleanup done by a sub-agent. One cleanup pass at the end barely reduces slop. Periodic cleanup during the work, and adaptive cleanup, reduce all three metrics while success stays at a similar level.

**For the framework:** a simplification review after every task and section, not only at the end.

### "Your Wish Is My Commit: Over-Compliant Refactoring in AI Coding Agents", Oct 2026

arXiv 2610.36346.

- More than 3,000 turns in which Codex and Claude Code (five models) were told to keep refactoring.
- An agent that keeps editing when no edit improves the code leaves churn, debt and review work behind. Agents sometimes declined further changes, but did not keep to that decision in later turns.

**For the framework:** every refactor task has a measurable definition of done. The executor never gets open-ended instructions such as "improve it further".

### "From Cosmetic to Structural: A Paired Experiment on Metric-Guided Agentic Refactoring", Oct 2026

arXiv 2610.33343, Lund University and CodeScene.

- Without tools, the agent mostly renames variables. With feedback about code smells (the CodeScene MCP server), structural changes rise from 12% to 49% of operations in Java and from 11% to 32% in Python. Effective refactorings increase by 21–26 percentage points, and "Large Method" smells drop by 73–96%.
- This only helps above a threshold of initial code quality; for Python the threshold was the highest (7.1 on a 1–10 scale). Below it the agent breaks behavior more often. The authors advise letting humans lift the worst files first and not treating agent activity itself as evidence of paid-down debt.
- Cost: 3–5× more tokens. Limitations: one model, competitive-programming code rather than production code.

**For the framework:** metrics before and after every task. The strongest model (or a person) designs the changes in the worst places in detail; a weaker model executes mechanical steps.

### "How AI Agents Refactor, and How We Perceive It", Dec 2026

arXiv 2612.17282.

- An analysis of pull requests from five agents (Codex and Claude Code among them). Their descriptions promise benefits without demonstrating them.

**For the framework:** a task reports numbers (complexity, lines, warnings), not claims.

## 2. Practitioners: AI Engineer Code Summit, 10–12 Nov 2026

- **Lauren Tan (SpaceXSI), "All Code Is Slop (Except Mine)".** Turns repeated corrections into deterministic checks in code instead of more lines in rules files. Her team also banned code comments, because unenforced comments go stale.
- **Jarred Sumner (Bun, Anthropic).** Trusts agent-written code only through tests the agent did not write: existing suites, fuzzing, benchmarks. Tests the agent rewrites lose their value.
- **Steve Yegge.** Every agent memory becomes a dump; the remedy is a budget: delete or compress before you add. We apply this to instruction files.
- **Andrew Finch (Sonar).** Four verification loops around a "software factory", with people on the risky parts.
- **Justin McCarthy (Diffusion).** Factories fit existing products better than new ideas.
- **No AI Slop Manifesto** (12–13 Nov 2026, speakers and attendees of the summit). Slop is work that costs its reader more effort to understand than its author put into it. Signatories take responsibility for what they ship with agents.

## 3. Thoughtworks Technology Radar, vol. 35 (Nov 2026)

Main theme: "codebase cognitive debt". The more code AI generates, the easier it is to accept a solution without understanding how it works.

- **Adopt:** mutation testing (agents can run it in their loop, best on changed code only); progressive context disclosure (a short AGENTS.md with links, skills loaded on demand); agent sandboxing; path-to-production mapping.
- **Trial:** anchoring coding agents to a reference application, with conventions kept in one central place; feedback flywheel (after each session ask whether a shared artifact should change, and remove stale rules too); grilling (the agent interviews you about a plan before acting); risk-tiered human oversight; subagents for context management.
- **Assess:** testing the harness itself (skills, AGENTS.md, guardrails); tests as data (YAML/JSON) instead of code; pipeline status in the agent's context.
- **Caution:** agent instruction bloat (turn rules into hooks, cut what newer models no longer need); AI-driven documentation sprawl; human-in-the-loop theater; forwarding unverified LLM output; stacked pull requests that hide poor decomposition (prefer small, independent units); adopting large community skill libraries without understanding them.

## 4. AGENTS.md in practice (Oct–Dec 2026)

- Short: the best files have 40–100 lines; about 150 is the upper bound. A long file dilutes each rule. (betterclaw.io, about 30 Nov; Real Python, about 9 Dec)
- Commands with flags at the very top. A code example instead of a paragraph of description. Boundaries in three groups: always / ask first / never. No project overviews the agent can learn from the code. (theaioperator.io, about 26 Nov)
- Move task-specific procedures into SKILL.md so they do not take context in every session. (agentskillshub.dev, about 30 Nov)
- Changes to AGENTS.md go through pull requests with review, because they change every agent's behavior in the repository. (promptvibe.co, about 29 Nov)
- The file should be short, specific and enforced. (aifundamentals.dev, about 28 Oct)

## 5. Refactoring legacy code with agents (Oct–Nov 2026)

- Order: first a map and architecture notes, then characterization tests that pin today's behavior, only then changes in small batches. (aidlc.io, about 30 Oct)
- One module at a time, with a map and tests. (amux.io, about 28 Oct)
- Small, reversible steps, each verified. (getunblocked.com, about 20 Oct ⚠️ edge of the window)

## 6. Tools: state in December 2026

### Instruction files

- **Codex** reads AGENTS.md from the repository root down to the current directory: at most one file per directory (AGENTS.override.md wins), up to 32 KiB in total (`project_doc_max_bytes`).
- **Claude Code** ⚠️ (v2.1.277 of 18 Sep 2026, a product fact): reads AGENTS.md only when there is no CLAUDE.md. When both exist it reads only CLAUDE.md, unless that file imports `@AGENTS.md`. The feature depends on feature flags and is not available on Bedrock, Vertex and Foundry. Claude Code reads nothing from the `.agents/` directory.

**Decision:** AGENTS.md is the single source of truth; CLAUDE.md contains the line `@AGENTS.md`. This works in every setup.

### Skills

- Both tools use the open Agent Skills standard: a directory with `SKILL.md` and optional `scripts/`, `references/`, `assets/`. Standard fields: `name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`.
- **Codex:** repository skills in `.agents/skills` (from the current directory up to the root), user skills in `$HOME/.agents/skills`. Invoked with `$name` or `/skills`. `agents/openai.yaml` sets, among others, `policy.allow_implicit_invocation`. The skill list has a budget of 2% of the context; when it overflows Codex shortens descriptions, so key words must come first. (The "create-skill" page still mentions `.codex/skills`; the current "Build skills" page says `.agents/skills`.)
- **Claude Code:** skills in `.claude/skills`. Extra fields (`model`, `effort`, `disable-model-invocation`, `context: fork`, …) work only in Claude Code. Claude Code ignores unknown fields, but other products may reject a skill with fields outside the standard.
- Both tools follow symlinks to skill directories.

**Decision:** skills live in `.agents/skills/`, with symlinks in `.claude/skills/`. Frontmatter uses standard fields only. The model is chosen when the CLI starts, not in the skill.

### Hooks

- In both CLIs a `Stop` hook can send the agent back to work. Claude Code: exit code 2 with the reason on stderr. Codex: JSON `{"decision":"block","reason":"..."}` or exit code 2. Both pass `stop_hook_active` to prevent loops.
- Codex: repository hooks (`.codex/hooks.json`) must be trusted once in `/hooks`, and again after every change. Scripts are referenced through `$(git rev-parse --show-toplevel)`.

**Decision:** one gate script, `scripts/ai/check.py`, wired into the Stop hook of both tools and into CI.

### Python

- **ty 1.0** (1 Dec 2026): the first stable release; Astral recommends it for production. It can record today's errors as a baseline so that CI reports only new ones, and it has built-in support for Pydantic and pytest, among others. Pin the version, because Astral promises no compatibility between releases.
- **Cognitive complexity:** the slop paper measures it; the framework computes it with the standard library (`scripts/ai/measure.py`), close to Sonar's definition, so no extra dependency is needed.

### Executor models

- **GPT-6.1 Terra** (26 Oct 2026): OpenAI positions it below GPT-6.1 Sol and GPT-6 Astra for complex coding. In Codex CLI 0.159.0 and later: `codex -m gpt-6.1-terra`.
- **Sonnet 5.5:** Anthropic's mid tier, below Opus 5.5.

**Conclusion:** the executor must not make design decisions. A task must be self-contained and small, with a verification command and a stop condition.

## 7. Finding → mechanism in the framework

| Finding | Mechanism |
|---|---|
| Corrections become checks | `scripts/ai/check.py` in the Stop hook and CI; rule: a reviewer's repeated correction becomes a check |
| Minimal change | rule 1 in AGENTS.md + `scope_guard.py` (line and file budget, frozen files, dependencies) |
| Five categories of excess code | the checklist of the `simplify-review` skill |
| Short AGENTS.md | under 100 lines, details in `docs/ai/` |
| Agents copy patterns | the reference implementation in `docs/ai/reference.md` |
| Tests the agent did not write | characterization tests frozen during a refactor; `scope_guard.py` blocks edits to them |
| Continuous cleanup | `simplify-review` after every task and section |
| Metrics instead of claims | `ratchet.py summary` before and after, recorded in the plan |
| Definition of done | `Done when` and `Stop if` in every task |
| Legacy: tests first, then small steps | section S0 is the safety net; tasks of at most 80 lines |
| Risk-based review | one pull request per section; migrations, k8s manifests and auth always reviewed by a person |
| Instructions grow | budget: add a line, remove or merge another; review every sprint |

## Sources

### Research papers

- Desai, Wu, Sengamedu, "Don't Over-Engineer It: AI Coding Agents Write Too Much Code, and a Short Prompt Reduces It", 2 Dec 2026: https://arxiv.org/abs/2612.04613 (summary: Daily Eval, 4 Dec 2026: https://buttondown.com/dailyeval/archive/a-short-prompt-cut-coding-agent-over-engineering/)
- "Evaluating Code Slop in Long-Horizon Coding Agents", 1 Dec 2026: https://arxiv.org/abs/2612.01914
- Jiang, Sabouri, Haghighi, Chattopadhyay, "Your Wish Is My Commit: Over-Compliant Refactoring in AI Coding Agents", Oct 2026: https://arxiv.org/abs/2610.36346
- Hagatulah, Borg, Söderberg, "From Cosmetic to Structural: A Paired Experiment on Metric-Guided Agentic Refactoring", Oct 2026: https://arxiv.org/abs/2610.33343
- "How AI Agents Refactor, and How We Perceive It", Dec 2026: https://arxiv.org/abs/2612.17282

### Practitioners

- AI Engineer Code Summit 2026 recap (FalkorDB), 26 Nov 2026: https://www.falkordb.com/blog/ai-engineer-code-summit-2026-recap/
- Lauren Tan, talk transcript: https://sozai.app/transcript/all-code-is-slop-lauren-tan-spacexsi/ and summary of 17 Nov 2026: https://www.sean-weldon.com/blog/2026-11-17-all-code-is-slop-except-mine-lauren-tan-spacexsi
- No AI Slop Manifesto: https://www.slopmanifesto.com/ (Real Python summary: https://realpython.com/no-ai-slop-manifesto/)

### Radar

- Thoughtworks Technology Radar vol. 35, Techniques: https://www.thoughtworks.com/radar/techniques

### AGENTS.md

- Real Python, "How to Write an AGENTS.md File for a Python Project": https://realpython.com/agents-md/
- BetterClaw, "AGENTS.md Best Practices (2026)": https://www.betterclaw.io/blog/agents-md-best-practices
- The AI Operator, "AGENTS.md Best Practices: Only 7 of My 32 Files Passed": https://theaioperator.io/p/agentsmd-best-practices-only-7-of
- Agent Skills Hub, "AGENTS.md Best Practices": https://agentskillshub.dev/guides/agents-md-best-practices/
- PromptVibe, "AGENTS.md Example": https://www.promptvibe.co/blog/agents-md-example
- AI Fundamentals, "How to write an AGENTS.md": https://aifundamentals.dev/articles/how-to-write-agents-md/

### Refactoring legacy code

- AIDLC on Legacy Code: https://aidlc.io/legacy-code/
- amux, "AI Agents for Legacy Code Modernization": https://amux.io/guides/legacy-code-modernization-ai-agents/
- Unblocked, "Refactoring Legacy Code with AI Agents" ⚠️: https://getunblocked.com/blog/refactoring-legacy-code/

### Tool documentation (current)

- Codex, AGENTS.md: https://developers.openai.com/codex/guides/agents-md
- Codex, skills: https://learn.chatgpt.com/docs/build-skills
- Codex, hooks: https://learn.chatgpt.com/codex/hooks
- Claude Code, skills: https://code.claude.com/docs/en/skills
- Claude Code, hooks: https://code.claude.com/docs/en/hooks
- Claude Code, AGENTS.md ⚠️: https://claude.com/changelog/claude-code-reads-agents-md
- Agent Skills specification: https://agentskills.io/specification
- ty 1.0: https://newreleases.io/project/pypi/ty/release/1.0.0 and https://simonwillison.net/2026/Dec/1/ty/
- GPT-6.1 Terra: https://www.llmreference.com/model/gpt-6.1-terra
