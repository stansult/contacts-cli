# Offline usability review

Generate and review synthetic command interactions before asking someone to repeat them against
live contacts. This supplements behavioral tests; passing assertions do not prove readable output.

## Generate a collection

From the repository root, after the normal `uv sync --locked` setup:

```sh
make review-transcripts
```

Each run creates a new folder under `.contacts-cli/transcripts/` and prints its `INDEX.md` path.
Folder timestamps are UTC. Existing collections are preserved. The whole directory is ignored by
Git and excluded from distribution archives; never force-add it.

The collection covers generic field editing and email/phone commands. It is not yet a catalog of
every CLI command. Add representative cases as other command families receive usability work.

| Command family | Representative interactions |
| --- | --- |
| Generic fields | Add/remove, unchanged inputs, label replacements, Keep both, subset decisions, reselection, ambiguous saved entries, invalid input, cancellation/EOF, write rejection, singleton replacement, mixed fields, long lists |
| Email and phone edits | Single/batch additions and removals, mixed existing/missing entries, equivalent inputs, successful-command reruns, Keep/Replace, accept/keep remaining conflicts, reselection, cancellation, primary-preserving duplicate consolidation, duplicate removal, partial rejection |
| Email and phone listings | Duplicate references, empty contacts, compact/full/page views, explicit wide and narrow terminal sizes |
| Phone-specific cases | Distinct extensions, equivalent extension spellings, wildcard extension removal, international formatting with unsupported local numbers, formatting partial failure |
| Command discovery and email collection | Root/collection help, plural help, missing or conflicting arguments, source/destination distinction, grouped/plain searches, exclusions, selection/Back, cancellation, no-ops, interrupted discovery, rejected/unverified saves, redirected preview and explicit apply |

| Artifact | Purpose |
| --- | --- |
| `INDEX.md` | Scenario descriptions, outcome checks, and links to readable transcripts |
| `<scenario>-<geometry>.txt` | Combined stdout/stderr with echoed answers and resolved carriage-return redraws |
| `<scenario>-<geometry>.raw.txt` | Captured stream before redraw resolution; temporary paths use `<fixtures>` |
| `<scenario>-<geometry>.json` | Input JSON, command, geometry, answers, expected outcome, before/after contacts, and fake-write count |
| `manifest.json` | Git commit, dirty-state flag, source fingerprint, generation time, and pytest result |
| `pytest.log` | Test diagnostics, including failures that prevented a transcript from completing |
| `REVIEW.md` | Reviewer-written findings, fixes, remaining questions, and verification evidence |

Generation fails if scenario assertions fail. A failed collection remains available for diagnosis;
consult its pytest result rather than treating the existence of an index as success. `REVIEW.md`
is written during actual review, never automatically filled with a claim of approval.

## What is exercised

The scenarios invoke the actual CLI with the existing, independently tested `FakeGoogle` HTTP
transport. They assert exit status, fake-write counts, expected changed fields, and preservation of
unrelated contact fields. Authorization is replaced with the fake API and pytest disables network
sockets. No live account, credentials, browser, or contact changes are involved.

Answers are explicit. Unexpected prompts, unused answers, and an unexpected end to paging fail the
scenario. A page-navigation instruction traverses the actual generated pages and records the real
`p`, `n`, and Enter answers. It does not choose mutation decisions. Field inputs and intentional
scenario combinations live in `tests/fixtures/usability-scenarios.json` and
`tests/fixtures/usability-email-phone.json`, plus labels and custom fields in
`tests/fixtures/usability-label-custom.json`; the runner lives in
`tests/test_usability_transcripts.py`. Normal `make check` runs their assertions without exporting
permanent artifacts. `tests/transcript_capture.py` is reusable capture infrastructure.
`tests/fixtures/usability-collect-email.json` and `tests/test_collect_email_transcripts.py` supply
command-discovery and sender-collection scenarios to the same generator and index.

