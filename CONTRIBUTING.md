# Contributing

## Project contract

[README.md](README.md) covers usage; the [command reference](docs/command-reference.md) defines
command behavior. The [input format](docs/contact-input.md) defines accepted JSON, and the
[import guide](docs/importing-contacts.md) covers duplicate review, merging, and batch outcomes.
Verify relevant official API contracts before changing scopes,
pagination, field masks, limits, or contact update semantics. Keep user-facing documentation
synchronized with the implementation.

## Code structure

- `cli.py` defines arguments and routes commands; command modules handle creation, email edits,
  label edits, custom fields, and duplication.
- `core.py`, `address_inputs.py`, and `contact_inputs.py` provide shared parsing and validation.
- `api.py` handles Google requests, conflict protection, and shared update verification;
  `auth.py` handles OAuth setup and token storage.
- `contact_resolution.py` compiles reusable `ContactFilters` and evaluates AND matching without
  prompts or writes. `contact_search.py` shares filter spelling resolution and paginated search
  execution across `list-contact` and batch commands; command modules own result presentation.
  `contact_matches.contact_identity` extracts meaningful names and companies for both lookup
  and duplicate detection; keep their distinct matching policies outside presentation helpers.
  `resolve_single_contact` reuses complete-identifier matching before single-target command
  dispatch; `resolve_contacts` supplies multiple-target lookup for labeling, phone formatting,
  and field listings. `batch_lists.py` shares read-only iteration and outcomes for email, phone,
  and label lists; existing field renderers preserve their display and duplicate conventions.
  `load_batch_identifiers` combines repeatable inputs with shared file parsing.
  `prepare_batch_targets` rejects mixed identifier/filter modes before authorization;
  `resolve_batch_contacts` supplies stable targets through either mode. IDs bypass scans.
  Follow the [shared batch contract](docs/batch-contacts.md); it defines input ordering,
  selection, and failure handling.
  Command modules retain target reads, preview, write protection, and verification.
- `label_data.py` shares paginated label reads, membership validation, active-user filtering, and
  identity validation across listing, creation, and removal. Command modules own matching and
  presentation.
- `contact_removal.py` reviews whole-contact deletion and reports recovery through Google Trash.
  `GoogleAPI.remove_contact` rechecks the preview and verifies saved-source absence; deletion has
  no server etag precondition and uncertain mutations must not be replayed.
- `phone_edit.py` shares phone identity and verification; `phone_inputs.py` validates edit inputs
  and removal patterns. `phone_addition.py` plans additions and reuses email conflict choices;
  `batch_phone_edit.py` shares target reads, removal review, and guarded phone saving.
  `phone_format.py` uses local
  `phonenumberslite` formatting and the shared guarded field-update path.
- `email_edit_ui.py` selects single-contact email changes, including individual duplicate removals.
  `batch_email_addition.py` selects batch proposals before conflict review; `email_conflicts.py`
  shares conflict choices, and `batch_email_edit.py` shares guarded batch saving and outcomes.
- `field_inputs.py` validates inline and partial Person additions and removal selectors.
  `field_schema.py` shares writable paths/types with JSON validation; `field_reference.py` supplies
  offline field discovery from those definitions. `field_edit.py`
  plans generic entry edits and verifies multi-field updates using the existing merge reviewer.
  `field_edit_ui.py` describes entry changes. `field_change_groups.py` identifies shared details
  and independent conflicts; `shared_changes.py` renders groups and reviews bulk/subset decisions.
  Share complete labeled blocks, retain per-entry differences and original selection numbers,
  and bind decisions to the exact reviewed conflict. Use the merge identity rules to establish
  independence within one field; unknown, overlapping, or ambiguous targets remain individual.
  `field_values.py` keeps generic custom-pair addition separate from import-only marker rules,
  while reusing the specialized custom-field matching helpers. `field_phones.py` adapts shared phone
  identities to partial JSON, preserving formatting and stored occurrences. Canonical aliases stay
  in the local plan and are stripped from writes. Generic edit JSON is distinct
  from creation input and CSV imports.
- `web_emails.py` reads static webpages; `url_email_add.py` handles their email-addition flow.
  `selection.py` provides number/range parsing, direct all/number/cancel choices, and reusable review
  confirmation. Commands supply rows and wording, then map selected numbers to their write plans.
