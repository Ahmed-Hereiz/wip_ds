# Codebook: bugs in DSH Discussions (Zhang et al. 2026)

Method: Zhang, Dai, Pham, Uddin, Yang, Wang, "Engineering Pitfalls in AI Coding Tools: An Empirical Study of Bugs
in Claude Code, Codex, and Gemini CLI", arXiv:2603.20847 (2026). The full paper text is in `zhang2026_paper.txt`
(Sec. 3.2 filtering, Sec. 3.3 labelling, Tables 2, 3, 5, 7, Sec. 2.1 architecture).

DSH (DeepSeek Harness, `deepseek-ai/deepseek-harness`) is an agent harness, like Claude Code, in which every part
(model provider, tools, prompts, agent loop, web UI, ...) is a plugin, and users install third-party plugins
(bundles) from npm. Issues are disabled, so users report bugs in GitHub Discussions. Every thread you get is
already closed as *Resolved* or has an accepted answer (our equivalent of Zhang et al.'s closed issues).

Read each thread in full: title, body, the accepted answer and all comments. Many threads are in Chinese; quote
the original and add an English translation in brackets.

## Step 1. Is it a bug? (Zhang et al. Sec. 3.2, Step 2)

`is_bug = true` when the thread reports a defect: DSH, an official DSH plugin, or a plugin used with DSH does not
behave as it should (fails, crashes, wrong result, broken UI, incompatibility, slowness, security problem).
Like Zhang et al., keep bugs whose cause is an external service or the environment (provider API, Node version,
OS, proxy), as long as DSH fails because of it, and keep usability bugs (confusing, misleading or broken
interaction with an existing feature).

`is_bug = false` with one `exclusion` reason:
- `duplicate`: the thread says it duplicates an earlier report.
- `deprecated`: about an obsolete version, an abandoned feature or a discontinued component.
- `test`: a test or mock post.
- `misuse_or_user_config`: DSH behaves correctly; the problem came from the user's own misuse or their own wrong
  configuration (e.g. a wrong API key, a typo in their config, running the wrong command). If the fix shows DSH's
  defaults, docs, or error handling were wrong, it IS a bug (root cause Configuration & Setup / Documentation Errors).
- `intended_behavior`: DSH works as designed and the answer explains the design; nothing is broken.
- `feature_request`: asks for a new feature, option or integration, without anything failing.
- `question`: asks how to do something or for information, without anything failing.
- `off_topic`: not about using DSH or its plugins (announcements, chat, recruiting, ...).

Use only these reasons. Unit: one bug per thread (Zhang et al.'s unit is the issue). If a thread reports several
bugs, code the main one (the one in the title) and note the others in `note`.

## Step 2. Label the bug on four dimensions (Zhang et al. Sec. 3.3)

Pick the closest category AND subcategory from the taxonomy below, using the exact names. Only when nothing fits,
use `"Other"` and write a short description of the new category in `other` (we open-code these afterwards). Do not
force a bad fit, but do not use Other when a category reasonably fits.

### Dimension 1. Bug type (Table 2)
- `Functional`: a feature does not work as expected (fails to execute, wrong result). Includes the model output
  only when the tool consistently produces it (not one-off model mistakes).
- `Usability & UI`: friction, ambiguity or misleading feedback: flickering, misaligned layouts, missing elements,
  wrong UI states, confusing workflows, unclear messages, misleading documentation.
- `Compatibility`: works in one environment but fails in another (OS, dependency/runtime versions, shells,
  terminals, browsers, model providers, plugin versions).
- `Performance`: degraded latency, throughput or resource use (slow, hang, high memory, loops), even if correct.
- `Security`: vulnerabilities or unsafe behaviour enabling unauthorized access, data exposure, or destructive
  actions without safeguards.

### Dimension 2. Root cause (Table 3): WHY it happened, from the evidence in the thread
- **API & Integration Errors**: failures at integration boundaries with external APIs or services.
  - API Structure / Validation: APIs reject requests due to schema mismatches or invalid parameters.
  - Key & Authentication Handling: authentication tokens or API keys are missing, expired, or mis-scoped.
  - Network / Proxy / VPN Issues: requests fail due to network routing, proxy, or VPN constraints.
  - Third-Party Integration: third-party services behave inconsistently or are incompatible.
  - Malformed Input Handling: malformed or unexpected inputs cause request rejection or undefined behavior.
- **Configuration & Setup**: incorrect, incomplete, or inconsistent system configuration.
  - Misconfigured Tools / Files: tools or configuration files are misconfigured or incompatible.
  - Path & Directory Problems: incorrect directory layouts or path resolution lead to runtime errors.
  - Environment Variable Issues: required environment variables are missing or mis-set.
  - Installation & Update Problems: installation, upgrade, or rollback processes fail.
  - Documentation Errors: documentation inaccuracies cause incorrect user setup.
- **User Interaction & UI**: incorrect assumptions about user interaction or interface behavior.
  - Input / Output Handling: user inputs or outputs are mishandled or misinterpreted.
  - UI Rendering / Display: UI components render incorrectly or inconsistently.
  - Keyboard Shortcuts: keyboard shortcuts do not function as expected.
  - Keybinding Conflicts: conflicting keybindings disrupt workflows.
  - Clipboard & Data Leak: clipboard usage leads to unintended data exposure.
- **Environment & Platform Compatibility**: mismatches between system assumptions and execution environments.
  - OS / Platform Restrictions: platform-specific constraints prevent correct execution.
  - Shell Incompatibility: shell differences cause command failures.
  - Terminal Emulator Issues: terminal emulators behave inconsistently.
  - Node Version Issues: incompatible runtime versions cause errors.
  - File System Differences: file system semantics differ across environments.
- **AI Logic & Behavior**: intrinsic to model reasoning or behavioral constraints.
  - Instruction Noncompliance: the model fails to follow explicit instructions.
  - Incorrect Output: generated outputs are logically incorrect or misleading.
  - Model / Subscription Recognition: model or subscription capabilities are misidentified.
  - Feature Hallucination: hallucinated features or APIs are referenced.
  - Content Filtering: content filtering interferes with task completion.
- **Performance & Resource Limits**: exceeding practical runtime or resource constraints.
  - Memory / Context Exceeded: context windows or memory limits are exceeded.
  - Timeouts: tasks terminate due to execution timeouts.
  - Infinite Loops / Recursion: unintended infinite loops or recursion prevent completion.
- **Command Execution & Parsing**: command construction, parsing, or execution.
  - Process Control: process lifecycle or control is mishandled.
  - Command Parsing: commands are parsed incorrectly.
  - Argument Formatting: arguments are malformed or incompatible.
  - Argument Conflict / Logic: logical conflicts occur between command arguments.
  - Bash / CLI Syntax Handling: shell syntax is not handled correctly.
- **State & Context Management**: incorrect handling of session state or conversational context.
  - Session Persistence Issues: sessions fail to persist across interactions.
  - State Reset / Corruption: internal state resets or becomes corrupted.
  - Context Compaction Errors: context compaction removes critical information.
  - Instruction / Memory Handling: instruction or memory handling is flawed.
  - Conversation History Loss: conversation history is lost unexpectedly.
- **Code & File Handling**: incorrect processing or manipulation of code and files.
  - File State Management: file state changes are tracked incorrectly.
  - Line Endings & Encoding: encoding or line-ending mismatches occur.
  - Large File Issues: large files exceed handling capabilities.
  - Whitespace / Tab Handling: whitespace or tab inconsistencies cause errors.
- **Permissions & Security**: improper enforcement or use of security mechanisms.
  - Insufficient Permissions: operations fail due to insufficient privileges.
  - Security Restrictions: platform security restrictions block actions.
  - Sensitive Data Handling: sensitive data is mishandled.
  - Superuser Misuse: elevated privileges are misused.
  - Service Role Permissions: service role permissions are incorrectly scoped.

Zhang et al. identify the root cause by evidence-based inspection (logs, stack traces, error messages, steps to
reproduce, the explanation in the comments). Do the same. If the thread gives no evidence for any cause, set
category `"Unknown"` (do not guess). Code the underlying cause, not the symptom (e.g. a crash on startup caused by
a plugin built for an older DSH release is not "Process Control"; if no category fits, use Other).

### Dimension 3. Symptom (Table 5): WHAT the user observes
1. **API & Server Communication**: remote requests fail or return unexpected server-side errors.
   - API Errors & Status Codes: the system returns explicit API failures with status codes.
   - Connection/Timeout Issues: requests stall or time out before the service responds.
   - Invalid/Blocked Requests: requests are rejected due to validation errors, policy blocks, or forbidden endpoints.
   - Rate Limits & Quotas: operations are terminated after exceeding request quotas or usage limits.
   - API Schema & Contract Errors: request or response fields do not match the expected API schema.
2. **CLI/Terminal Experience**: terminal-based interaction behaves unexpectedly (for DSH, also its web/desktop
   interface, as it is DSH's main interface).
   - UI Rendering Problems: the UI renders incorrectly, with layout glitches or flicker.
   - Input & Keybinding Issues: key presses and shortcuts are ignored or mapped to unintended actions.
   - Terminal Output Errors: output is missing, truncated, or corrupted.
   - Autocomplete & Reference Issues: autocomplete suggestions or references point to incorrect or incomplete contents.
   - IME/Locale-Related Input Issues: locale or IME composition breaks command entry or text input.
3. **Command Execution**: commands executed on behalf of users do not run to completion or behave incorrectly.
   - Timeouts & Hanging: invoked commands hang or exceed expected execution time.
   - Shell & Terminal Bugs: shell or terminal issues that cause command failures.
   - Unsupported Commands: required commands are unavailable or not allowed in the current environment.
   - Interrupted Sessions: execution is terminated during running.
   - Autocomplete & Keybinding Failures: completion or shortcut-driven control fails within execution workflows.
4. **Code & File Operations**: editing project files produces missing, misplaced, or inconsistent changes.
   - File Editing & Replacement: edits are not applied correctly or modify the wrong files.
   - File/Folder Structure: files or directories are created, moved, or referenced at incorrect paths.
   - Context Management: the system applies changes using the wrong file context or loses needed context.
   - Search & Indexing: search results are incomplete, irrelevant, or miss the intended files.
   - Symlink & Symbolic Link Handling: operations fail or misbehave when paths traverse symbolic links.
5. **AI Model & Output Control**: model issues that confuse users or derail task completion.
   - Harmful Content Generation: generated content violates safety expectations.
   - Overly Affirmative/Unintended Responses: the model produces inappropriate agreement or unintended behavior.
   - Unauthorized Modifications: actions are taken beyond the user's stated intent or scope.
   - Misleading/Incorrect AI Output: advice or generated code is incorrect in ways that take users toward failure.
   - Simulated/Non-Functional Execution: the system says actions were executed but actually not.
6. **Authentication & Access**: login, credential, or permission flows fail.
   - OAuth & Login Errors: OAuth flows fail with redirects, loops, or missing tokens.
   - API Key Issues: API keys are missing, invalid, or rejected by the system.
   - Permissions/Authorization: requests fail due to insufficient privileges or incorrect authorization scope.
7. **User Feedback & Usability**: system messages and guidance are unclear or misleading.
   - Misleading Output: status messages are inconsistent with actual outcomes.
   - Documentation Gaps: help text or documentation omits information needed to proceed correctly.
   - Logging & Notifications: logs or notifications are absent or noisy.
   - Keyboard Shortcuts & Keybindings Issues: global shortcuts behave inconsistently.
   - Focus & Multitasking Problems: focus management breaks when users switch tasks or contexts.
8. **Session & State Management**: sessions fail to persist, resume, or keep consistent state.
   - Session Persistence: sessions are not saved or restored.
   - Unsaved Progress & Task Resumption: in-progress sessions cannot be resumed from a previous checkpoint.
   - Task & Agent State Loss: agent state resets unexpectedly, losing progress or decisions.
   - Context Continuity & Restoration: prior context is not carried forward.
   - Session Timeouts & Expiry: sessions expire or time out prematurely.
9. **Configuration & State**: configurations are applied inconsistently, causing repeated failures.
   - Settings Persistence: user settings revert or fail to take effect.
   - Env Variables & Paths: environment variables or path resolution are missing or incorrect.
   - Update/Restart Loops: repeated updates or restarts prevent stable use.
   - State Persistence Issues: internal state is not persisted correctly between runs.
   - Configuration File Bloat: configuration artifacts grow or corrupt.
10. **Installation & Setup**: setup steps fail, blocking initial use or correct operation.
   - Platform Compatibility: behavior differs across OS/architecture, causing setup or runtime failures.
   - Permissions & Privileges: operations fail due to missing privileges or restricted access.
   - Package Management: package installation fails due to conflicts or version mismatches.
   - Shell/Environment Issues: shell or environment configuration prevents correct execution.
11. **Security & Data Management**: flawed security handling.
   - Credential Leaks: secrets appear in outputs or are stored insecurely.
   - Silent/Unauthorized Actions: actions occur without authorization.
   - File/Directory Access Control: restricted files or directories can be accessed when they should not be.
   - Keychain & Credential Store Issues: secure credential stores fail to read, write, or unlock secrets.
12. **Integration & Compatibility**: interactions with external tools break.
   - Third-party Tool Support: external tools cannot be invoked or coordinated correctly.
   - Editor Integration: IDE/editor workflows break due to integration defects.
   - Dev Container/WSL Issues: containerized or WSL environments trigger path, permission, or runtime mismatches.
   - Proxy/VPN/Networking: network intermediaries disrupt connectivity or tool access.
13. **Model Selection & Availability**: model selection or access fails.
   - Invalid Model Name Errors: model identifiers are rejected.
   - Model Overload & Availability: the selected model is overloaded or unavailable.
   - Custom/Default Model Resolution Errors: the system resolves to the wrong model despite user configuration.
14. **Hook & Automation Issues**: automation triggers run at the wrong time or fail in the expected context.
   - Hook Configuration Errors: hook definitions are malformed or misconfigured.
   - Automation Execution Failures: automations do not trigger or terminate unexpectedly.
   - Session/Directory-Specific Execution Issues: automations behave differently by directory or session scope.
15. **Cost & Billing**: billing or subscription issues.
   - Unexpected Charges: charges do not align with expected usage or plan.
   - Cost Reporting Errors: usage dashboards or cost summaries are incorrect.
16. **Image & Media Handling**: media upload, processing, or rendering fails.
   - Image Upload/Processing Errors: uploads fail or processing stalls.
   - Image Display Issues: images fail to render or do not appear in the UI.

### Dimension 4. Location (Sec. 2.1, Table 7): the architecture layer where the bug occurs
- `User Interface & Interaction`: captures user commands, shows results (DSH's web UI, desktop app, TUI).
- `Prompt Engineering & Context Management`: builds prompts from user request, files, system directives, tool
  metadata; context compression (compaction), token budgeting, retrieval of relevant files.
- `LLM Reasoning & Planning`: interaction with the LLM backends: API invocation, streaming, output parsing, rate
  limiting, retries/fallbacks across models (model providers in DSH), and reasoning/planning behaviour.
- `Tool / API Orchestration`: tool schemas, interpreting LLM-issued tool calls, validating parameters, routing to
  the right capability, the tool registry (in DSH also MCP servers and skills as tools).
- `Command Execution & Monitoring`: the runtime where commands/code run: interpreters, runtimes, sandboxes, build
  systems, dependency managers, process control.
- `State & Memory Management`: conversation/task state, short- and long-term memory, persistence (session logs),
  prompt caching.
- `Other`: describe in `other` (e.g. a layer DSH has that the six do not cover). Use only when none fits.

## Extra fields (not in Zhang et al.; for the DSH discussion)
- `component`: where the defect is: `dsh_core` (DSH itself or an official @deepseek-ai package/plugin),
  `third_party_plugin` (a bundle/plugin not by DeepSeek), `model_provider` (provider, relay, model),
  `environment` (OS, runtime, network, npm registry), `unclear`.
- `plugin_names`: names of any third-party plugins involved (as written in the thread), else [].
- `resolved_by`: who gave the fix or workaround that settled it: `dsh_release` (a new DSH release fixed it),
  `dsh_team` (a DeepSeek member, authorAssociation MEMBER/COLLABORATOR/OWNER, gave the fix), `reporter`,
  `community` (another user), `third_party_plugin` (installing/updating a plugin by someone else), `none`
  (closed without a fix), `unclear`.

## Output

One JSON object per line, for every input thread, in the order given, written to your `out_XX.jsonl`:

```json
{"number": 1234, "is_bug": true, "exclusion": null,
 "summary": "one English sentence of the bug",
 "quote": "short original quote that shows the bug (+ [EN: translation] if not English)",
 "bug_type": "Functional",
 "root_cause": {"category": "API & Integration Errors", "subcategory": "API Structure / Validation", "other": null,
                "evidence": "short quote or paraphrase of the evidence for the cause"},
 "symptom": {"category": "API & Server Communication", "subcategory": "API Errors & Status Codes", "other": null},
 "location": {"layer": "LLM Reasoning & Planning", "other": null},
 "component": "dsh_core", "plugin_names": [], "resolved_by": "community",
 "confidence": "high|medium|low", "note": ""}
```

For a non-bug: `{"number": 1234, "is_bug": false, "exclusion": "feature_request", "summary": "...", "note": "..."}`.
For `Other`, set `category` (or `layer`) to `"Other"`, `subcategory` to null, and fill `other`. For an unknown
root cause set `category` to `"Unknown"` and `subcategory` to null.