Capture contracts are tested independently in `tests/test_transcript_capture.py`: answer echo,
missing/extra responses, EOF, pager boundaries, carriage-return handling, artifact contents, and
failure status. Existing fixture-contract tests establish fake transport replacement and etag
semantics independently of the CLI scenarios. Contact-specific write rejection is checked directly
against the fake transport before relying on it for partial-success scenarios. Per-contact starting
overrides model mixed states; optional reruns assert no extra prompts, writes, or data changes.
Synthetic saved names include display names so single-contact output reflects normal API responses.
Label scenarios seed account groups separately from contact memberships. Assertions preserve group
names/definitions and unrelated account contacts, including cancellation and membership removal.
Account-only scenarios omit contact targets entirely. The last-membership rejection contract is
checked directly against the fake transport, including preservation and a subsequent allowed removal.

The label/custom-field collection covers account creation/listing, case choices, wildcard removal,
subset selection, exact-pair duplicates, case-variant pairs, mixed unchanged contacts, cancellation,
return to selection, partial failures, repeat no-ops, full views, and paging. It complements existing
focused error-policy tests; it does not enumerate every possible service failure.

### Limits

- Wall timestamps use a fixed synthetic date/time. Durations and generated diagnostic filenames
  remain test-run values, not real-service performance measurements.
- Background spinner animation is disabled; actual progress start/finish rendering still runs.
- Readable text resolves carriage-return overwrites and trims trailing padding. It preserves blank
  lines and indentation. The raw artifact retains redraw sequences for inspection.
- This is not a PTY or ANSI emulator. The pager uses the specified dimensions, but terminal soft
  wrapping outside paged output, cursor editing, animation, font rendering, and screen-reader
  behavior still require terminal testing.
- These are fixture-backed interactions, not proof of Google's current behavior or account state.
- Commands contain `<fixtures>` placeholders. They document the test invocation and should not be
  pasted into a live account. Inputs and starting states are recorded in the accompanying JSON.

## Automated checks and usability judgment

Automate established, observable contracts; review whether the complete interaction makes sense.

| Area | Automated coverage | Review judgment |
| --- | --- | --- |
| Outcomes | Selected changes are saved, unrelated fields survive, cancellation performs no writes | Does the output clearly distinguish planned changes from saved results? |
| Capture infrastructure | Answers are echoed, unexpected prompts fail, meaningful output is preserved | Is the captured interaction representative of real use? |
| Navigation and selection | Valid page controls, stable item numbers, explicit defaults, and correct return paths | Is the path unnecessarily long or difficult to follow? |
| Presentation | Focused checks for agreed contracts, such as shared details appearing once | Is grouping helpful, context sufficient, and repetition justified? |
| Confirmed findings | A regression test observes the specific defect and fails without the fix where practical | Does the fix improve the whole flow without making another case confusing? |

Prefer semantic assertions and small exact-text checks when the wording itself is the contract.
Do not freeze entire transcripts as exact snapshots: harmless changes create noisy diffs and make
blanket approval tempting. Nor should every cosmetic preference become a permanent test rule.

Scenario assertions run in `make check`; exporting transcripts and reviewing usability remain
separate steps. Expand scenarios and their outcome assertions together. Turn concrete review
findings into focused regression tests, while retaining judgment-based review for clarity,
repetition, decision effort, and overall flow. Passing tests are never automatic usability approval.

## When to review transcripts

Use change-based triggers, not a calendar schedule. Automated scenario assertions run on every
full `make check`; generating and reading transcripts is a separate usability review.

| Trigger | Review scope |
| --- | --- |
| New command or interaction flow | All representative scenarios for that feature |
| Changes to previews, prompts, selection, conflicts, or summaries | Affected scenarios, including cancellation and no-op cases |
| Shared rendering, pagination, or selection changes | Representative scenarios across every affected command family |
| Several small UI fixes accumulate | One broader review of the affected flows before committing the batch |
| Internal changes with no expected output impact | Automated tests; no manual transcript review required |

Before calling a substantial feature complete or asking the user to test it live, review its
transcripts. Add representative scenarios when coverage is missing. A shared change must not be
reviewed only through the command that exposed it: include simple and complex interactions from
other affected families, with compact, full, and paginated output where applicable.

Within the approved scope, the implementer handles routine review findings and verification.
Engage the user for ambiguous behavior or presentation decisions that need their judgment, not
for routine review work. Record the reviewed scope and findings using the workflow below;
retain generated output only as long as needed under the cleanup rules.