- The [participant discovery foundation](docs/participant-discovery.md) uses
  `participants.py`, `discovery_store.py`, and `participant_discovery.py` for extraction and
  resumable scans. `collect_contact.py` owns discovery/review CLI and local management;
  `gmail_discovery.py` supplies the independently probed live metadata adapter using existing
  bounded reads. `discovery_ui.py` has component and full CLI transcript coverage.
  `candidate_review.py` owns pure candidate identity; `collection_draft.py` owns editable fields.
  `collection_flow.py` supplies the draft home screen, `collection_editor.py` its local editors,
  and `candidate_review_ui.py` candidate grouping. `shared_information.py` validates copyable data
  and noninteractive file assembly; copied fields never establish identity or enter checkpoints.
  Source loaders are lazy, read only, and reuse the existing resolver and field masks.
  `scan_reuse.py` offers matching discovery records before fresh interactive scans; it never
  silently resumes or treats saved results as a refreshed mailbox search.
  `collection_reconcile.py` isolates name/email identity and reuses merge computation;
  `collection_decisions.py` owns target and conflict choices;
  `collection_save.py` owns final consent and invokes the existing create/merge writers.
  `collection_outcomes.py` records source-number/target evidence and reconciles uncertain writes.
  Journal intent before requests and known creation IDs before readback; storage failures stop
  further saves. Reconciliation never means field verification or approval replay.
- `quota.py` owns People API pacing/countdowns and explicit rate retries. `quota_state.py` supplies
  the persistent SQLite budget for production connections from `auth.connect`; synthetic API
  fixtures keep an injected command-local budget. Reserve before network calls, commit cooldowns
  before sleeping, and never hold a state transaction during a prompt, wait, or network call.
  Keep disk/process coordination tests isolated under temporary directories.
- `deadline.py`, `persistent_reader.py`, and `read_worker.py` bound reads and reuse a
  command-scoped process/connection; writes stay in the parent transport.
- `list_view.py` supplies command-scoped compact rendering and full/page browsing for `emit_list`.
  Use the shared renderer for item lists and route terminal reads through `timing.read_input`.
  Mark decision-option output with `emit(..., menu=True)` so the viewer can restore all options
  after viewing. Keep each prompt’s choices separate from its data preview.
  Viewer controls never reach selection/approval handlers; preserve original numbers and full
  redirected output. Batch field listings collect one combined results list.
- `output.py` and `progress.py` provide shared presentation; `metrics.py` and `error_logs.py`
  record local diagnostics.

Keep mutations behind final confirmation or explicit apply. Do not add live Google calls to the
suite. The [email editing rationale](docs/email-editing-plan.md) records design decisions;
user-facing behavior belongs in the command reference.

## Validate new external calls before integration

Before adding a new external API operation to a normal command flow, verify it independently
against the real service using the intended credentials, scopes, client/transport, and request
shape. Documentation and passing offline tests do not establish live access, latency, or behavior.
This gate applies before enabling the call locally, not only before committing or releasing it.

