# Testing and verification

This is the contributor guide for running checks and establishing reliable test evidence.
For a shorter introduction to the tools and test layers, see the [testing overview](../tests/README.md).

## Quick checks

Use Python 3.11+ and uv. Run these commands from the repository root:

```sh
uv sync --locked
make check          # Offline suite, lint, formatting, and documentation links
make check-package  # Fresh archives and installed CLI checks
make check-docs     # Local documentation links and headings
make review-transcripts  # Synthetic interaction transcripts for usability review
```

For ordinary Markdown-only edits, follow the [documentation review exception](../CONTRIBUTING.md#review-formatting-and-push-scope).
See [regression coverage](regression-coverage.md) for detailed test contracts and recorded evidence.

## Focused checks during development

Choose tests by affected behavior and shared callers, not merely by the edited filename:

- Small output changes: relevant rendering, interaction/transcript and boundary tests.
- Shared helpers: exercise their different callers, including redirected and terminal output.
- Fixtures, transport, data preservation or packaging: broaden to the relevant integration and
  fixture-contract checks; run packaging when package behavior or contents are affected.
- Ordinary documentation changes: use the documented Markdown-only review exception.

For example, duration formatting warrants duration, command timing, progress, quota countdown,
timestamp and compact-list tests, together with lint/format and local documentation checks.
Use `uv run pytest tests/test_duration_output.py ...` with explicitly selected test files.
A focused pass is development evidence, not a full-suite pass. Record what ran and any known
limitations. Do not repeatedly run complete suites or rebuild packages after every small edit.
Broaden testing when a failure or unresolved dependency indicates wider impact.

Before pushing accumulated executable/test/configuration changes, run `make check` and
`make check-package` on the final state. Fix relevant failures and rerun affected checks; final
verification must cover the delivered state. CI continues to run its documented complete checks.

## Contents

- [Suite and fixtures](#suite)
- [Usability transcripts](usability-review.md)
- [Regression sensitivity](#regression-sensitivity)
- [New external-call validation](#new-external-call-validation)
- [Packaging and live checks](#packaging-and-live-checks)
- [GitHub Actions](#github-actions) and [CI routing](#ci-routing)
- [Authorization timeout testing](#authorization-timeout-testing)
- [Regression coverage and evidence](#regression-coverage-and-evidence)

## Sources of truth

The [README](../README.md) and [command reference](command-reference.md) define the product contract.
API-specific expectations come from Google's
[Gmail list](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list), [Gmail metadata](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get), [People batch retrieval](https://developers.google.com/people/api/rest/v1/people/getBatchGet), and [contact update](https://developers.google.com/people/api/rest/v1/people/updateContact) documentation. The
client library's bundled discovery schemas validate request construction.

## Suite

`make check` runs the offline suite, lint, formatting, and local Markdown link checks.
`make check-package` adds fresh builds, archive inspection, and clean wheel installation tests.
Pytest uses pytest-socket to disable sockets by default in its process. Local transport probes
run controlled subprocesses; installed CLI tests load a separate network/browser guard.
Tests must never use real credentials or Google accounts. Ruff handles lint and formatting;
uv provides locked dependencies, and Hatchling builds the package.

The persistent-reader deadline fixture uses an explicit preparation acknowledgement before its
short timed request. Slow-body preparation acknowledges only after flushing a partial HTTP body;
DNS preparation acknowledges from inside the resolver stub. This separates fixture setup from
production timeout measurement without lengthening the deadline. Readiness contracts are tested
independently, including failed flushes; cleanup and restart remain product assertions. No marker
files are used as evidence that the blocking operation has started.

### Coverage map

These are starting points, not an exhaustive list of test files.

`test_contact_all_fields.py` covers opt-in full contact inspection, duplicate preservation,
field projection, label caching, metadata omission, and incomplete-read behavior.

| Area | Tests | Contract |
| --- | --- | --- |
| Fixtures and core | `test_fixture_contract.py`, `test_core.py` | Transport semantics, parsing, preservation, limits, and verification |
| Gmail participant discovery | `test_collect_contact.py`, `test_gmail_discovery.py`, `test_discovery_store.py`, `test_collect_contact_transcripts.py` | Discovery-only CLI, bounded reads, private resume state, local management, and transcript review |
| Matching saved scans | `test_scan_reuse.py` | Effective-settings identity, fresh/review/continue choices, filtered picker, local-year dates and no accidental scan mutation |
| Candidate contact review | `test_candidate_review.py`, `test_candidate_review_cli.py`, `test_collection_redesign.py`, `test_collect_contact_flow.py` | Selection, combine-all/separate drafts, name/company edits, no checkpoint changes or contact writes, and transcript review |
| Shared information | `test_shared_information.py`, `test_shared_information_ui.py`, `test_shared_information_cli.py` | Field allowlist, source projection, flat field/destination selection, atomic copying, backtracking, lazy reads and no writes |
| Collection matching and saving | `test_collection_reconcile.py`, `test_collection_saving.py` | Identity-only matching, existing merge reviews, explicit consent, verified writes, durable outcomes and safe resume through real CLI/SQLite/fake HTTP |
| Routing and options | `test_cli.py`, `test_global_options.py` | Command routing, required options, help order, and global flags |
| Request pacing | `test_people_quota.py`, `test_persistent_quota.py`, `test_quota_countdown.py` | Shared on-disk budget, real process contention, expiration, cooldowns, and interruptible waits |
| Authorization | `test_auth.py`, `test_reauthorization.py` | OAuth setup, consent, scope upgrades, token storage, and failures |
| Creation and validation | `test_contact_inputs.py`, `test_contact_create.py` | Person JSON, local validation, creation, labels, and partial outcomes |
| Import review and merging | `test_contact_matches.py`, `test_contact_merge.py`, `test_merge_conflicts.py`, `test_grouped_additions.py`, `test_label_only_import.py` | Duplicate decisions, conflict resolution, grouped review, and saved outcomes |
| Contact lookup | `test_list_contact.py`, `test_contact_resolution.py`, `test_contact_identity.py` | Partial/exact listing, identifier files, ambiguity, and label targets |
| Contact removal | `test_contact_removal.py` | Whole-contact consent, deletion fixture contract, stale protection, absence verification, and batch failures |
| Duplication | `test_duplicate.py` | Copyable fields, photo handling, identities, and independent verification |
| Email collection | `test_collect_email_transcripts.py`, `test_search.py`, `test_search_input.py`, `test_sender_criteria.py`, `test_label_sync.py`, `test_sync.py` | Search requests, completeness, conflicts, writes, and reruns |
| Sender identities | `test_own_addresses.py`, `test_sender_labels.py` | Own-address exclusions and saved display labels |
| Explicit exclusions | `test_exclude.py`, `test_exclude_files.py`, `test_exclude_patterns.py`, `test_exclude_other.py` | Exact and wildcard inputs, group exclusion, local matching, and query integration |
| Email editing | `test_email_edit.py`, `test_email_selection.py`, `test_email_update_output.py`, `test_primary_normalization.py` | Listing, addition, removal, conflicts, duplicates, and preservation |
| Batch edits | `test_batch_add_email.py`, `test_batch_remove_email.py`, `test_batch_remove_phone.py`, `test_batch_add_custom_field.py` | Cross-contact selection, guarded saves, partial failures, and no-op behavior |
| Generic fields | `test_field_edit.py`, `test_field_edit_output.py`, `test_field_custom.py`, `test_field_email.py`, `test_field_phone.py`, `test_field_edit_probe.py` | Partial JSON, selectors, conflict review, clearing, batch outcomes, and isolated probe safety |
| Phones | `test_phone_edit.py`, `test_phone_format.py`, `test_phone_add_remove.py`, `test_phone_adversarial.py` | Duplicate identity, primary retention, international formatting, and extensions |
| Contact labels | `test_label_edit.py`, `test_remove_label.py`, `test_label_output.py`, `test_label_selection.py` | Membership edits, case choices, wildcard removal, selection, and partial failures |
| Account labels | `test_account_labels.py`, `test_list_label.py`, `test_label_counts.py`, `test_label_data.py` | Shared catalog reads, listing, counts, and label creation |
| Custom fields | `test_custom_fields.py`, `test_custom_field_add_pairs.py`, `test_custom_field_selection.py` | Exact additions, case-insensitive removal choices, partial selection, duplicate handling, and preservation |
| Interaction and output | `test_apply_prompt.py`, `test_interrupt.py`, `test_progress.py`, `test_stage_progress.py`, `test_timestamps.py` | Consent, interruption state, counters, and timestamps |
| Diagnostics | `test_metrics.py`, `test_error_logs.py`, `test_run_diagnostics.py` | Local storage, measurement, error responses, and privacy boundaries |
| Packaging and CI | `test_installed_cli.py`, `test_repository_checks.py`, `test_ci_scope.py` | Installed execution, archives, links, subprocess guards, and CI routing |

Synthetic contact and message inputs live in [tests/fixtures](../tests/fixtures). [FakeGoogle](../tests/fake_google.py) is an in-memory HTTP
transport used with real Google discovery clients. It replaces fields on PATCH rather than appending
them, so a destructive request body cannot accidentally pass a preservation test. Fixture contract
tests call that transport directly, without contacts-cli's orchestration.

Choose intentional fixture variations rather than a Cartesian product of every option. The fake
models selected contracts only. It cannot prove real permissions, server storage limits, Google
normalization, consent setup, or actual account completeness.

## Regression sensitivity

For meaningful behavior changes, first run a regression against unfixed code when practical.
Otherwise introduce one temporary fault at a time and run the targeted test:

| Temporary fault | Expected detection |
| --- | --- |
| Bypass the CLI apply switch | Preview test detects a contact write |
| Stop after the first sender search | Preview additions are incomplete |
| Drop existing emails from the update body | Preservation assertion fails |
| Supply the wrong source etag | Update is rejected; successful-apply assertion fails |
| Skip verification of added emails | Lost-additions scenario incorrectly reports success |

Restore each fault immediately, preferably with `try/finally`, and rerun the correct implementation.
Never retain faulty source or commit temporary mutation artifacts.

Additional regression cases cover oversized-contact no-ops, malformed URL errors, and invalid JSON
after a write. These should distinguish a no-op, a pre-write failure, and an uncertain outcome
rather than silently treating them as equivalent.

The transport regression uses the real authorized HTTP wrapper with synthetic credentials and HTTP
responses. It verifies that a 401 does not cause a second write request after refresh. Setting
`execute(num_retries=0)` alone does not disable that separate retry layer.

## New external-call validation

Follow the [integration gate](../CONTRIBUTING.md#validate-new-external-calls-before-integration)
before a new external operation enters the normal command path:

1. Verify the official API contract and identify the intended scope, client/transport, request
   shape, and expected response. State what the probe will read or change.
2. Prepare a standalone probe for that operation. Use a short explicit timeout and one attempt
   with automatic retries disabled. Agree on a larger bound if the operation needs it; do not
   discover a long retry sequence through the normal user command.
3. Obtain authorization for the specific live access, or have the user run the probe. Keep
   credentials and account data outside tracked files. Mutations need an explicitly approved
   target and cleanup plan; permission to read does not authorize writes.
4. Capture the operation, relevant environment/configuration, duration, response status/shape,
   and underlying exception if it fails. Keep private details in ignored local evidence and a
   sanitized result in the issue. A timeout or generic failure is unresolved evidence, not a pass.
5. After a successful probe, integrate the call with deliberate timeout/retry limits and visible
   progress. Test failure handling offline as well. If the probe fails or cannot run, stop the
   integration and discuss the next diagnostic or an explicitly agreed alternative.

A successful probe is evidence for the tested configuration, not a guarantee of future service
availability. Keep live checks separate from the network-disabled automated suite. Existing
fixture-contract and regression requirements still apply; neither kind of test replaces the other.

### Mixed email-field probe

The isolated `scripts/probes/field_edit.py` accepts `--email-fields --custom-fields` to
prepare validation of emails together with the nine existing generic fields. Without `--apply`
it only prints the plan. With separately authorized `--apply`, it creates one synthetic contact,
updates and clears the selected fields, reads back both results, and deletes that synthetic contact.
It checks duplicate email counts, labels, a display name, and an untouched phone. Each request has
a 15-second deadline and no automatic retries; logs remain under ignored `.contacts-cli/logs/`.
Use a fresh `--log` path because evidence files are opened exclusively. This probe is separate
from enabling email JSON in normal commands; preparation and offline tests are not live evidence.

### Mixed phone-field probe

Add `--phone-fields` to the isolated probe's `--email-fields --custom-fields` options to
validate all eleven intended generic fields together. It creates one synthetic contact,
replaces and clears those fields, verifies both readbacks, and deletes only that contact.
The phone fixture includes a base number, two identical extension-42 entries, and an
extension-43 entry with a different label. Verification checks exact saved formatting,
extensions, labels, duplicate occurrence counts, and an unrelated external ID left outside
the update mask. It retains the same seven-request sequence, 15-second per-request deadline,
no automatic retries, and exclusive local evidence log.

Without `--apply` the probe is offline. Obtain separate authorization for live writes;
preparation and passing synthetic tests do not enable phone JSON in normal commands or
establish Google's behavior. The authorized December 1 probe passed before integration; see
[regression evidence](regression-coverage.md#generic-phone-json-adapter). `test_field_edit_probe.py` independently checks fixture masks
and preservation, exercises known-resource cleanup, and injects readback corruption to
verify that the probe rejects missing duplicates, changed extensions/labels/formatting,
lost unrelated data, and incomplete clearing.

## Packaging and live checks

`make build` creates the wheel and source archive. Inspect both archive listings to confirm that
they contain only intended package/project files. Private handoffs, tokens, OAuth clients, local
configuration, caches, and environments must be absent.

Live checks are separate and require explicit authorization. A read-only live check can compare
the complete preview with the Gmail label and contact UI in the authorized account, without
applying. A live write needs its own approval; verify additions, existing custom labels and other
contact data afterward, then confirm the next preview has no additions. Record evidence locally
without publishing personal data.

## GitHub Actions

[Tests workflow](../.github/workflows/ci.yml) runs on pushes, pull requests, and manual dispatch.
`run-name` explicitly uses the commit message for pushes, the PR title for pull requests,
and `Tests on <branch or tag> (manual run)` for manual runs. The workflow itself remains `Tests`.
Follow the [single-line commit convention](../CONTRIBUTING.md#commit-messages-and-run-titles):
the expression uses the entire message, so body paragraphs would also appear in the run title.
It does not extract or truncate the subject, and it does not use GitHub's implicit event-title
fallback for ordinary push or PR runs.

The local workflow contract checks the explicit expression for all three title sources; it
fails if the expression is replaced with the implicit fallback. It does not enforce commit
message content or simulate GitHub's rendering. Verify the displayed title when changing run-title behavior.
Existing run titles are not changed.

After pushing, let Actions run in parallel with normal work. Monitoring every run is not required;
check the exact commit when requested or when another task depends on the result. Report push
success separately from unverified CI status. Required local checks still run before pushing.

The explicit matrix covers Linux with Python 3.11 (the minimum supported version) and macOS with
Python 3.13. Each job installs the locked dependencies and runs `make check`, `make check-package`,
and whitespace checks. Actions are pinned to commit SHAs and uv to a specific version. Jobs have
read-only repository permissions, a 15-minute timeout, and require no Google credentials.

`make check-package` builds into a fresh temporary directory, checks both archives for private
filenames and required runtime modules, installs locked production dependencies and the wheel into
a separate environment, verifies imports come from that environment, and runs the CLI subprocess
suite again. Temporary files are removed afterward. Dependency installation may use the network;
Google-facing test paths are offline. Archive checks cover known private filename patterns and
required modules, not arbitrary secrets embedded in otherwise allowed files.

The CLI subprocess suite uses synthetic cases from [auth-errors.json](../tests/fixtures/auth-errors.json), with explicit client/token
paths outside Git. It runs outside the checkout with piped input. Cases check exit codes, useful
errors, absence of tracebacks and browser prompts, and that token files remain absent or unchanged.
The parent pytest socket restriction does not extend to child processes, so each child loads a
separate guard that blocks and records socket creation, DNS lookup, and browser requests. The
urllib3 local IPv6 import probe completes before the guard is installed; no Google modules or
credentials are loaded during that initialization. Independent tests prove socket and browser
attempts are rejected. The suite requires the guard's ready marker and no attempted actions.

Existing unit tests cover simulated OAuth denial, timeout, missing scopes, and refresh failures.
CI does not establish live Google consent behavior, account permissions, server normalization, or
contact correctness. Live account tests remain separate and require explicit authorization.

## CI routing

`scripts/ci_scope.py` permits lightweight checks when every changed file is root `README.md`,
root `CONTRIBUTING.md`, `tests/README.md`, or a `.md` file anywhere under `docs/`. New and nested
guides qualify without changing the classifier. Only the exact `tests/README.md` path is exempt
under `tests/`; fixtures and other Markdown there still require full checks. Other non-documentation
paths and mixed changes run full checks. `FULL_CHECK_DOCUMENTS` overrides these rules for explicit
automation-input exceptions; currently there are none. Keep fixtures and artifact-generation inputs outside
`docs/`, as described in [documentation paths](../CONTRIBUTING.md#documentation-paths).

Pushes compare the before/after commits across the entire push. Pull requests compare the merge
base with the PR head. Renames include both old and new paths. Manual runs, empty diffs, new
branches, and unavailable comparison history use full checks. Classification reads the event
file rather than interpolating event values into shell commands.

Documentation-only runs check local links and Markdown heading targets, including the tests README,
using Python's standard library, without uv setup, application dependencies, runtime tests, or
package builds. Other runs retain both OS/Python test jobs. `test_ci_scope.py` checks new/nested guides, mixed paths,
and explicit exceptions, and uses a temporary Git repository to verify multi-commit push ranges,
PR ranges, and renames independently of mocks.
Changing this workflow or its classifier therefore runs the full suite.

## Authorization timeout testing

The supported `--auth-timeout SECONDS` option is hidden from help. Use a positive integer to
shorten the browser authorization wait for manual testing:

```sh
./contacts-cli authorize --auth-timeout 5
```

All commands accept it before or after the command name, including commands that offer browser
authorization when a token is missing or lacks required scopes. The default is 300 seconds.
It changes only the browser authorization wait, not API request timeouts or token expiration.
If specified on both sides of the command, the value after the command takes precedence.

## Regression coverage and evidence

Detailed test contracts and historical evidence live in the [regression reference](regression-coverage.md).
Use its subsystem index rather than maintaining a second full list of regression topics here:

- [Contact input and importing](regression-coverage.md#contact-input-and-importing)
- [Duplication](regression-coverage.md#duplication)
- [Contact lookup and labels](regression-coverage.md#contact-lookup-and-labels)
- [Email and custom-field editing](regression-coverage.md#email-and-custom-field-editing)
- [Phone editing](regression-coverage.md#phone-editing)
- [Gmail sender searches](regression-coverage.md#gmail-sender-searches)
- [Presentation and interaction](regression-coverage.md#presentation-and-interaction)
- [Transport and diagnostics](regression-coverage.md#transport-and-diagnostics)
- [Testing infrastructure](regression-coverage.md#testing-infrastructure)

Record the tested behavior, fixture checks, evidence that the regression detects failure, and
limits of the result. Keep private logs outside Git. Historical suite counts are evidence for
that change, not a current coverage metric or a promise that live Google behavior is identical.

### Gmail participant read-only probe

For issue #12, `scripts/probes/gmail_participants.py` verifies the label/search metadata path before
collect-contact integration. It replaces the abandoned web-link experiment: Gmail rejected the
web conversation token as an API ID; no participant headers were retrieved by that experiment.
The query-mode probe passed a bounded live check on December 1, 2026: sending identities, two
result pages, and three From/To/Cc metadata reads succeeded without omissions. Request time totaled
2.732 seconds, including connection setup; this small sample does not establish large-scan latency.
The label-mode probe passed on December 2, 2026: sending identities, exact label resolution,
two result pages, and three metadata reads succeeded without omissions in 3.178 seconds of
operation time. Both runs were small samples, not full-scan or contact-saving acceptance tests.
See the [offline foundation](participant-discovery.md).

```sh
.venv/bin/python scripts/probes/gmail_participants.py --search 'from:example.com'
# Only after authorizing the account reads; choose a fresh private evidence path:
.venv/bin/python scripts/probes/gmail_participants.py --search 'from:example.com' \
  --page-size 2 --max-pages 2 --max-messages 3 \
  --run --log .contacts-cli/logs/discovery-probe-1.jsonl
```

Alternatively use `--label 'Exact Gmail Label'`. The probe reads sending identities (including the
primary account), and label definitions only in label mode. It lists at most two result pages and
reads at most five messages' From/To/Cc metadata. Defaults are one page of up to 100 IDs and up to
three header reads. It makes no contact requests, body/attachment reads, or Gmail changes.
It uses the existing authentication/transport and may refresh the local OAuth token. Each operation
has a 15-second deadline, with a 60-second total budget and no request retries. Without `--run`, no
credentials are loaded. Normal commands never call the probe.

Evidence is created exclusively with owner-only permissions under ignored local storage. It includes
addresses, name alternatives, header origins, IDs, warning details, timings and failures; do not
publish it. No results means header access remains unverified, not a successful empty acceptance
test. Malformed headers produce explicit omissions. The sample is never claimed to be full discovery.
`test_gmail_participant_probe.py` independently checks HTTP request contracts and rejects writes,
body formats and unrelated endpoints in the fake transport before testing the probe itself.

API contracts: [message listing](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list)
and [message metadata](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get).

### Inline field inputs and discovery

For inline parsing, existing JSON validation, edit outcomes, and help links:

```sh
uv run pytest tests/test_inline_fields.py tests/test_grouped_fields.py tests/test_field_edit.py \
  tests/test_contact_inputs.py tests/test_help_reference.py
```

`test_inline_fields.py` checks equivalence for every supported field, typed/nested inputs, generated-property rejection, independent repeated entries,
removal AND/OR semantics, and clear/select combinations. Field discovery must remain offline.
`test_grouped_fields.py` checks aliases, relative and nested paths, duplicate and overlapping
properties, and rejection of incomplete groups before authorization.
The [transcript review](usability-review.md#inline-generic-fields-and-field-discovery) adds real
CLI previews, repeat no-ops, cancellation, help, and terminal geometry checks.

For command discovery, run `tests/test_cli.py`, `tests/test_global_options.py`,
`tests/test_help_reference.py`, `tests/test_inline_fields.py` and
`tests/test_collect_email_transcripts.py`. These cover command grouping, option placement,
examples, terminal size boundaries, redirected output and the
[help transcript scenarios](usability-review.md#command-help-and-field-discovery).