## Review criteria

Use judgment about the complete interaction, informed by the established CLI conventions:

1. **Decisions:** every option states its effect and scope; the Enter default is clear. Available
   keys and accepted keys agree. Local saved-entry choices are distinct from batch selections.
2. **Stages:** proposed, selected, saved, verified, unchanged, cancelled, and failed are distinguishable.
   Review never implies that a change has already been saved.
3. **Grouping:** shared information appears once where useful, while differing values remain visible.
   Grouping must not hide conflicts or broaden a user's selection.
4. **Numbering:** stable numbers identify selectable items; informational rows are visibly different.
5. **Layout:** meaningful blank lines, aligned details, restrained timestamps, useful page sizes,
   repeated continuation context, and navigation appropriate to the current page.
6. **Proportion:** simple cases remain concise; complex cases expose enough information to decide.
   Avoid summaries dominated by zero counts or repeated identical details.
7. **Effort:** avoid redundant prompts and forced individual decisions where safe grouped review exists.
8. **Outcomes:** explain what changed, what remained unchanged, and what failed or is uncertain, with
   a useful next step where needed.

Do not turn these into rigid snapshot rules. A transcript can be correct but confusing, or look
verbose because the extra context is necessary for a safe decision. Distinguish correctness bugs,
clear usability defects, and optional cosmetic preferences.

## Review and change workflow

1. Choose the scope using the triggers above. Generate a baseline and inspect every scenario in
   that scope, including narrow layouts and error paths. Record any unreviewed scenarios explicitly.
2. Record findings in that collection's `REVIEW.md`, citing scenario names and concrete output.
   Include reviewed cases with no finding; do not infer usability approval from green tests.
3. Within the approved scope, fix clear issues and add focused regressions. Establish that those
   regressions fail before the fix where practical. Update product documentation when wording or
   behavior conventions change. Follow the repository's normal bug lifecycle for tracked bugs;
   local findings do not authorize creating external issues or publishing changes.
4. Ask the user only when competing workflows, behavioral scope, or unresolved preferences require
   their judgment. A different cosmetic style alone is not a reason to interrupt review.
5. Regenerate into a fresh folder, inspect the affected flows and unchanged representative cases,
   and link baseline and final evidence in the review notes. Run the relevant checks before delivery.
6. Summarize findings, fixes, limitations, and genuine unresolved decisions. Leave artifacts local.

## Retention and cleanup

Generated transcripts are temporary review evidence, not permanent repository fixtures.

- Keep the baseline and final reviewed collection until the changes are committed and the
  corresponding CI checks pass. Keep evidence for unresolved findings until they are resolved.
- Before cleanup, preserve useful findings, decisions, and regression evidence in tracked tests
  and project documentation or the applicable bug record. Local transcript paths alone are not
  durable evidence after deletion.
- Once that evidence is preserved, reviewed collections can be removed. Routine output need not
  accumulate indefinitely; keep a collection longer only when it supports an active investigation.
- Generation never deletes older collections automatically. Cleanup is a separate, explicit action.

The scenarios can generate fresh output later. Reproducing historical behavior requires the
corresponding source revision; a dirty-state fingerprint identifies a collection's source but
does not preserve uncommitted code. Durations and other run-specific values may differ.

The reusable principle is to review recorded synthetic interactions alongside correctness tests.
Other projects should use their own product entry points and fixture contracts; this command,
terminal capture, and contact data are specific to contacts-cli, not a required cross-project format.

### Whole-contact removal

`tests/fixtures/usability-contact-removal.json` adds single-contact confirmation/cancellation,
subset and return-to-selection paths, long full/page previews, explicit apply, and a rejected
contact followed by successful continuation. Review that numbers identify whole contacts,
confirmation names Trash, and recovery guidance does not claim an API restore capability.
The runner records and checks exact deleted-resource sets, preserving unrelated account data.

### Generic custom-field JSON

`tests/fixtures/usability-field-custom.json` covers exact-pair no-op reruns, case-variant context,
same-key/different-value and ordinary `Created` additions, batch subsets, long grouped previews,
individual duplicate removal, case-insensitive removal, partial clearing, reselection, and mixed
custom/website edits including cancellation after a conflict decision. Inspect that informational
saved pairs are unnumbered and removal case markers stay with the relevant choices.