Prepare a minimal isolated probe with a short finite timeout, one attempt, and diagnostics for
elapsed time, status or underlying exception. Obtain explicit authorization before running it
against an account, or let the user run it. A general feature-implementation approval does not
by itself authorize live account access. Writes require explicit approval and an agreed test target.
See the [external-call validation procedure](docs/testing.md#new-external-call-validation).

Do not make an unverified or failing operation a dependency of the existing command. Keep probe
and offline implementation work isolated until the live check succeeds. If validation cannot be
completed, explain the missing evidence and agree on how to proceed; do not silently replace it
with mocks or make the user's normal command the first live experiment.

Record the result and timing before integration, then choose timeout, retry, progress, and failure
behavior appropriate to the observed operation. Repeat the check when a material change to the
endpoint, scopes, transport, or request shape invalidates the existing evidence.

## Development check selection

During iterative development, run focused tests covering the changed behavior and its shared
callers, plus lint/format and relevant documentation checks. Do not automatically rerun the full
suite or rebuild packages after every small wording or formatting change. Broaden checks when
failures, shared behavior, or uncertain impact justify it. Before pushing accumulated code changes,
run `make check` and `make check-package` on the final state. Report focused and complete results
distinctly; earlier full-suite results do not verify later edits. See
[focused testing](docs/testing.md#focused-checks-during-development) for selection guidance.

This principle also applies to other active repositories; their own documented commands and
release gates remain authoritative. No other repository configuration changes are needed for
this contacts-cli check-selection guidance.

## Documentation paths

Keep ordinary user and contributor guides under `docs/`, including nested directories.
Documentation-only CI applies when every changed path is root `README.md`, root
`CONTRIBUTING.md`, `tests/README.md`, or a `.md` file under `docs/`. New guides under `docs/`
need no classifier update. The tests README is an orientation guide; other Markdown under
`tests/` remains subject to full checks because it may be fixture input.
Mixed changes and all other paths run full checks.

Markdown used as a test fixture, executable input, or artifact-generation source belongs outside
`docs/`. If a justified exception must remain there, add its exact path to
`FULL_CHECK_DOCUMENTS` in `scripts/ci_scope.py` and test that it triggers full checks. This rule
relies on this repository's documentation layout; it does not treat arbitrary Markdown as safe.

## Markdown formatting

Wrap prose at roughly 80–100 characters per line, excluding inline link URLs from the character
count. Preserve paragraph and list structure, code blocks, and tables.

## Checks

Use Python 3.11+ and uv:

```sh
uv sync --locked
make check
make build
make check-package
git diff --check
```

`make check` runs Ruff lint and formatting checks plus the complete pytest suite with network
sockets disabled, plus local documentation link checks. `make check-package` verifies fresh archives
and a clean wheel installation. `make format` formats Python files. Update `uv.lock` with `uv lock` when
dependencies change. `make build` creates wheel and source archives in ignored `dist/`.
Ruff's formatter targets 100-character lines, but the `E501` line-length lint rule is disabled.
Long lines alone do not fail lint; readability is reviewed without a hard character cutoff.
GitHub Actions runs both checks on Linux/Python 3.11 and macOS/Python 3.13 for code or configuration
changes. Pushes and pull requests changing only ordinary documentation paths run local-link and
heading checks on Ubuntu without installing application dependencies. Manual runs use full checks.
See [CI routing](docs/testing.md#ci-routing) for classification and fallback rules.

Use the [offline usability review](docs/usability-review.md) for representative interaction
transcripts, review criteria, and local findings. Keep its scenario catalog and guidance current
when adding command families or changing capture behavior. Follow its
[change-based review triggers](docs/usability-review.md#when-to-review-transcripts), including
review before live testing of substantial features and cross-command checks for shared UI changes.

Follow the [testing guide](docs/testing.md) for fixture contracts, regression sensitivity,
packaging, and live-check boundaries. Establish expected behavior from product documentation
and API contracts before changing tests. Independently verify supporting fixture contracts.

For an approved behavior change, identify and update affected tests alongside the implementation.
Assertions requiring the previous behavior may deliberately fail during regression verification
or surface later in the full suite. Correct clearly outdated assertions without another approval
request; preserve coverage and confirm required tests pass in the final state. Do not weaken
assertions merely to make tests pass.

An unexpected failure contradicts the approved behavior or has an unclear cause; discovering a
failure after editing does not by itself make it unexpected. Inspect actual inputs, configuration,
and output, then discuss unresolved behavior or scope questions before changing tests or product
code to resolve them. Expected regression failures and clearly outdated assertions do not require
that pause. Existing scope, time-estimate, and external-action approval requirements still apply.

Before committing, reread every edited file and review the complete diff, including new files. Use a
commit message covering all changes. Before pushing executable code, configuration, dependencies,
fixtures, or tests, run the complete checks above. Verify archives do not contain private context or
credentials.

## Commit messages and run titles

Use a single-line commit message: one descriptive subject, with no body paragraphs or trailers.
Put detailed rationale and verification evidence in pull request descriptions or the relevant
project documentation. The subject must cover every change included in the commit.
Focus on the substantive change; omit routine suffixes such as "with tests, transcript review,
and docs." Those are expected parts of delivery. Mention them when they are themselves the
primary change, rather than supporting work.

Push runs explicitly use the complete commit message as their GitHub Actions title. Keeping
messages single-line makes that title concise without relying on GitHub's automatic naming.
Pull request runs use the PR title; manual runs use an explicit branch/tag description.
See [GitHub Actions](docs/testing.md#github-actions) for the workflow contract.

## Review, formatting, and push scope

- Finish review and required checks before committing. Inspect each result before the next action;
  do not put checks, commit, and push in a shell sequence that continues after a failed check.
- Classify findings by their actual effect. Failed product tests, broken links, invalid syntax,
  and formatting that changes meaning or rendering block the commit. A harmless trailing blank
  line in a Markdown document is a non-blocking cosmetic notice, even when `git diff --check`
  returns a nonzero exit code. Inspect the diagnostic rather than treating that exit code alone
  as a product failure. Do not suppress other failures to bypass a cosmetic notice.
- Include small formatting corrections introduced by the current edits in the same change when
  convenient. Leave unrelated cosmetic issues alone unless they affect readability or meaning.
- After a push, defer purely cosmetic findings to the next substantive change. Do not create a
  separate commit or push solely to remove a harmless blank line, rewrap prose, or make a similar
  cosmetic correction unless the user explicitly requests that cleanup.
- A request to “commit and sync” authorizes committing and pushing the reviewed changes. It does
  not authorize subsequent cleanup pushes. A tool finding does not expand that authorization.
- Let GitHub Actions run in parallel after a push; do not wait for or monitor each run by default.
  Check the exact commit when the user asks, or when subsequent work depends on its CI result.
  Report a successful push separately from CI status; never imply that pending or unchecked CI
  passed. Investigate known failures before treating the affected checks as successful.
  Run local checks after the final code or help edit so the tested state matches the pushed state.
- For ordinary Markdown-only changes, review the full diff and rendered wording, confirm that
  every changed file is Markdown, verify local links, and inspect whitespace diagnostics. Full
  runtime suites are unnecessary unless the Markdown drives automation or artifact generation.

## Privacy and external actions

This repository is public. If proposed content may expose private information, flag the specific
concern and remind the contributor that it would be public before publishing it.

Keep `HANDOFF.md`, account-specific continuity, tokens, OAuth clients, and generated previews out of
Git and distribution archives. Use synthetic `example.com` fixture data. Credentials and tokens must
live outside the checkout. Do not force-add ignored files.

Building/testing the CLI does not authorize live account reads, OAuth consent, contact updates, or
publication. Obtain explicit authorization for those actions when working as an assistant. For
browser assistance, use only the user-designated browser instance.

## Bugs and delivery

### GitHub issue access

For authorized issue creation and edits in this repository, use the authenticated GitHub CLI
(`gh`) directly. The connected GitHub integration can read issues but has rejected issue edits
with HTTP 403, `Resource not accessible by integration`; CLI edits have succeeded. Do not retry
the connector or repeat that explanation on each task. Reassess only if permissions change or
the CLI fails. Read-only connector access remains usable.

Use `--body-file` for multiline issue text and read the saved issue back to verify it. This access
convention does not authorize external changes by itself; obtain the user's authorization as usual.

### Tracking and verification

Use [GitHub Issues](https://github.com/stansult/contacts-cli/issues) as the bug tracker. Record expected versus observed behavior, synthetic
reproduction steps, affected version or commit, user-impact severity, and relevant test evidence.
Never include private mail or contact data. Link regression tests, fix commits, and user-facing
changelog notes when applicable. Record invalid, duplicate, or expected-behavior resolutions
explicitly.

Distinguish a local implementation, a pushed commit, a published artifact, and verified live
behavior. Release bugs remain open until the corrected release is available and its relevant
behavior has been verified. This repository currently has no automated deployment or package
publication workflow.

## Operational timestamps

Use `output.preview_block()` around related preview sections so only the first heading
gets a timestamp. End the scope before reading input or starting another operation. Nested
renderers share the block; subsequent selected previews start a fresh scope.

Keep the shared convention used by the screenshots and pdf-slim projects: local `[YYYY-MM-DD]`
before the first operational message, local `[HH:MM:SS]` on primary messages, and an ending date
only when the run crosses midnight. Leave updating sender counters, continuation lines, blank
separators, and help undecorated. Use `output.py` for date state shared across stdout/stderr and
test with an injected clock. `StageProgress` in `progress.py` owns animation, timing, rendering,
and updater cleanup; adapters supply stage names, optional details/counters, timestamp preference,
and completion text. Keep Gmail/contact logic out of that helper. Central constants define elapsed
display after 5 seconds and completion duration at 10 seconds. Use monotonic timing and fixed start
timestamps; stop the updater before prompts/output and on success, failure, or interruption.
Animate only interactive stderr. Preserve plain redirected output and final counts.
