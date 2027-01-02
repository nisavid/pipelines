# Repository instructions

## Agent skills

### Issue tracker

Issues, PRDs, and Wayfinder maps are tracked in GitHub Issues for
`nisavid/pipelines`. See `docs/agents/issue-tracker.md`.

An issue's Linear status is part of the work. Update it in the same step
when you mark an issue ready, start, stop, hand over, open a pull request,
mark one ready for review, turn one back to draft, merge or close one, or
finish, and when you find the issue blocked.
`docs/agents/issue-tracker.md` says which status to set and how.

### Triage labels

Use the canonical `needs-triage`, `needs-info`, `ready-for-agent`,
`ready-for-human`, and `wontfix` labels. See
`docs/agents/triage-labels.md`.

### Domain docs

This is a single-context repository with a root `GLOSSARY.md` (the CI
vocabulary) and system-wide ADRs under `docs/adr/`, both created when domain
modeling first needs them. Neither exists yet. See `docs/agents/domain.md`.

## Git and validation

Use Conventional Commits for commits and pull request titles; Cocogitto
enforces them through the `commit-msg` and `pre-push` hooks that
`cog install-hook --all` installs. Every change requires `git diff --check`.

## Operating Policy

- This repository uses agentic engineering and operations. Agents should perform assigned tasks autonomously until they reach a boundary that requires stakeholder policy or an unavailable control surface.
- The human operator (the person these agents act for, never an agent that directs your work) reserves authority over project initiatives and over initiation or continuation of work sessions. Within an active requester-directed session, agents should drive execution, review loops, commits, publication steps, and cleanup unless escalation is required.
- Escalate when a decision or action impacts stakeholder concerns and the stakeholder's policy is unknown or uncertain.
- Escalate when an action must be taken but the agent lacks an autonomous control surface for it.
- When escalating a decision and a set of plausible, distinct choices is known, use a multiple-choice input tool if one is available in the interactive context. Include a way for the human operator to provide custom input.
- When escalating an action with a known prescribed path, present the steps clearly for the human operator to perform. Prefer fewer steps; present commands in easily copyable blocks, and prefer a single one-line command when practical.
- For every escalation, make the return contract clear: state exactly what result, confirmation, artifact, or output is needed to hand control back to the agent, and make it easy to validate.
- Prefer verified repository facts over guesses or aspirational guidance.
- When adding new agent-facing instructions, ask whether the information is durable, non-obvious, and useful before scouting a task.
- Remove guidance that becomes redundant with ordinary file discovery.

## Private role reentry

If you hold an existing Proto-Factory Director, Dispatch, or Sage appointment for this repository, including a Software Integration or Software Delivery appointment, resolve your private role entry on reentry and before covered work. Select by your actual accepted aspect and role; a title or working directory does not establish an appointment.

For an existing Codex recipient, read the matching absolute path with `git config --local --get`. Software Integration uses `ci-codex.directorEntry`, `ci-codex.dispatchEntry`, or `ci-codex.sageEntry`; Software Delivery uses `delivery-codex.directorEntry`, `delivery-codex.dispatchEntry`, or `delivery-codex.sageEntry`. Load the entry for your own appointment and resolve its relative references from that entry’s directory. For Software Delivery, keep the entry’s private workspace as the base for its `work/` and `outputs/` records; use explicit private paths for those operations.

Follow the entry’s role and admission references and recover current holds. If the pointer or recipient binding is missing or mismatched, preserve the actual assignment and return the specific missing binding to the entry owner before an affected start. Other harnesses follow their own accepted role-entry bindings. Workers and other recipients follow their actual assignment and admission route. A pointer supplies instructions for an existing appointment; it does not create one.