### Full contact inspection

`tests/fixtures/usability-contact-all.json` covers `list-contact --all-fields` for one contact
and a long batch with page/full browsing. Review multiline Notes, duplicate custom entries,
alignment, continued contact context, and read-only viewer exit behavior. The original compact
listing remains covered separately by `test_list_contact.py`.
The same catalog also exercises identifier-file compact/full listings, overlap ordering, and
ambiguous identifier selection. Check that resolver numbers survive into the final listing and
that unambiguous inputs do not produce a duplicate preliminary list.

Long full-contact reviews also cover field-aware pagination: the first page contains contact
data, complete addresses stay together when space allows, and oversized notes repeat their field
context. Check formatted addresses for duplicate text and preserved extra components. Tiny-screen
checks prioritize no lost content; a context larger than the screen cannot repeat usefully.

### Generic email JSON

`tests/fixtures/usability-field-email.json` covers satisfied duplicate no-ops, grouped label
replacement, individual Keep/Replace, choosing one saved duplicate, Keep both, partial clearing,
mixed-field cancellation, and long addition groups at normal and narrow terminal sizes.
Review that saved spelling and omitted details remain visible, duplicate targets are explicit,
selection numbers stay stable, and review decisions do not imply an early save.

### Generic phone JSON

`usability-field-phone.json` exercises normalized duplicate no-ops, grouped label replacement,
individual Keep/Replace, ambiguous saved-entry choice, Keep both, partial clear, mixed cancellation,
and long additions with subset selection at standard/narrow terminal sizes. Check that extensions
remain visible, stored phone formatting survives replacement, and only selectable edits have numbers.

### Independent field-group review

The generic phone catalog also covers mixed email/phone groups: immediate individual review,
cancellation before the next group, subset decisions with one remaining entry, and consistent
proposal/selected order when existing custom fields precede new fields. Review the combined flow,
not just each prompt: `i` should finish the current independent group before another appears.
Overlapping edits still need original-order planning; focused regression tests exercise that
dependency and changed-snapshot rejection separately.

### Participant discovery foundation

