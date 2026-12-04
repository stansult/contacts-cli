# Participant discovery foundation

This is contributor documentation for [issue #12](https://github.com/stansult/contacts-cli/issues/12).
The `collect-contact` CLI supports discovery and local scan management. In a terminal, it
automatically opens session-local selection, combining, name review, shared assignment, and
existing-contact reconciliation before guarded creation or updates. See the [command reference](command-reference.md#collect-contact-discovery)
for usage. End-to-end live acceptance of shared assignment and saving remains separate from offline verification.

The bounded query-mode probe passed on December 1, 2026; label mode passed on December 2, 2026.
Each read two result pages and three messages' metadata without omissions. These were bounded
read-only samples, not full-scan or contact-saving acceptance tests. `collect-email` is unchanged.

## Scope and boundaries

| Component | Responsibility |
| --- | --- |
| `participants.py` | Effective settings, strict From/To/Cc parsing, address filtering, account identity |
| `discovery_store.py` | Private durable queues, candidates, warnings, outcome evidence, scan ownership |
| `participant_discovery.py` | Enumeration, progress events, pause/resume, workload consent, completeness |
| `discovery_ui.py` | Discovery prompts, progress, and read-only candidate previews |
| `discovery_requests.py` | Verified metadata-only request construction shared by adapter and probe |
| `gmail_discovery.py` | Live source with bounded reads and conservative HTTP error mapping |
| `collect_contact.py` | Discovery CLI preflight, saved-scan management, settings and result display |
| `scripts/probes/gmail_participants.py` | Explicitly opted-in, bounded live request verification |

The source interface supplies a verified account, one result page, or one message's metadata.
The coordinator has no API client, authorization flow, contact lookup, or write operation.
The production adapter uses existing `api.execute` reads: a 15-second deadline through the
production transport, with up to three SDK retries inside that budget. It maps only confirmed
message HTTP 404 to an omission and an HTTP 400 explicitly naming an invalid/expired page token
to a listing restart. Other errors remain failures. Existing collect-email behavior is unchanged.

Candidate combining and name decisions are available in the automatic local review stage.
Shared-field assignment follows candidate review when a source is supplied or selected interactively.
Current-contact reconciliation and guarded saving follow shared assignment (or candidate review
when no shared source is selected). The CLI exposes
`--list-scans`, `--resume [SCAN_ID]`, confirmed `--delete-scan SCAN_ID`, and `--scan-store PATH`.
Management is local; resume verifies the account before message access. Effective search criteria
are shown before scanning; new inputs are validated before authorization. `--apply` bypasses only eligible final save confirmation; it does not bypass review decisions.

## Discovery contract

- Enumerate all messages matching the original query or resolved Gmail label ID, including Spam
  and Trash. Never prune messages based on known participants or excluded senders: their other
  headers may introduce new people.
- Parse From, To, and Cc independently. Skip an entire malformed or repeated header, record the
  omission, and retain other valid headers. Missing From is a gap; absent To/Cc and empty recipient
  groups are allowed. A structurally incomplete response or mismatched message ID stops the scan
  with that message still pending.
- Deduplicate addresses case-insensitively; preserve dots and plus tags. Exclude saved own sending
  identities and explicit exact/wildcard exclusions per address, regardless of its header.
- Preserve unique display-name alternatives, comparing case and repeated whitespace equivalently.
  Do not derive names from mailbox addresses or use a name that just repeats the email address.
- Record one occurrence per address per inspected message, its header origins, and up to five
  example message IDs. Keep all distinct normalized name alternatives. Do not persist raw headers,
  subjects, bodies, attachments, or credentials.
- With `exclude_other`, extract supported positive from:/to:/cc: address/domain criteria and match
  candidates against their union, regardless of the candidate's header. Unsupported criteria stop
  preparation instead of silently narrowing results. The existing collect-email parser keeps its
  non-strict From/To behavior. These criteria are not an evaluation of the complete Gmail query.

## Checkpoints and ownership

The default store is `.contacts-cli/scans/discovery.sqlite3`, separate from the shared People API
request budget. It contains personal addresses, names, queries, account identity, and provenance;
keep it private and outside Git and distribution archives. New directories use mode 0700, database
and lock files 0600. The implementation targets the repository's Linux/macOS environments.

Each scan has an OS file lock. Another process may use a different scan, but cannot resume or delete
an active scan. Process death releases ownership automatically. Lock files are retained to avoid
races between different inodes. No database transaction spans network work, a prompt, or a wait.

Transactions atomically save:

- each listed page's queued IDs and next-page position;
- each inspected message's candidates, warning state, progress counters, and processed marker.

A crash before commit leaves the operation pending; a crash after commit does not cause duplicate
counts on resume. Indexed queue access and transactional counters avoid recounting the complete
message queue for every progress update. Candidate numbers retain discovery order across resumes.

Resume verifies the primary Gmail account and uses the saved effective settings. Exclusion file
paths are not reread. Query/label/exclusion changes require a new scan. Unsupported versions, corrupt
state, and storage errors stop with guidance; they never silently reset the checkpoint. Scans remain
until explicitly deleted, with confirmation. Deletion is not a promise of forensic erasure from
backups or filesystem snapshots.

## Resume and changing mailboxes

Resume finishes pending IDs before requesting more pages. A specifically identified expired page
token allows one enumeration restart per invocation, skipping already inspected IDs. A repeated
pagination token or repeated expiration stops instead of looping indefinitely.

This is **not a mailbox snapshot**. Labels, message availability, and relative-date query results
can change while paused. Newly encountered IDs may join the scan; processed messages are not
refreshed. A fresh scan is the way to refresh previously inspected messages. Missing messages are
reported omissions. Exhausted or unrecoverable reads stop with saved progress.

Enumeration completion and clean discovery are different:

- **Complete:** pagination exhausted and every queued ID is accounted for.
- **Clean:** complete, with no missing-message or header omissions.
- **Partial:** the user chose to review before completion.

Only clean, completed discovery can be eligible for automatic saving, and only after downstream
review requirements are satisfied. Pending/uncertain save outcomes also block that eligibility.
The discovery coordinator never saves contacts; downstream collection review owns consent.

## Workload, interruption, and review

Establish workload by listing IDs before reading headers. Stop preliminary listing when
pagination ends, at least 500 unique IDs are saved, or ten pages have been fetched. Report
an enumerated count or a lower bound, never use Gmail's `resultSizeEstimate` for consent.
At 500 or more IDs, or an undetermined size after the page budget, require Continue/Stop
unless `--allow-large-scan` was supplied. Noninteractive refusal returns a nonzero status.
Consent is per invocation, including resume; completed scans only redisplay saved results.
The preliminary queue uses the existing transactions and cursor, so pausing does not discard IDs.
Once consent is established, drain queued IDs before fetching further pages. This bounded check
avoids scanning the whole mailbox just to determine its size. Counts describe listed IDs, not a
frozen mailbox snapshot. Do not show a precise percentage or ETA.

Progress shows inspected messages and unique candidates with the shared elapsed-time display.
Long completed/interrupted progress segments retain their measured duration. Pauses report
inspected and candidate counts plus a working resume command. The first Ctrl+C during discovery
offers Continue / Review incomplete results / Exit and resume.
A second Ctrl+C exits; the last committed checkpoint remains. Noninteractive interruption returns
130 without prompts or saving. A pause for review returns a result explicitly ineligible for
automatic saving. Later final confirmation remains mandatory for partial or incomplete results,
even with `--apply`.

Resume restores discovery and save-outcome evidence, not interactive review drafts. Combining,
names, shared assignments, and conflicts are reviewed again against current contacts. The outcome
journal stores operation identity, known target and pending/verified/failed/unverified/reconciled state; it
stores no approval. The saving coordinator records intent before a mutation and reconciles uncertain
creation results, never replaying them automatically.

## Verification

`test_participant_extraction.py`, `test_discovery_store.py`, `test_participant_discovery.py`,
`test_discovery_ui.py`, and `test_discovery_cleanup.py` exercise pure parsing, real SQLite
transactions, OS-lock crash release,
repeated pages, missing messages, interruption, resume, changing input/account protection, workload
consent, and incomplete-result gating. `test_gmail_participant_probe.py` checks actual client-built
requests through a separate strict fake HTTP boundary, probe limits, deadlines, and offline defaults.
The fake source and HTTP fixture contracts are checked independently of coordinator results.

Generate discovery-only transcripts without account access:

```sh
CONTACTS_CLI_DISCOVERY_TRANSCRIPTS=.contacts-cli/transcripts/discovery-review \
  .venv/bin/pytest -q tests/test_discovery_ui.py -k transcript
```

Use a fresh destination for each review. This export covers the discovery UI component.
For the complete CLI discovery flow, including local menus and long-list browsing, use:

```sh
CONTACTS_CLI_COLLECT_TRANSCRIPTS="$PWD/.contacts-cli/transcripts/collect-contact-review" \
  .venv/bin/pytest -q tests/test_collect_contact_transcripts.py
```

The export path must be absolute if it should remain outside pytest's temporary working directories.
The CLI transcript fixture uses synthetic accounts and the strict metadata HTTP boundary. Follow the usual [transcript-review criteria](usability-review.md).

Request contracts: [messages.list](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list),
[messages.get](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get).
No web-conversation-token conversion is assumed.

## Local resume picker

Bare `--resume` selects one local checkpoint before authorization. Group incomplete scans first,
then completed scans for saved-result viewing; sort by descending update time within each group,
using ID as a deterministic tie-breaker. Keep continuous selection numbers and existing compact,
full and paginated views. Measure the combined groups against terminal height, accounting for
wrapped lines, and shorten group previews when needed. The picker owns compaction: its
prepared preview must not be shortened again by the shared renderer. Count only scan records,
never group headings or omission rows. When the full list fits, show both groups in full.
Show a shared account once and omit redundant row status; keep per-scan accounts for mixed stores and preserve omission notices.
Enter never selects a default, even for a single scan. `q`/EOF cancel;
Ctrl+C returns the usual interrupted status. Redirected execution requires an explicit ID.
After selection, reuse explicit-resume account verification, scan locking and workload consent.
Picking a scan does not authorize contact changes or alter its saved settings.

`test_scan_picker.py` verifies real local checkpoint ordering, selection and navigation through
CLI execution and the independently validated fake Gmail HTTP boundary. It covers empty stores,
single-item defaults, invalid input, cancellation, completed and incomplete routing, custom stores,
and wrong-account rejection. `CONTACTS_CLI_PICKER_TRANSCRIPTS` exports synthetic picker scenarios
for review; never export live account data as public fixtures.

## Session-local candidate review

`candidate_review.py` owns a pure proposal plan; `candidate_review_ui.py` supplies selection,
combining/undo, and name controls on one editable preview. Neither accepts an API client or a checkpoint writer.
The command passes a discovery result and its saved settings after account checks and either
discovery or opening saved participants. Review follows discovery automatically in a terminal;
`--email-label` supplies discovered-entry labels; noninteractive use requires `--apply`. Reject invalid combinations and
labels before authorization.

Group addresses using the conservative shared query-criteria parser with From/To/Cc support.
If safe grouping is unavailable, show one list; exclusion mode keeps its stricter preflight.
Partitioning never filters candidates or changes stable source numbers. A proposal retains all
source numbers and addresses; name equality is not identity. Undo restores the complete pre-combine
proposal state. Reselection creates a fresh plan. Direct proposal numbers open name review;
redraw the preview only after edits, combinations, or undo. Unresolved names remain visible in
this editable plan and still block the pure plan's Person conversion. Continue uses the existing
name picker for unresolved proposals in displayed order, then advances automatically. Returning
without a decision keeps earlier choices and restores the proposal menu; only actual edits require
a refreshed preview. Cancellation must not invoke shared loaders or saving callbacks. Closing review does not
convert or save the plan. An explicit Continue passes detached proposals to the save coordinator. Use existing full-name validation without component inference; defaults
do not invent labels or names. Preserve original discovery candidates and provenance unchanged.

No new external request shape is introduced by review. Existing-contact consolidation and saved-name
preservation belong to `collection_reconcile.py`, using the existing import helpers. Current review choices
are not persisted or treated as write consent, including for incomplete/omitted discovery results.

### Opening saved work

`--resume [SCAN_ID]` opens completed scans for review. Incomplete scans offer review of saved
participants (the default), continued scanning, or exit. Saved review does not call message
listing/metadata or change the checkpoint; account validation still runs. Continued scanning
uses the existing workload guard. Without a terminal, explicit resume retains scan-and-list
behavior. Bare `collect-contact` shows short source examples, with no store or account access.
Candidate review exposes Continue to matching/saving, or shared assignment when supplied.

`scan_reuse.py` compares effective discovery settings before interactive new-scan creation.
It excludes the descriptive label name from identity, but includes the resolved ID, exact query,
account, sending identities and normalized exclusions. It offers the latest matching record;
older choices reuse the existing picker with a filtered record set. Fresh is the Enter default;
EOF cancels. No scan is created before this choice, and redirected runs remain fresh scans.
Reuse choices bypass the redundant incomplete-resume menu, while normal scan locking, ownership,
workload guards and downstream save consent remain in force. Dates use local time and include
past/future years; the summary labels the existing timestamp as last updated.

### Review presentation

Keep one candidate heading for a single group, and separate group headings only when both
matching and other participants are present. Explain name alternatives once and show counts on
individual rows. The candidate list and introductory notices form one timestamped block. Menu
hints and validation errors derive from the same available actions and retained proposal numbers.
Do not repeat an unchanged proposal list after returning from name review, or insert another
preview-only confirmation stage. Keep resume instructions at discovery exits and failures;
transitions into partial review need no resume command.

## Shared-information assignment

`shared_information.py` validates the allowlisted Person fields, projects editable model data,
and assigns entries to explicit proposal-number sets. `SharedAssignments.people()` produces detached
Person-shaped proposals; it rejects changed candidate/source mappings and checks size limits.
Name edits retain scopes. Leaving shared review resets choices before combining/reselection.

`collect_contact.py` validates files before account access and supplies a lazy model loader to review.
The loader reuses `resolve_single_contact`, `get_contact(..., READ_FIELDS)`, and the existing source
validation and schema-based copy projection. It strips all metadata, including source-primary flags.
No new endpoint, scope, or request shape is introduced. Model snapshots are cached only within the
review session; no model information or assignments are written to discovery checkpoints.

`shared_information_ui.py` has no API access. It separates ordinary model fields, per-organization
components, and explicit phone selection, then shows shared entries once with recipient scopes.
File entries enter this assignment stage directly. Candidate review also exposes an interactive model choice, reusing the same resolver and field
picker as `--shared-from`. Enter preserves the current source; selecting a replacement model resets
assignments. Source reads remain lazy and never authorize writes. The saving stage
reconciles against fresh saved-contact data and obtains write consent independently.

## Matching, saving, and outcome evidence

`collection_reconcile.py` keeps identity (reviewed names and discovered emails) separate from
assigned shared fields. It reads established matching fields and full possible targets, rechecks
identity, consolidates unambiguous email ownership, and reuses grouped label/addition reviews,
duplicate choices, and `merge_values`/`choose_conflict`. Sparse candidate numbers survive every
stage. Saved targets receive one accumulated plan; unrelated saved records are never merged.

`collection_save.py` owns final consent and uses `create_label`, `create_contact`, and `apply_merge`
without changing their request shapes, scopes, or verification contracts. Creation callbacks
record returned IDs before readback; existing callers omit the optional callbacks. The callback
is not a new service operation. Preflight all updates before label writes, then recheck each update
through the existing writer. Only clean completion permits final-confirmation bypass with `--apply`.

`collection_outcomes.py` uses the existing outcomes table. Versioned operation identities contain
an attempt ID, source candidate numbers, operation kind, and a digest, not a copy of contact fields.
Statuses are pending, verified, failed, unverified, and reconciled. Reconciled means the user
identified an existing result, not that the prior fields were verified. Never infer absence from
an uncertain response; only explicit user reconciliation can authorize treating that attempt as
not saved. Known targets survive changing saved identity fields. Unknown journal formats or missing
candidate references stop rather than discard evidence. No schema migration or approval replay is
needed. Previously recorded opaque experimental outcome identities fail with diagnostic guidance.

Existing People request shapes are reused throughout; no new live account probe was run for this
integration. Offline fake-HTTP and real SQLite tests verify orchestration, while account-specific
end-to-end acceptance remains user-run.

### Company-only proposals and model reuse

Name review can explicitly choose a company instead of a personal name. This emits an organization
entry and no `names` field. Company choices are session-local, participate in combine/undo, and
remain outside person-identity matching. Different companies require a fresh choice when combined.
Selected model/file organization details with the same normalized company name augment the bare
proposal company; distinct roles and other companies remain separate. Model data stays unchanged.

### Deferred: model photo/logo copying

Allow explicitly selecting a model contact's custom photo, useful for company logos. This is not
part of current shared-field support. Before implementation, establish the photo read/write and
verification contract, recipient selection, and conflict behavior for existing photos (keep by
default). Photo writes are separate from ordinary contact fields, so partial successes must be
reported accurately. Do not copy default avatars or change the model contact. Reuse the existing
duplicate command's photo handling where applicable, after reviewing its contract.