The isolated discovery UI has a separate seven-case catalog in
`tests/fixtures/discovery-review.json`, exercised by `tests/test_discovery_ui.py`.
It covers complete scans, pause/exit/review/continue, large-scan acceptance/refusal, invalid answers,
and malformed-header omissions. The full entry-point catalog, `collect-contact-review.json`,
adds query/label execution, workload consent, interruption, and compact/full/paged result views.
Run `tests/test_collect_contact_transcripts.py` with `CONTACTS_CLI_COLLECT_TRANSCRIPTS` set to an
absolute fresh export directory. The component catalog covers discovery; full CLI transcripts
continue into automatic candidate review. Neither has a contact-saving flow. Export to a fresh
directory with
`CONTACTS_CLI_DISCOVERY_TRANSCRIPTS` as shown in the
[foundation guide](participant-discovery.md#verification).

Check that counted IDs are distinguished from inspected messages, incomplete results remain explicit, interruption
preserves progress, and scanning never implies saved contacts. Multiple observed names remain
unresolved until name review. Check that menu rows have no timestamps, full/page viewing returns
to candidate selection, and viewing never selects an entry.

Discovery cleanup review also covers completed-scan review, copyable repository/installed resume
commands, shared-account headings, singular counts, and retained duration when progress restarts.
Candidate rows summarize multiple observed names; selecting a candidate and entering its number
opens its name choices with full/page viewing when needed. Redirected output preserves every name.
Large-scan consent must precede header reads, even when Gmail reports a misleading small estimate;
local tests cover bounded preliminary pagination. Incomplete resume defaults to saved-participant
review without message reads or checkpoint updates; only **Continue scanning** enters discovery.
Check that candidate review offers continuing to matching and saving, without obsolete
coming-soon notices or repeated pre-save disclaimers.

The resume-picker scenarios in `test_scan_picker.py` export with
`CONTACTS_CLI_PICKER_TRANSCRIPTS` set to a fresh absolute directory. Review incomplete/completed
headings, newest-first ordering, continuous numbers, no default selection, invalid answers,
full/page return menus, and the transition from selection to saved results or active discovery.
The picker must not authorize or contact Google until one scan has been selected.

Include several small scan groups whose combined rendered height overflows the terminal;
check that pages are offered, the preview stays compact, and account/status context is not
repeated unnecessarily. Check observed-name overflow with exactly one hidden name as well
as several hidden names.

For picker geometry, export the `geometry-*` scenarios from `test_scan_picker.py` and compare
24-, 40-, and 65-line terminals, including narrow terminals with wrapped queries. Both groups
must remain visible; hidden counts exclude headings. A list fitting a tall terminal should
remain complete rather than falling back to the shared renderer's fixed compaction threshold.

## Candidate contact review

Set `CONTACTS_CLI_CANDIDATE_TRANSCRIPTS` to a fresh absolute ignored directory and run
`tests/test_candidate_review_cli.py` to capture review scenarios. Check matching/other groups,
stable numbers, combining across groups, undo restoring prior names, blank/alternative/typed names,
reselection resetting the plan, and full/page browsing returning to the right prompt. Include many
observed names and incomplete discovery. Confirm a single editable proposal preview, with direct
contact-number name review and Enter/q to close. Combining and undo controls appear only when
available; errors must not advertise hidden actions. Returning from name review without an edit
must not repeat the list. Candidate headings and introductory notes use one timestamp; check
single-group headings, name-count explanations, and no extra blank line after partial-scan choice.
Resume guidance belongs at scan exits, not transitions into review. Bare-command examples must
use the runnable launcher, including proper quoting for paths containing spaces.

## Shared-information review

Set `CONTACTS_CLI_SHARED_TRANSCRIPTS` to a fresh ignored directory and run
`tests/test_shared_information_ui.py`. Review destination subsets, explicit field selection,
name edits preserving copied information, reset consent, and narrow/tall terminals. The one flat
field list includes phones; `all` explicitly includes them. Field and destination numbers belong to
separately named prompts. Full/page views preserve multiline notes, addresses and all entries.
Back returns locally without applying an unfinished bundle. Continuing opens existing-contact
matching and final save review. See the simplified-flow findings below for current scenario paths.

## Collection matching and saving

Set `CONTACTS_CLI_SAVE_TRANSCRIPTS` to a fresh absolute ignored directory and run
`tests/test_collection_saving.py`. Review creation, existing matches, two proposals aimed at one
saved contact, shared-field subsets, grouped additions/email-label changes, cancellation and
return to review. Include partial success, uncertain saves and their resume reconciliation.

Check that matching uses candidate identity rather than shared information; proposals remain
identifiable after target consolidation. The final preview distinguishes new contacts from updates,
shows assigned information and requested contact labels, and never treats viewing as consent.
Interrupted or uncertain writes must identify available evidence and require a fresh decision,
without promising rollback or silently creating a replacement. Check compact/full views in
38×12, 90×24 and 140×65 terminals. Raw transcripts remain disposable ignored artifacts.

The initial offline review checked shared subsets, consolidated targets, creation and resume,
conflict cancellation, grouped choices and uncertain-create reconciliation. It led to shorter
nonzero completion counts and existing-target update headings instead of a misleading new-contact
heading. These are synthetic observations; live account acceptance remains separate.


## Matching saved scans

Run `tests/test_scan_reuse.py` with `CONTACTS_CLI_SCAN_REUSE_TRANSCRIPTS` pointing to a fresh
absolute ignored directory to capture the matching-scan picker in narrow, normal and tall terminals.
Check one summary before scanning, explicit fresh as the Enter default, no continue choice for
completed scans, older choices restricted to matching settings, accurate hidden counts, and
full/page return to selection. Saved-result review must not repeat the incomplete-resume choice.
Check local-year dates, singular counts and omission notices. The last-updated timestamp must not
be described as completion time. Cancelling either prompt must leave existing scans intact.


### Continue through pending names

Set `CONTACTS_CLI_CONTINUE_TRANSCRIPTS` to a fresh ignored directory and run
`tests/test_candidate_continue.py`. Check a combined proposal and multiple unresolved names:
Continue opens name review directly, skips resolved names, then advances without a repeated
proposal list or another Continue. Enter returns once and retains previous decisions; returning
before any edit restores only the menu. Direct-number editing still refreshes its edited preview.
Check typed, observed and blank names, EOF/cancellation, and transition into shared information.
No callback or shared-model read may occur while a name remains unresolved.

### Historical review: company-only proposals and interactive model selection

Reviewed synthetic company/model save transcripts exported with
`CONTACTS_CLI_SAVE_TRANSCRIPTS` from `test_collection_saving.py` (the `company_only` cases).
The candidate menu exposes model selection after combining; company selection explicitly leaves
personal names empty. Model component and phone prompts preserve their existing defaults, source
replacement announces its reset, and final previews show selected company details once. Cancelled
confirmation performs no writes. Photo/logo copying is deferred in the
[discovery design](participant-discovery.md#deferred-model-photologo-copying).
These are offline transcripts; live acceptance remains separate.

## Historical collection cross-stage review

Use the existing discovery, candidate, shared, continue, scan-reuse and save exporters together.
For example, choose a fresh absolute directory (never reuse a prior baseline or final collection):

```sh
review_dir="$PWD/.contacts-cli/transcripts/collect-contact-$(date +%Y%m%d-%H%M%S)"
CONTACTS_CLI_COLLECT_TRANSCRIPTS="$review_dir/discovery" \
CONTACTS_CLI_CANDIDATE_TRANSCRIPTS="$review_dir/candidate" \
CONTACTS_CLI_SHARED_TRANSCRIPTS="$review_dir/shared" \
CONTACTS_CLI_CONTINUE_TRANSCRIPTS="$review_dir/continue" \
CONTACTS_CLI_SCAN_REUSE_TRANSCRIPTS="$review_dir/reuse" \
CONTACTS_CLI_SAVE_TRANSCRIPTS="$review_dir/saving" \
  .venv/bin/pytest -q tests/test_collect_contact_transcripts.py \
  tests/test_candidate_review_cli.py tests/test_shared_information_ui.py \
  tests/test_candidate_continue.py tests/test_scan_reuse.py \
  tests/test_collection_saving.py tests/test_collection_review_paths.py
```

These existing exporters have different artifact formats: saving scenarios append successive
invocations to one readable transcript; component exporters also retain raw text and metadata.
Record the revision/fingerprint and reviewed subset in the collection's review notes. Component
scenarios without a saving callback are isolated UI tests, not complete command demonstrations;
their disabled-saving notice is not shown by the production CLI. Use full CLI saving transcripts
to assess the actual transition to matching and final confirmation.

`tests/fixtures/collection-review-paths.json` specifies intentional cross-stage combinations:
company-only combining followed by final-confirmation return and undo; model recipient exclusion
followed by backtracking and combining; and abandoning model selection while preserving a file
source and its recipient scope. Outcome assertions verify no writes, preserved model data, empty
save journals on cancellation, and model reads only when requested. They complement existing
creation, merge, uncertainty, resume, shared-data and geometry tests instead of generating every
possible permutation.

### Findings from the expanded offline review

| Finding | Change and regression evidence |
| --- | --- |
| Final confirmation offered “Return to selection” but reopened proposal/shared review | Collection-specific return wording; existing field commands retain their selection wording |
| Blank lines accumulated between duplicate/conflict review and final preview | Collection coordinator owns block separation; creation, merge and label-conflict regressions |
| One merge preview had several timestamps | One timestamp for the target, selected proposals and available additions |
| Ambiguous matches offered the same merge action before and after choosing a target | First action explicitly chooses a saved contact to review; the following review still shows its changes |
| Failure summaries used bare proposal numbers, zero counts and “Import failures” | Proposal number plus name/email (or contact label), nonzero save counts, unnumbered results and accurate uncertainty guidance |
| Full save-preview details drifted left with two-digit numbering | Creation and update details align with their contact names; three terminal-size regressions fail before the fix |
| A candidate group heading could be stranded on the preceding page | Explicit group-heading rows reuse repeated page context; 38×12, 90×24 and 140×65 regression cases preserve all addresses |

The review also checked unchanged flows: complete/no-op scans, partial discovery, cancellation,
separate creation, combined company/model creation, recipient subsets, name alternatives, undo,
matching-scan selection, and uncertain-save reconciliation. Full edited-field values in the final
merge preview remain intentional readback context. Tiny terminals may split a large field across
pages; continued headings and all data remain available. This is a representative interaction
review, not exhaustive combinatorial coverage or live Google/terminal verification.

### Historical company source selection in collection review

The collection-saving scenarios `test_existing_company_choice_is_scoped_and_source_unchanged`,
`test_existing_company_return_preserves_proposal`, and
`test_company_choice_ambiguous_lookup_and_multiple_organizations` cover proposal-local company
copying, field defaults, existing shared assignments, return without changes, and explicit source
selection. Export their readable interactions with `CONTACTS_CLI_SAVE_TRANSCRIPTS` and a focused
pytest selection. Review that the local company acceptance is distinct from final Google saving,
that the source is clearly read-only, and that other proposals retain their assignments.

For company-source follow-ups, include combined proposals with multiple company entries, different
source contacts sharing a company, manual search after suggestions, and lookup misses followed by
a successful retry. Confirm that source identities and office differences remain visible, blank
typed name/company input returns locally, and back/cancel never changes proposal information.
Include existing shared assignments to confirm proposal-local copying remains isolated.

## Simplified collection draft flow

This redesign supersedes the interactive shared-assignment, company-component, subset-combining,
and undo-menu walkthroughs above. Their historical findings remain useful; current controls are
in the [command reference](command-reference.md#collect-contact-discovery) and
[redesign contract](collect-contact-redesign.md).

Review current transcripts from `test_collection_review_paths.py`, `test_collection_saving.py`,
`test_collection_redesign.py`, and `test_shared_information_ui.py`. Export with
`CONTACTS_CLI_SAVE_TRANSCRIPTS` and `CONTACTS_CLI_SHARED_TRANSCRIPTS` to a fresh ignored or temporary
folder. The intentional path file covers combined-company → Back → separate, copied subset →
reset declined/accepted → combined, and supplied-file → cancelled source lookup → final Back.

For a mix of existing and new contacts, review both possible orders in
`test_mixed_contacts_match_details_and_save_order`. Check that Continue makes the separate
contact choice explicit, that the name match shows both email addresses, and that the final
preview shows only the added email on the update. Follow each contact from draft number to
Create or Update and verify that progress follows the same order. Check the single-match
Update key, multiple numbered matches, label-only updates, Undo combination, Back and Cancel.

The offline review checks separate creation and repeat no-ops, company-only selection without
unrelated fields, optional copying, explicit targets, conflicts, final cancellation, deleted
results, uncertain writes, and compact/full/pages at 38×12, 90×24, and 140×65. It found and corrected:

- Field-selection Back skipped the source step. It now retains destinations and returns to source
  selection; backing out of source selection returns to destinations when there are several.
- Back during a copied-field conflict now returns to field selection with no partial draft edits.
- Action menus ran directly into detail lists. A single blank separates them, with aligned keys;
  no-company-suggestion screens avoid adding a second blank.
- The copying geometry fixture reset requested sizes to 90×24. It now verifies effective dimensions;
  captures were regenerated and inspected at actual narrow, typical, and tall sizes.
- Generic copying still described source reads as company/model reads. They now say source contact.

Company selection now returns directly to the draft; it never opens the field picker. A complete
separate-contact draft goes directly from Continue to matching and the final save preview.
Full edited-field values at final confirmation remain intentional verification context. These
are synthetic terminal reviews, not live Google acceptance or exhaustive option permutations.

### Saved-source search Back and prompt clarity

The live follow-up entered `t` at a saved-contact lookup after using it as a menu action, producing
a broad company search with no route back. The lookup now introduces **Search saved contacts** and
labels its input **Search text**. Result selection offers **Back to search** (also Enter), preserves
the draft, and keeps cancellation distinct. This adds no mandatory step and does not interpret
ordinary search text as an editor shortcut.

`test_source_search_results_back_retry_preserves_combined_draft` exercises company-name and copying
searches, twelve results, pages/full view, invalid selections, Back/Enter, a retry by ID, and unchanged
source/discovery/save state. Review these with `CONTACTS_CLI_SAVE_TRANSCRIPTS`; cancellation/EOF
coverage lives in `test_candidate_company.py`.

## Command discovery and collect-email review

The sender-collection catalog runs the real parser and CLI with the existing fake Google transport.
Help and argument failures must not authorize or make requests. Message-search fixtures explicitly
map queries to message IDs; they do not emulate Gmail's text-search semantics. Saving scenarios
check exact appended addresses, preserved original entries and unrelated fields, and repeat no-ops.
Rejection and post-write readback failure are independently checked against the fake transport.

The initial review found and corrected:

- Required-option errors did not explain that the Gmail source and destination contact are separate.
  Help and command-specific errors now describe both and show a complete example. Help points to
  `collect-contact` for discovering people and creating contacts.
- Plain-text searches displayed a technical “Ungrouped” note. They now explain that the list contains
  senders from matching Gmail messages and ask the user to review which belong on the contact.
- Empty results and successful-command reruns printed a zero-entry preview before the no-op message.
  The no-op now omits that empty preview, while retaining any malformed-message warnings.

Review the matching/other sender choice, exact and wildcard exclusions, subset selection and Back,
invalid answers, cancellation/EOF, explicit apply, redirected preview, interruption before saving,
and rejected versus unverified saves. Help is captured at 38×12, 90×24 and 140×65; long sender lists
exercise actual paging on a small terminal and full views on fitting layouts. The capture does not
emulate terminal soft wrapping of ordinary help text or animation.

Eight initial regressions failed against the previous wording/no-op output. Two follow-up
regressions caught the vague root command description and irrelevant valid-sender advice on a
malformed-only scan. All passed after the fixes. Reviewed baseline and final transcripts are temporary local evidence; the catalog and these
findings are durable. This review does not cover browser authorization, real Gmail search semantics,
or exhaustive sender-label ambiguity combinations.

## Inline generic fields and field discovery

`usability-inline-fields.json` exercises repeated company additions, structured-entry cancellation,
nested dates, AND properties within one removal object, OR across independent selectors, and
repeat no-ops. It uses the existing transport contract and checks complete contact outcomes.
The command-discovery catalog also captures `list-field`/`list-fields`, add/remove help, the field
catalog, and company/custom-field references. Local reference scenarios forbid authorization and
requests. Company definitions cover 38×12 paging and 80×24/140×65 full views.

Review found three presentation improvements: property descriptions needed indentation beneath
their paths, examples needed the executable and a target, and a narrow first page contained only
explanatory text. Descriptions and examples were corrected; type guidance now stays outside the
paginated list. A regression failed on the empty first page and passed after the correction.
Whole-entry removals remain explicit in help, reference text, and the actual removal preview. No new live API behavior is introduced; inline inputs feed the existing edit/review path.

The initial regression run failed for missing inline input and discovery support. A subsequent
controlled fault discarded earlier repeated entries; the independent-entry regression failed and
passed again with the correct implementation restored. Typed/path rejection and JSON equivalence
are covered in `test_inline_fields.py`; transcript assertions do not substitute for reading output.
Generated transcripts stay ignored and disposable; these catalogs and findings are durable.

The grouped-field review adds eight scenarios across the inline and command discovery catalogs.
On the same three-entry fixture, grouping a company and title offered one removal. Repeating
`--field` offered all three. We also checked selection of the second company, preservation of
a leading zero in a postal code, repeat runs, alias discovery, and invalid groups. A missing
value initially printed the entire command catalog. The revised error identifies the group
and missing property and shows usage for the affected command.

### Command help and field discovery

The root help scenarios exercise grouped commands at 42, 90 and 140 columns. Check that
each canonical command appears once, related actions stay together, and descriptions line
up even for `remove-custom-field`. Field help examples should be visible near the top and
copyable without explanatory text attached to a command.

Review the field catalog at 80×24 and 140×40 for aligned columns, at 40×60 for stacked
labels and aliases, and at 40×14 and 80×12 for compact previews, paging and full views.
The first pass exposed a split command name in the hint and short previews that showed
only a count. The revised previews keep the example intact and shorten rows when space
is tight. Check the company reference for examples before aliases, writable paths and rules.
The offline capability belongs in help. The catalog should have no authorization message.
