# Regression coverage and evidence

[Testing guide](testing.md) covers running checks and validating external calls. This reference
records fixture contracts, regression sensitivity, and the limits of automated and live evidence.
Issue lifecycle status belongs in GitHub Issues.

Each topic separates tested behavior, fixture checks, regression evidence, and limits where
recorded. Live evidence describes specific authorized checks; it does not establish behavior
for other accounts or future service versions. Historical test counts describe checks performed
at the time of a change, not current suite totals.

## Contents

- [Contact input and importing](#contact-input-and-importing)
- [Duplication](#duplication)
- [Contact lookup and labels](#contact-lookup-and-labels)
- [Email and custom-field editing](#email-and-custom-field-editing)
- [Generic field editing](#generic-field-editing)
- [Phone editing](#phone-editing)
- [Gmail sender searches](#gmail-sender-searches)
- [Presentation and interaction](#presentation-and-interaction)
- [Transport and diagnostics](#transport-and-diagnostics)
- [Testing infrastructure](#testing-infrastructure)

## Contact input and importing

### New-contact inputs

**Coverage**

- `test_contact_inputs.py` covers Person field/schema and value validation, partial dates,
  generated fields, singleton and size limits, malformed files, precise locations, inline/file
  exclusivity, and rejection before authorization.
- `test_contact_create.py` covers preview-only behavior, confirmation, label
  pagination/reuse/creation, sequential contact creation, independent readback, partial failures
  and no mutation retries.
- Creation-output tests cover readable previews, requested/saved mismatches, definite rejection,
  unknown write outcomes, interruptions during writing versus verification, partial batches, and
  labels created before contact processing stops.
- These cases verify that each failure prints one outcome without a second generic error from the
  CLI.
- Local validation command tests exercise one object, arrays, missing files, invalid field paths,
  file-only options and the silent plural alias.

**Fixture checks**

- The synthetic full-field fixture is checked independently against the bundled discovery schema
  and explicit expected values.
- The label fixture has independent storage, pagination, and duplicate-name conflict checks.
- All account interactions use the offline HTTP fixture.
- Authorization, connection and input functions are replaced with failing sentinels to verify
  validation remains offline and noninteractive.

### Contact creation selection

**Coverage**

- `test_contact_selection.py` exercises the shared number/range selector through `add-contact`:
  subsets, original input order/numbers, overlaps, invalid selections, reselection, cancellation,
  and end-of-input before any label or contact writes.
- It checks selected contact fields, labels, and absence of automatic custom fields, plus original
  input numbers and selected-only counts after failure or interruption.
- Single-contact confirmation, noninteractive previews, and `--apply` retain their existing
  behavior; validation still covers the full input.

**Regression evidence**

- Six subset/failure cases failed against the original all-or-nothing implementation before the
  change.

### Shared name input and verification

**Coverage**

- `test_name_options.py` covers full names and explicit first/last names in creation and
  duplication, including individual components, input conflicts, blank/control-character values,
  previews, and apply.
- Verification tests reject changed, lost, or unexpected explicit name components while accepting
  generated full names.

**Fixture checks**

- The name tests replay the synthetic readbacks in `fixtures/name-parsing.json` from the live
  probe below.
- The fake transport's configurable name response is independently checked for response/readback
  agreement and deep copying.

**Regression evidence**

- Sixteen cases failed against the previous code; existing duplicate expectations now require
  `unstructuredName` for `--name`.

### Live full-name parsing probe

**Live evidence**

- On 2026-11-21, an authorized isolated People API probe created four synthetic contacts using
  only `unstructuredName` for their names, read each back, then deleted each returned contact ID
  and verified a 404 on readback.
- All four retained the full `unstructuredName`.
- Requests were sequential, used 15-second operation bounds and no retries, and reused the CLI's
  credentials and transport.

| Supplied full name | Observed components |
| --- | --- |
| `Test Tester` | First: `Test`; last: `Tester` |
| `Test Middle Tester` | First: `Test`; middle: `Middle`; last: `Tester` |
| `Test` | First: `Test` only |
| `Test Tester-Smith` | Last: `Tester-Smith` retained |

**Limits**

- These observations establish those examples for the tested account, not a universal parsing rule
  for all cultures or compound surnames.

### Possible duplicates before contact creation

**Coverage**

- `test_contact_matches.py` covers normalized names, restricted company matching, email case and
  plus/dot distinctions, phone formatting with country/extension preservation, multiple matching
  contacts/reasons, and paginated reads.
- Invalid identities, malformed matching fields, and repeated identities/tokens stop creation.
- Command tests cover incoming duplicates, skip/create-separately/cancel, invalid answers and EOF,
  partial selection, skipped inputs, cancellation after earlier choices, and noninteractive
  preview versus apply.
- Every interactive test asserts no writes before each answer.
- The integrated read uses the existing bounded-read/retry policy, with progress across all pages.
- `test_duplicate_presentation.py` checks original input numbers with sparse matching inputs,
  inline matches with dash markers, retained match identities/reasons, and the separate numbered
  merge-target list.
- It also checks the import prompt and omission of redundant full names while preserving
  structured and phonetic names.

**Fixture checks**

- The contact-matching fixture contract checks the requested contact-only source, field mask, page
  size, and page traversal.
- Older partial-failure tests now use distinct synthetic contacts so they still reach their
  intended write/verification failure, rather than stopping at duplicate review.
- Existing independent contact-list fixture checks continue to cover the source matching data.

**Regression evidence**

- Nine command cases failed before integration.
- Temporarily disabling index lookup produced eight expected failures, including unsafe
  noninteractive creation; restoring lookup passed all 36 focused cases.
- The three updated presentation regressions failed against the previous output before
  implementation; the command case also verifies cancellation makes no writes.

**Live evidence**

- An authorized read-only probe on 2026-11-25 tested `people.connections.list` before integration,
  using the normal credentials/transport, contact-only sources, `pageSize=1000`, and
  `personFields=metadata,names,organizations,emailAddresses,phoneNumbers`.
- Two pages returned 1,000 records each in 0.93s and 0.71s, with a continuation token and valid
  resource names.
- The probe used one attempt per page and a 15-second deadline; it saved no contact details.

**Limits**

- This validates list access and request shape, not a live creation or duplicate-choice workflow.

### Duplicate name matching

**Coverage**

- Duplicate-name regressions cover single-part names, compound given names, honorifics, full
  names, email/phone evidence, company-only identity, and inputs within the same import.
- The two-Josh review test verifies that an unchanged phone match cannot redirect a merge to an
  unrelated name-only match.

**Regression evidence**

- Restoring the old name rule made that regression fail; the corrected rule passes.

### Contact merge review

**Coverage**

- `test_contact_merge.py` covers additive property fills, conflict retention, repeated custom
  keys, Created preservation, no-op reruns, target choice/cancellation, input-to-input
  consolidation, multiple inputs sharing one target, label preservation, concurrency, partial
  failures, interrupts, primary choices, and readback loss.
- Merge outcome regressions also cover unchanged inputs and skipped/kept conflicts without final
  approval, existing/new/already-applied labels, mixed creation and unchanged targets, and
  repeated inputs that must retain earlier planned changes.
- Changes plus conflicts remain visible together.
- Prompt assertions inspect stderr as well as stdout; exhausted scripted answers detect unwanted
  extra prompts.

**Fixture checks**

- The independent fixture check exercises multi-field replacement on a second contact, proving
  that only the selected target and fields change and that its etag advances.
- Existing single-field update suites exercise the same fixture.
- Existing fixture contract tests independently verify target-specific updates and label
  membership writes.

**Regression evidence**

- A separate contract check reproduces the list API's 100-email/phone cap and verifies the
  complete individual read fallback; that regression failed before the fallback was added.
- Six command regressions failed before integration.
- Controlled faults that overwrite conflicting values without approval, bypass the pre-write
  reread, and skip verification caused one, one, and five intended test failures respectively.
- All faults were removed before the passing checks.
- Generated address properties and unexpected extra entries have a separate regression: it failed
  before permitting generated properties in changed fields while retaining expected values and
  entry counts.
- Eleven merge-outcome cases failed against the earlier behavior before implementation.

**Live evidence**

- Authorized isolated probes on 2026-11-25 used one synthetic contact each, updating names,
  emails, phones, organizations, addresses, websites, custom fields, Notes, birthdays, events,
  nicknames, and memberships together.
- The first update succeeded in 0.52s but exact verification rejected Google's standard URL label
  normalization from `Profile` to `profile`.
- After correcting that expectation, the second update took 0.52s and independent readback 0.09s;
  verification passed.
- Both synthetic contacts were deleted and their absence verified.
- Existing contacts were untouched.
- Each operation had a 15-second deadline and no retries.

**Limits**

- This establishes the [multi-field request shape](https://developers.google.com/people/api/rest/v1/people/updateContact) ; final CLI review and mixed-batch behavior are
  covered offline and await user live testing.

#### Comparison before review

**Coverage**

- `test_merge_preview.py` checks outcomes before the first choice, one full detail read per
  matched saved contact, no detail reads for unmatched contacts or input-only matches, snapshot
  reuse, per-target results, labels, read failures, local merge validation, and fresh concurrency
  checks.

**Fixture checks**

- The existing matching-list fixture verifies its limited field mask.
- An independently failing fixture contract test was added before enabling individual full reads
  for explicit list records; it checks identity and requested-field filtering.
- The fixture now supplies source metadata for those records, as real saved contacts do.

**Regression evidence**

- Seven regressions failed before integration.

#### Partial failures

**Coverage**

- `test_import_failures.py` verifies default continuation for rejected creations, merge/content
  verification failures and stale targets; stopping for authorization, rate/quota, server/network
  errors and interruption; retained partial results, no write replay, and nonzero final status.
- Shared-label failures and pre-write checks retain their existing coverage.
- Unknown failures stop conservatively; verification mismatches use an explicit contact-specific
  exception distinct from failed network reads after submission.
- A controlled regression also verifies that an unverified merge followed by a batch-wide failure
  never reports “No changes made.”

**Fixture checks**

- The failure-injection fixture is independently checked through direct HTTP calls, including a
  readback mismatch that preserves the stored contact.

**Regression evidence**

- Four continuation regressions failed against the previous stop-first behavior before
  implementation.

#### Useful merge targets

**Coverage**

- `test_merge_choices.py` checks comparison results at the individual decision prompt, omitted
  Merge choices for unchanged inputs, label-only eligibility, filtered target choices, and
  rejection of a hidden Merge action.
- `test_bulk_skip.py` covers direct individual review for one unchanged input, separated
  match details/options, and the bulk shortcut for two or more unchanged inputs.
- Existing tests also cover accumulated merge decisions, identical inputs, cached reads, and final
  approval after skipping unchanged inputs.

**Regression evidence**

- Two choice regressions failed before implementation; disabling review summaries then failed all
  five prompt-summary cases, confirming they inspect the individual review rather than the
  preview.

#### Skipping unchanged inputs

**Coverage**

- `test_bulk_skip.py` covers default/explicit Yes, No, cancellation and end-of-input, invalid
  replies, selected-only counts, unchanged-only eligibility across all targets,
  label/conflict/input-match exclusions, retained final approval, interactive apply and
  noninteractive behavior.
- Existing individual-review tests explicitly decline bulk skipping when they need to exercise the
  later choices.

**Regression evidence**

- Seven tests failed before integration.

#### Conflict decisions

**Coverage**

- `test_merge_conflicts.py` covers saved/incoming details before the decision, conflict-only
  Merge, Keep/Replace/Keep both outcomes, complete-entry preservation, atomic singleton
  replacement, duplicate-entry target selection, primary metadata, final approval/decline,
  cancellation and EOF, interactive apply, combined inputs, and rejection of incomplete
  verification.
- Email-case regressions verify that capitalization alone needs no resolution and replacing a
  label retains saved address spelling, display name, and primary metadata.
- Additional regressions cover Ctrl+C after earlier conflict choices, Keep both exceeding the
  500-entry limit before writes, and mixed Keep/Replace/Keep both decisions with a complete saved
  contact comparison.

**Fixture checks**

- The existing fixture round-trips replacements and duplicate entries; its update behavior is
  independently exercised by the fixture contract tests.

**Regression evidence**

- Seven regressions failed before implementation.
- Both casing directions and the saved result/final preview are covered; three regressions failed
  before the preservation fix.
- Controlled faults in interruption status, the size guard, and replacement handling each failed
  the intended test; all faults were restored before final checks.

#### Conflict presentation

**Coverage**

- `test_conflict_display.py` covers property-focused Saved/Incoming details, omitted email casing
  and unchanged/unsupplied properties, label-specific choices, multiple differing properties,
  ambiguous saved-entry numbering, nested dates, and properties removed by atomic replacement.

**Regression evidence**

- Three display regressions failed before implementation; data-resolution tests remain unchanged
  except for assertions on the approved wording.

#### Grouped email-label review

**Coverage**

- `test_grouped_email_labels.py` exercises grouped Replace/Keep/cancel and default individual
  review.
- Selection: original numbers/ranges, repeated subset decisions, remaining groups, explicit
  individual review, singleton fallback, rejection of already-decided numbers, and return to
  selection.
- Presentation: single blank-line menu separation; available/reviewing/selected wording;
  cumulative replacement counts excluding Keep; transitions to individual review; saving reminders
  with and without `--apply`.
- Safety and integration: cancellation after partial planning, mixed
  grouped/individual/new-contact imports, final decline, EOF, invalid input, interactive apply,
  noninteractive safety, stale targets, and cached read counts.
- Eligibility tests exclude other property changes, additions, multiple matches/entries/conflicts,
  input matches, shared targets, and missing contact labels; incoming label spelling remains
  exact.
- Different saved labels share a group; row labels stay visible during subset review.
- Empty saved labels remain additions rather than replacements.
- Keep-name summaries omit storage details; missing email labels use human-readable descriptions
  in both available and selected plans.

**Fixture checks**

- The multi-contact fixture has an independent direct-HTTP read/update contract confirming
  distinct targets and preservation of the untouched contact.

**Regression evidence**

- Four regressions failed before integration.
- Disabling the structural label-only check caused the display-name exclusion test to fail.

### Individual merge review and anchored names

**Coverage**

- `test_name_merge_review.py` checks Andrew → Drew against an existing surname, compound surnames,
  Keep/Replace preservation, ambiguous-name fallback, meaningful previews, additions visible
  before Merge, numbered name/email decisions, and verified writes through the existing fake
  Google server.
- Existing atomic-name tests retain ambiguous inputs so whole-entry replacement remains covered.
- No new Google API operation is introduced.

**Regression evidence**

- Five regressions failed before implementation.

### Grouped conflict-free merges

**Coverage**

- `test_grouped_additions.py` exercises Merge/Skip/cancel, direct subset selection, remaining
  groups, individual and singleton fallback, final decline, interactive apply, noninteractive
  behavior, shared/ambiguous/input targets, cached reads, stale-contact protection, requested
  contact labels, and mixed batches of replacements, additions, conflicts, and new contacts.

**Fixture checks**

- Fixtures assert distinct matches and reuse the independently verified multi-contact fake-server
  contract.

**Regression evidence**

- Disabling candidate grouping made the bulk-action regressions fail; restoring it passed them.

**Limits**

- Writes use the existing merge path and its verification tests; no live Google access is part of
  these checks.

### Compact label-only imports

**Coverage**

- `test_label_only_import.py` covers single and multiple contacts, original subset numbers,
  differing missing-label sets, mixed creation/update/skip batches, repeated targets, ambiguity,
  conflicts, new labels, cancellation, noninteractive preview/apply, stale contacts,
  contact-specific failures, interruption cleanup, and redirected progress.
- Existing merge tests retain full update/readback verification coverage.

**Fixture checks**

- A direct fake-transport PATCH independently checks that membership updates preserve contact
  details.

**Regression evidence**

- Compact-review regressions failed before implementation.

### Import overview and decision details

- Creation-view regressions cover full and paginated browsing without duplicate proposed/selected
  lists, and returning from a subset confirmation to all original choices. They failed against
  the previous restoration behavior. The paging fixture checks every website appears once;
  the reselection test verifies that only the final selected contact is created.

- `test_import_overview.py` checks that a single matching input appears once and that an
  interactive batch initially shows identity/status, with full fields and match reasons available
  through the shared viewer before selection. Both regressions failed before implementation.
- `test_contact_selection.py` preserves original input numbering and verifies selected details
  before new-contact creation, including when all inputs are selected.

## Duplication

### Duplication fixture contracts

**Coverage**

- Success and partial-failure output must link to `/person/c456`, not `/person/c1c8`.
- Creation and duplication tests check that no automatic custom fields are added, supplied or
  copied custom fields remain unchanged, and missing saved custom fields fail verification.

**Fixture checks**

- Duplication tests use the bundled People discovery schema and synthetic source contacts.
- Fixture contracts independently check creation, separate source/destination storage, masked
  reads, missing contacts, and photo writes.
- Duplicate-link regression: a created fixture contact uses resource `people/c456` and source ID
  `1c8`.
- The independent fixture test confirms those distinct identifiers.

**Regression evidence**

- Controlled faults in the apply gate and saved-field verification must be detected.
- The success assertion failed against the original link construction before the fix.

**Limits**

- These checks do not establish live Google normalization or photo fidelity.
- This automated test does not establish live browser navigation behavior.

### Duplicate field overrides

**Coverage**

- `test_duplicate_options.py` covers name/email/phone replacement, repeated email/phone options,
  clearing, mixed overrides, unrelated-field preservation, preview/apply/confirmation, and
  unchanged source data.
- Invalid values and conflicting options stop before authorization.
- Photo omission skips downloads/uploads, including unusable source-photo data, and verifies the
  new contact has no custom photo.
- Separate checks detect lost replacements and unexpectedly retained cleared fields.
- Existing duplication tests retain full-copy, concurrency, photo-copy, and partial-failure
  coverage.

**Fixture checks**

- The fixture contract independently verifies creation/readback with omitted fields.

**Regression evidence**

- New option and verification tests failed against the original implementation before the feature
  was added.
- Temporary faults disabling replacement or saved-field comparison also failed the new
  preservation and lost-replacement checks; both faults were restored.

### Full-size duplicate photos (#1)

**Coverage**

- Regression tests cover path and suffix size options, retained crop options, conflicting query
  sizes, and exact uploaded bytes.
- Unknown URL size formats stop before downloading.

**Fixture checks**

- Synthetic 8×8 and 64×64 checkerboard PNGs exercise thumbnail versus full-size downloads.
- Fixture dimensions and decoding were independently checked with macOS sips.
- No account images are included in fixtures.

**Regression evidence**

- These cases failed against the thumbnail implementation.

**Live evidence**

- The user confirmed improved photo quality in a live duplication test on 2026-11-12.

**Limits**

- Automated tests do not establish Google's upload fidelity for every image.

## Contact lookup and labels

### Batch search targeting

**Coverage**

- `test_batch_filters.py` exercises the eleven batch commands with names, emails, phone suffixes,
  company text, ID search, label filtering, AND combinations, and exact matching.
- Validation rejects mixed identifier/filter inputs and malformed filters before authorization.
  Existing batch tests retain identifier ambiguity and account-only label coverage.
- Mutation tests check preview-only runs, cancellation, subset selection, and `--apply` against
  independently stored contacts. Filtering by one label and adding another affects only matches.
- Case-only filter labels can be selected or cancelled; redirected runs report the filter option.
  A missing filter label never creates it or falls back to account-label creation.
- Paging tests inspect recorded HTTP requests: label search includes memberships across pages;
  ID lookup avoids the account scan. Read failures stop before field listing or writes.
- Existing `list-contact` tests exercise the extracted shared search implementation and retain
  the `--label` compatibility alias. Help tests cover all eleven command filter groups.

**Regression evidence and limits**

The initial 81 new cases failed against the implementation without batch filters. Temporarily
bypassing the shared filter predicate caused 31 failures, including the label-target isolation
case; the correct predicate was restored. Tests use the existing independently checked offline
HTTP fixtures. No live Google reads or writes were performed for this change; API operations,
scopes, and request shapes reuse the previously implemented contact search.

### Explicit contact filters

`tests/test_contact_filters.py` covers explicit name, email, phone, company, and label filters;
AND intersections; exact matching; unchanged automatic search interpretation; invalid input before
authorization; case-only label choices/cancellation; missing labels; ID lookup without an account
scan; pagination and large-contact fallback; malformed memberships; and no writes.
The shared predicate is exercised independently of CLI prompts. The HTTP fixture contract verifies
membership field-mask inclusion/omission and data preservation directly.

The initial new tests failed against the old CLI (27 failures). Temporarily bypassing label
membership matching caused four focused failures; restoring it returned the suite to passing.
An authorized isolated read-only probe on 2026-11-27 used the existing client, contact-only source,
page size 1000, and matching fields plus memberships, with one attempt and a 15-second deadline.
It succeeded in 0.91 seconds, returning 1000 contacts with memberships and a next-page token.
No contact values were recorded in this evidence, and no Google data was modified.

### Contact listing

**Coverage**

- `test_list_contact.py` covers exact names, case and whitespace, emails, phone formatting,
  country digits and extensions, IDs/URLs, missing contacts, plural routing, multiple matches
  without prompts, pre-authorization validation, read failures, and no writes.
- Partial-name lookup tests cover substring defaults, exact opt-in, first/last/structured names,
  case and whitespace, literal stars, unchanged email/ID/URL rules, exact-phone lookup, plural
  routing, pagination, and no writes.
- Existing resolver tests verify that `add-label` still requires complete names.
- Phone-suffix tests cover countryless and shorter suffixes, formatting, complete-number mode,
  longer searches, non-suffix rejection, exact extension matching, multiple matches, and no
  writes.
- The shared resolver remains exact unless suffix matching is explicitly enabled by
  `list-contact`.

**Fixture checks**

- Tests reuse the contact-resolution fixture and the independently verified paginated contact-list
  transport.

**Regression evidence**

- New command tests failed before implementation; existing resolver tests retain label behavior.
- Partial-name tests failed against exact-only listing before the change.
- Phone-suffix regressions failed before implementation; existing add-label tests retain their
  matching rules.

### Email conflict review and matching summaries

`test_email_conflict_cleanup.py` checks inline/dashed existing-email display, apply-to-all
announcements, duplicate-aware wording for later conflicts, zero-free selected counts, and
omission of redundant one-change summaries. Three new cases failed before implementation;
existing batch tests retain selection scope, cancellation, and return-to-selection coverage.
A batch apply-to-all regression requires one combined selected-change/acceptance summary and
verifies cancellation before writes; it failed against the separate acknowledgement behavior.

`test_plain_summaries.py` covers quiet straightforward batch resolution and plain-language email
completion for additions, updates, mixed changes, removals, and unselected contacts. Four email
completion cases failed before the change. Existing transport failure tests verify nonzero
not-attempted/unverified reporting; resolution tests retain unmatched, ambiguous, skipped, and
overlapping-input explanations.

`test_read_stage_wording.py` exercises matching followed by field-specific reads across eleven
batch commands, verifying their distinct progress messages and no writes during preview/cancel.
All eleven cases failed against the old wording before the change. These tests reuse the
independently tested contact-resolution fixture.

### Single creation name argument

Creation argument validation rejects repeated `add-contact --name` before authorization,
including identical values and the plural command alias. Six regression cases failed before
the fix; use a JSON array through `--file` to create multiple contacts.

### Shared name and company identity

**Coverage**

- `test_contact_identity.py` covers company fallback for absent, empty, whitespace-only,
  and company-equal names; multiple companies; explicit name/company filters; partial and exact
  searches; and exclusion of display placeholders from matching.
- Named employees do not match their employer through generic lookup. A single-part personal
  name remains usable for lookup without becoming name-only duplicate evidence.
- Single-contact command tests exercise company-only lookup across every supported command.
  Contact-file tests require selection between ambiguous company identities and verify that
  only the selected contact receives a label. Listing tests verify no writes.

**Regression evidence**

- Seven identity cases failed against the previous implementation before the shared helper
  was introduced. The focused identity, filter, resolver, duplicate, and single-command suites
  then passed. Integration cases reuse the independently tested contact-list fixture.
- Extraction is shared; lookup and duplicate detection retain their distinct matching policies.
  Email/phone normalization and existing ambiguity handling are unchanged.

### Add-label contact resolution

**Coverage**

- `test_contact_resolution.py` covers ID/URL routing, full-name and email case matching, phone
  formatting, optional leading `+`, country-code preservation, and optional or explicit
  extensions.
- Batch resolution: contact files, overlapping targets, multiple-match selection, partial
  selection, unmatched identifiers, missing IDs, and all-unmatched no-ops.
- Execution: fatal read errors, noninteractive safety, shared label creation, reruns, and partial
  failures.
- Existing label-edit tests continue covering fresh identity checks, membership preservation, case
  choices, and readback verification.
- The resolver reuses the import command's existing contact-list request shape and phone parser,
  then ignores a leading `+` only for lookup.
- Tests cover both directions, file deduplication, and new ambiguity from that normalization.
- Base-number searches cover choosing one or several contacts with different extensions,
  noninteractive ambiguity, and overlapping file identifiers.
- Contact-resolution numbering tests retain original numbers through unchanged/proposed lists,
  subsets, and repeated identifiers; sparse selection rejects unchanged rows and writes only to
  the chosen contact.
- Matching-choice skip tests cover continuing through files, preserving earlier selections,
  matching a skipped contact through a later identifier, all-skipped no-ops, and cancellation of
  the whole command.
- Other shared selectors keep their existing choices unless skip is enabled.
- `test_contact_resolution_output.py` covers compact match rows, matched-input visibility without
  unrelated fields, grouped headings, input versus distinct-contact totals, shared label headings,
  per-contact differences, explicit label confirmation, and later matches after a skipped input.

**Fixture checks**

- Fixture contracts independently check multi-contact membership writes and contact-list matching
  fields.

**Regression evidence**

- The numbering regressions fail when lists are independently renumbered.

**Limits**

- Import matching is unchanged; no live Google calls are made.

### Contact labels

**Coverage**

- Product tests cover preview/apply/confirmation, plural alias, existing memberships and fields,
  no-op reruns, case choices, cancellation, partial failures, no mutation retries, and missing new
  or prior memberships during verification.
- `test_remove_label.py` checks removal fixture idempotency and last-membership refusal
  independently, then covers singular/plural commands, preview/confirmation/apply, missing and
  unapplied labels, case-variant matching without creation, no-op reruns, retained label
  definitions and contact data, and verification of both requested absence and preserved
  memberships.

**Fixture checks**

- `test_label_edit.py` independently checks the membership HTTP fixture's additive, idempotent,
  readback and not-found behavior.

### Label output scenarios

**Coverage**

- `tests/test_label_output.py` covers membership-aware case choices, exact spelling precedence
  when case variants coexist, creation versus addition counts, whole-command cancellation,
  multiple case matches, and single versus multiple-label success output.

**Fixture checks**

- It exercises the real CLI and fake Google client; fixture membership behavior is independently
  checked in `test_label_edit.py` and `test_remove_label.py`.

**Regression evidence**

- The new output assertions were run against the previous implementation and failed for the
  intended wording and preview differences.

### Label removal patterns and selection

**Coverage**

- `test_label_selection.py` checks whole-name zero-or-more star matching, case variants, literal
  punctuation and slashes, overlap deduplication, exact/case group display, system-group
  exclusion, partial selection/reselection, cancellation/EOF, noninteractive preview, and apply.
- It verifies that label definitions and unrelated fields stay intact.
- Membership changes after preview are skipped without expanding the preview again.
- Addition retains its existing case-choice behavior.

**Fixture checks**

- Existing fixture contracts verify membership-only writes, pagination, last-group refusal,
  readback, and partial failure/interruption.

**Regression evidence**

- Eleven initial cases failed on the old resolver; older removal case-menu assertions now require
  selectable case variants without a resolution prompt.

### Listing contact labels

**Coverage**

- `test_list_label.py` verifies singular/plural routing, global options, sorted numbered output,
  empty results, exclusion of system/deleted/unapplied labels, and absence of prompts or writes.
- Command-order coverage checks list, add, remove in top-level help.

**Fixture checks**

- The existing paginated fixture supplies the label catalog.

**Regression evidence**

- All four tests failed before the command existed.

### Shared label data

**Coverage**

- `label_data.py` owns paginated catalog reads, active-user-label filtering, and name/resource
  validation.
- Listing and removal share filtering; addition uses the same eligibility predicate and identity
  validator while retaining its system-label rejection and case-choice rules.
- `test_label_data.py` checks eligibility, malformed identities, spelling preservation, and
  pagination.
- Command-level listing, removal, and creation suites cover its callers.

**Regression evidence**

- A temporary fault bypassing filtering and resource validation caused three tests to fail;
  restoring the helper made them pass.

### Account labels

**Coverage**

- Account label tests (`test_account_labels.py`) cover listing without a contact, paginated user
  label filtering, create-only preview/confirmation/apply and rerun no-ops, aliases, case choices,
  unresolved noninteractive collisions, and partial failure/interruption.
- Contact reads are forbidden in these tests, and the original contact remains unchanged after
  creation.
- Removal output tests check that unattached and nonexistent labels produce no informational
  lists, for both explicit names and patterns; membership-preservation and selection tests remain
  applicable.

**Fixture checks**

- Existing fixture contracts independently cover label creation, lookup pagination, and
  verification reads.

**Regression evidence**

- Controlled in-process faults bypassing account label creation and reintroducing the removed
  unattached-label report make the new tests fail.
- These faults do not edit source files and do not survive the test process.

### Account label counts

**Coverage**

- `test_label_counts.py` covers zero, one, and multiple contacts; omitted zero counts; malformed
  counts; alphabetical order; pagination; and no per-label or individual-contact reads for account
  listing.
- Contact-scoped listing neither requests nor displays counts.
- The normal command uses only list responses, not those follow-up reads.

**Fixture checks**

- `test_label_counts.py` independently verifies the fixture’s label field mask.

**Live evidence**

- A read-only live probe of the expanded list field mask completed in 0.54 seconds; follow-up
  reads confirmed that labels with omitted counts were empty.

### Single-contact lookup across commands

`tests/test_single_contact_lookup.py` covers the command routes introduced by the original
single-contact lookup integration, using resolved names, missing targets, cancellation before
target reads, and help text. Most routes now support batches; their tests follow the current
missing-contact and ambiguity rules. Only `duplicate` and `collect-email` remain single-target. Actual reads and
email writes verify complete name/email/phone lookup, extension ambiguity, later-page matches,
ID/URL compatibility without account scans, and writing only the chosen target.

On the remaining single-target commands, ambiguous `--apply` requires one contact;
redirected ambiguity errors. Choosing a contact does not
approve a write. Empty input, bulk syntax, out-of-range choices, EOF, lookup failures, and malformed
identifiers have explicit coverage. The independent `select_one` contract rejects lists/ranges and
numbers absent from the displayed set. Existing resolver tests retain multiple-contact `add-label`
coverage; command-specific suites retain concurrency and post-write verification coverage.

The initial tests produced 36 failures before integration. A temporary fault that automatically
picked the first ambiguous match caused all 16 ambiguity/apply/cancellation cases to fail; the fault
was restored before the final suites. Lookup reuses the existing paginated matching-field read.

Four older invalid-ID tests now use malformed URLs because plain words are valid name queries.
The timestamp test also explicitly blocks authorization; a controlled valid-name input proves that
this guard fails before account access. The guard closes a gap exposed during the first suite run,
when the formerly invalid word reached live read-only lookup. No Google writes occurred.

### Batch label additions

`tests/test_batch_labels.py` covers combined repeatable identifiers and UTF-8/BOM files,
validation before authorization, deduplication, and creating every needed shared label before
contact writes. Single-contact additions reuse the same saving policy while preserving their
membership-aware spelling choices and preview.

The writer classification tests exercise missing-contact responses, shared-label rejection,
stale identities, content mismatches, and failed verification reads. Batch cases check continued
contact-specific failures, partial label success, shared failures, uncertain writes, and
interruptions before/after submission. They assert memberships, write counts, exit codes, and
verified/failed/unverified/unattempted totals. Concurrent additions require no duplicate write.
Shared creation failures report labels already created and leave every contact unattempted.

The initial seven cases failed against the previous implementation. Temporarily classifying a
content mismatch as a generic uncertain write made its classification regression fail; restoring
contact-specific classification passes. Existing resolver, label-output, and label-edit suites
retain ambiguity, skip, cancellation, stable numbering, unchanged contacts, account-only creation,
and fixture-level membership-operation coverage. All account data is synthetic.

### Multiple-contact label removal

`tests/test_batch_remove_labels.py` covers combined inline/file targets, deduplication, previews,
individual membership selection, cancellation and returning to selection, ambiguous identifiers,
missing/no-op contacts, and long-list full/page browsing with hidden numbers. Existing label
removal fixture contracts independently verify membership removal and last-group refusal.

The suite exercises shared saving policy for contact failures, content-verification failures,
shared-resource errors, unknown write outcomes, and interruption. It checks partial success,
already-removed memberships, one catalog read, patterns frozen at preview, preservation of new
memberships, and retention of account labels. `test_batch_filters.py` also exercises removal's
shared search modes and validation before authorization.

The first five batch regression cases failed against the previous single-contact implementation.
Existing single-contact lookup expectations now reflect removal's batch skip semantics; label
addition tests still cover the shared writer's original behavior.

### Contact-list phone display

`test_list_contact.py::test_canonical_phone_hidden` checks equal, differently formatted, and
missing canonical forms, including a stored extension. Listings retain the stored number and
label without showing canonical forms or modifying the source contact. The differently formatted
and extension cases failed against the previous formatter before the display change.

Contact detail alignment tests cover compact previews, full lists, and pages with one-, two-,
and three-digit numbering. The two larger cases failed with fixed indentation; detail rows now
use the shared renderer’s name-alignment marker.

## Email and custom-field editing

The [offline usability catalog](usability-review.md) now covers email and phone edits and listings,
including actual no-op reruns, mixed contact states, remaining-conflict choices, partial rejection,
duplicate consolidation/removal, and long output. Focused transcript assertions failed before fixes
for repeated Keep acknowledgements, lost contact counts after reselection, missing phone-preview
separators, zero-filled formatting summaries, and duplicate no-match contact lists. These are small
output contracts, not whole-transcript snapshots. A transport contract independently verifies
per-contact rejection; disabling that rejection made its test fail. Temporarily corrupting an
unrelated saved field also made both single-add transcript scenarios fail; the faults were restored.

### Direct email editing

**Coverage**

- `test_email_edit.py` covers shared add/remove inputs, label normalization before collisions,
  conflicting input rejection, keep/replace/all decisions, final confirmation, duplicate
  reduction, removal of all entries, no-op reruns, primary preservation/reassignment, concurrent
  changes, failed verification, and avoidance of Gmail calls.
- Display regressions cover totals, selectable numbering, unnumbered conflict rows, multiple
  duplicate groups, separate single-contact addition/update sections, missing and
  skipped entries, and action headings with --apply.
- Listing tests cover populated and empty contacts, read-only requests, no Gmail calls, invalid
  inputs, and silent plural aliases with singular help text.

**Fixture checks**

- The synthetic transport's empty-list update contract is tested independently.

**Regression evidence**

- Local-numbering and listing regressions failed before their implementation.
- A controlled fault retaining Proposed headings during apply failed the intended assertion before
  restoration.

**Limits**

- Tests do not establish live Google normalization behavior.

### Removal patterns

**Coverage**

- `test_remove_patterns.py` covers zero-or-more `*` matching, whole-address anchoring, case, base
  domains versus subdomains, literal punctuation, overlap, file input, unmatched patterns, and
  validation before Google access.
- CLI cases cover duplicate groups, subsets, cancellation, noninteractive previews, apply, and
  concurrent edits.
- A stored literal-star address verifies that selection never expands patterns again.

**Regression evidence**

- The new matching/selection tests failed against the original exact-address implementation before
  the feature was added.

### Webpage email input and numbered selection

**Coverage**

- `tests/test_web_emails.py` covers static HTML/mailto extraction, explicitly hidden content,
  case-insensitive deduplication, reusable number/range selection, invalid input, cancellation,
  returning to selection, noninteractive preview, explicit apply, and preservation of existing
  labels and duplicates.
- A real stalled subprocess verifies deadline cleanup; no test contacts an external server.
- `tests/test_partial_selection.py` covers collect-email subsets across grouped and ungrouped
  previews, original numbering, excluded-number rejection, returning to selection, cancellation,
  redirected streams, and exact saved entries.
- URL tests exercise the same shared review flow, including preserving existing labels and
  duplicates.
- The shared prompt now accepts `all`, numbers/ranges, or `q` directly, without a preceding `some`
  choice.
- Single-available-address confirmation tests cover Yes, No, Enter, q, and end-of-input, including
  retained nonsequential numbering.
- Selecting one address from several separately verifies that Return to selection remains
  available.
- `tests/test_email_selection.py` covers mixed addition/update selection, individual duplicate
  removal (case variants, missing labels, primary markers, and identical occurrences), returning to
  selection without
  repeated conflict prompts, cancellation, informational-number rejection, stale previews, and a
  valid subset of an oversized proposal.
- Exact saved-list assertions verify preservation of unselected data.
- `tests/test_remove_duplicates.py` covers case-insensitive duplicate-only selection, retained
  primary/first entries, identical occurrences, differing labels, unique addresses and plus tags,
  subset selection, invalid retained-entry numbers, reselection, no-op and single-entry prompts,
  apply, cancellation, noninteractive previews, stale contacts, and incompatible input options.
- Eleven duplicate-only cases failed before the option was implemented. Independent fixture
  replacement/readback coverage checks retained occurrence and metadata preservation.
- Six individual-duplicate removal cases failed against the previous grouped selection and pass
  with entry selection; each occurrence is tested with distinct metadata and identical duplicates.

**Fixture checks**

- A synthetic HTTP response is independently checked before exercising content-type and
  decompressed-size limits.
- Existing fixture-contract tests independently verify the synthetic Gmail search results and
  headers used by these scenarios.
- A direct fixture PATCH and independent read confirm retained duplicate occurrences and primary
  metadata survive full-field replacement.
- Existing transport fixtures model full-field replacement and concurrent edits; the stale-preview
  tests expect the external edit to remain saved with zero CLI writes.

**Regression evidence**

- Controlled faults verify that extraction, selection, preservation, and size-limit regressions
  are detected.
- The subset-save regressions failed against the previous confirmation-only implementation.
- The direct-input selection tests also failed against the intermediate two-step menu: numeric
  answers were rejected and the scripted replies were exhausted.
- The single-available-address tests failed against the redundant cancel menu before the fix.
- The direct email-selection regressions failed before integration.
- Temporarily bypassing the selected-input filter caused eight tests to fail, including
  preservation, skipped conflicts, and size limits; the fault was restored.

**Live evidence**

- An isolated public-page fetch using the production reader returned the six expected addresses in
  about one second on 2026-11-16 before CLI integration.
- The user subsequently verified extraction, contact lookup, preview, and cancellation on the same
  page.

**Limits**

- This validates that page's static HTML, not arbitrary website layouts.
- Saving URL-derived additions has automated coverage but has not been verified against a live
  contact.

### Custom field editing

**Coverage**

- `tests/test_custom_fields.py` covers singular/plural commands, previews, exact additions,
  duplicate preservation and removal, selectable case variants, empty-field removal, confirmation,
  invalid input, size guards, concurrent edits, and response/readback verification.
- The full suite also checks the email commands using the shared single-field update path.
- Installed CLI help checks cover both custom-field commands.

**Fixture checks**

- `tests/test_custom_fields.py` independently checks replacement/clearing and etag behavior in the
  HTTP fixture.

**Regression evidence**

- A temporary disabled verifier made the three verification regression tests fail as intended; the
  verifier was restored.

### Custom-field removal selection

**Coverage**

- `test_custom_field_selection.py` checks subsets, ranges, overlap, reselection, cancellation,
  EOF/interruption, all-match apply, and noninteractive previews.
- It verifies exact-pair duplicate groups, separately selectable case variants, selected entry
  counts, and preservation of unselected and unrelated fields.
- Concurrent changes reject the selected write.
- Case-variant selection regressions check mixed groups and case-only key/value matches, retained
  spelling, all-match apply, and absence of existing/remaining totals.
- Addition stays exact.

**Fixture checks**

- Existing custom-field fixture contracts and verification-failure tests remain in the full suite.

**Regression evidence**

- Ten selection/output regression cases failed against the previous confirmation-only behavior.
- Updated assertions failed against the previous informational-only behavior before
  implementation.

### Multiple custom-field additions

**Coverage**

- `test_custom_field_add_pairs.py` covers repeatable two-argument `--field`, missing values before
  another option, blank/control-character input, rejection of legacy/mixed syntax, exact input
  deduplication, skipped existing pairs, case-distinct additions, subsets, reselection,
  cancellation, noninteractive preview, and all-new-pair apply.
- Selected additions retain concurrency and readback verification.
- Removal selector syntax is unchanged.

**Regression evidence**

- New syntax/selection cases failed on the previous implementation; existing single-pair coverage
  now uses `--field`.

### Keyboard-friendly address separators

- `tests/test_address_separators.py` verifies a spaced keyboard hyphen in inline add/remove
  inputs and addition/removal/exclusion files, including exclusion patterns.
- En/em dash separators remain accepted. Hyphens inside addresses and mixed dashes within
  labels survive unchanged; splitting stops at the first separator.
- Seven cases failed against the em-dash-only parser; all nine pass with the shared parser update.

### Existing-email review clarity

- `tests/test_email_review_clarity.py` distinguishes one existing decision plus a new address
  from multiple existing decisions; equal saved labels do not count as decisions.
- Keep/Enter preserves saved labels while final Yes adds only the new address; final No writes
  nothing. Unchanged rows precede additions, batch options disappear for the last decision, and
  single-addition confirmation names the address.
- The initial three scenarios failed against the previous raw-input counting and output.

### Email update descriptions

- `tests/test_email_update_output.py` covers label addition/removal/replacement, duplicate
  consolidation with and without a resulting label, selected updates from mixed lists, and
  apply headings without prompts. It checks specific confirmation, stable selection numbers,
  hidden zero-addition headings, no writes after declining, and exact saved results.
- Six initial cases failed against the dense update summaries and generic confirmation.

### Multiple-contact email removal

`tests/test_batch_remove_email.py` exercises repeated/file targets, deduplication, shared search,
address and wildcard removal, and duplicate-only mode. It checks per-contact survivor choices,
identical occurrences, selecting a primary entry, differing labels, shared addresses across
contacts, dot/plus distinctions, empty resulting lists, and untouched contact fields.

Selection tests cover subsets, returning to selection, cancellation, kept-entry rejection,
compact/full/page views, and hidden entry numbers. Ambiguity remains unresolved by `--apply`.
Missing requests are grouped by contact; invalid inputs fail before account access.

Failure tests exercise the actual guarded writer with stale previews, content mismatches,
verification-read failure, interruption after a write, explicit rejection, and uncertain outcomes.
No writes occur after incomplete preview reads. Patterns are not re-expanded after preview.
The existing independent HTTP fixture contract verifies field replacement and etag enforcement.

The initial three regression cases failed against the prior single-contact implementation.
Shared filter and argument tests now include email removal; existing single-contact email tests
continue to cover the planner, survivor rules, and verification.

The batch duplicate all-clear regression uses twelve contacts and fails on any input request.
It checks summary-only output without a contact list or viewing menu, both interactively and
redirected, with and without `--apply`. All four cases failed before the summary-only change.

### Multiple-contact custom-field removal

`tests/test_batch_remove_custom_field.py` covers repeated/file targets, shared filters, deduplicated
contacts, exact and case-different key/value matches, significant whitespace, empty stored values,
and identical pairs. Selection counts all occurrences of a chosen pair within its contact while
preserving pairs on other contacts, unrelated fields, and unselected entries.

Tests cover subsets across both match groups, full/page viewing and hidden numbers, returning to
selection, cancellation, redirected previews, `--apply`, ambiguity, missing targets, malformed
stored data, and input validation. Twelve-contact no-match tests reject any prompt or result list.
Real guarded-write tests cover stale previews, explicit rejection, verification mismatch, failed
readback, uncertain writes, and interruption. Failed preview reads never write.

The first six regressions failed against the prior single-contact implementation. Existing
single-contact tests also exercise the extracted shared matching helper. The independent
custom-field fixture contract verifies field replacement, preservation, and stale-etag rejection.

Temporarily disabling the batch custom-field verifier made the saved-content regression fail:
an incorrect result was reported as verified. The correct verifier was restored before full checks.

A separate regression failed when exact/case-different display grouping reordered contact writes.
Saving now retains resolved contact order independently of preview grouping and selection order.

### Multiple-contact custom-field addition

`tests/test_batch_add_custom_field.py` covers repeated/file targets, shared filters, deduplicated
contacts and input pairs, exact existing-pair skips, preservation of stored duplicates, case
variants, different values under one key, and significant whitespace. Selection applies individual
contact/pair additions while preserving existing entries, metadata, and input order.

Tests exercise compact/full/page views, hidden choices, nonselectable similarities, return/cancel,
redirected previews, `--apply`, ambiguity, missing targets, empty stored fields, and validation
before account access. Twelve-contact all-present cases prohibit prompts and result lists.
Read failures, malformed data, and projected size failures prevent all writes.
Real guarded-write tests cover stale previews, explicit rejection, verification mismatch, failed
readback, uncertain writes, and interruption, including continuation and not-attempted totals.

The first six regressions failed against the old single-contact implementation. Addition and
removal now share batch reads and saving in `batch_custom_fields.py`, while their review logic
remains separate. Both single-contact and batch additions use the same exact-pair planner.
Existing removal regressions and the independent custom-field transport contract verify that
shared changes preserve removal behavior, field replacement, unrelated fields, and etag checks.

Temporarily disabling the shared verifier made the addition mismatch regression fail: it returned
success instead of an unverified result. The verifier was restored before final checks.

### Multiple-contact email addition

`test_batch_add_email.py` covers combined file/inline targets, deduplication, filters, individual
addition/update selection, batch-wide conflict choices, no-op summaries, and one webpage fetch.
It checks apply/replacement combinations, primary duplicate survival, cancellation before writes,
per-contact label suppression, normalization errors before review, and subset size validation.
Long-list tests exercise full/page viewing and original change numbers. The first six regressions
failed against the single-target implementation before integration.

Real guarded-save tests cover stale previews, explicit rejection, response content mismatch,
failed readback, uncertain writes, authorization failure, and interruption. The shared email
writer also retains removal regression coverage. Independent fixture tests establish replacement
of the masked email list, preservation of unrelated fields, source-etag rejection, and duplicate
occurrence retention. Existing single-contact tests cover conflict text and selection behavior.

Temporarily bypassing the shared email verifier made the addition mismatch test fail because it
reported success instead of an unverified result. The verifier was restored before final checks.

### Select batch email changes before conflict review

`test_batch_add_email.py` checks contact-order proposals, unselected conflicts never prompted,
Replace/Keep scope limited to selection, cancellation before writes, fresh decisions after
returning to selection, no save prompt when all conflicts are kept, and one final approval.
A regression asserting selection before conflicts failed before implementation. Completion
checks cover singular addition/update wording. Existing guarded-save and primary-preservation
tests exercise the same write path.

## Generic field editing

### Read-only inspection of saved fields

`test_list_contact_targets.py` covers repeatable `--contact` and `--contact-file` input in
compact and full views. It checks inline-before-file order, BOM/comments, input and resolved-ID
deduplication, ID-only reads without a scan, unmatched/missing targets, ambiguity selection,
skip/cancel, redirected ambiguity rejection, and validation before authorization. Search filters
remain a separate mode; identifiers retain complete matching. Thirteen new tests failed before
identifier support. Shared resolver and transcript tests retain stable numbers and verify no writes.

`test_contact_all_fields.py` covers `list-contact --all-fields`: full details only for matches,
unchanged compact defaults, no reads after zero matches, IDs without account scans, one label
catalog read, and exact duplicate occurrence display. It exercises multiline Notes, dates,
custom fields, websites, photo presence, and the additional supported editable People fields.
Generated metadata and canonical phone forms stay hidden. Missing or failed detail reads return
an explicitly incomplete result; previously read contacts remain visible.
Freeform address text is retained: editable `formattedValue` must not be mistaken for generated
formatting metadata. Its regression failed before the display correction, as did the singular
"Read details for 1 contact" assertion before the wording correction.

The direct HTTP fixture check independently verifies full versus narrow field projection and
preservation of duplicate custom entries. Five initial new-feature tests failed before the
option and detail path existed. The full-list transcript catalog covers one contact and a long
batch with page/full browsing; all writes are prohibited by the scenario assertions.
This feature reuses existing contact-detail and label requests; no new live account operation
was performed for its implementation.

Subsequent user-run full and compact listings confirmed the expected custom-field test states:
the changed contact retained its email, home website, and four expected custom entries; the other
retained its work website and six entries, including both duplicates. Name-display regressions
then fixed first/middle/last ordering regardless of API property order and suppressed full-name
text only when it repeats the heading. All three failed before that presentation correction.

The [offline usability review](usability-review.md) runs representative field-edit interactions
with expected data outcomes and optional transcript export. Independent capture tests cover echoed
answers, unexpected/unused input, EOF, page traversal, redraw resolution, and artifact status.
The first review found singular no-op wording, an unclear Keep both summary, and continuation
markers appended to label values. Four regression cases failed before these presentation fixes.

Shared-page regressions verify the separator between details and rows without changing the first
two groups’ wording, numbers, or membership. Ambiguous previews retain saved labels/details but
omit premature local saved-entry numbers; those remain in the later replacement prompt. Full-view
spacing, singular/plural hidden-group counts, and varying saved-entry details are also covered.
The page-separator and ambiguous-numbering regressions failed before the presentation fix.

Independent-edit regressions exercise ten contacts with eight grouped label conflicts, two
ambiguous saved-entry choices, and ten independent URL additions. They assert exact results,
unrelated-field preservation, and one URL-only update per contact. Additional cases cover subset
decisions, either input order, cancellation/EOF after grouped decisions, normalized company
identity overlap, singleton/unknown identities, and replacement target validation. Both the
independent-URL grouping and explicit replacement-target regressions failed before their fixes.

Individual label-review coverage checks explicit old/new labels, the matching Enter default, and
one blank line before options. The regression failed against the previous generic wording;
multiple-saved-entry review retains plural labels and explicit replacement-target selection.

Group-review clarity tests cover reusing the unchanged all-selection preview, redisplaying subsets
and mixed groups, restoring conflict options after full viewing, and explicit label-only wording.
Differing labels keep their per-contact values; other updates retain their changed details. The
reuse regression failed before the fix because the website was printed twice rather than once.

A shared-field preview regression verifies that ten identical website additions remain in one
group beside a different Keep both addition for one contact. It checks group membership, totals,
and that each website is displayed once. The test failed against the previous grouping, which
combined all eleven additions into one group.

Selected-update regressions separate nine identical changes from one different change for both
website labels and company titles. Pager tests cover packing small groups, moving wrapped groups
intact, repeated context for larger groups, complete entry retention, and hiding the page option
when packed groups fit on one page. Grouping and packing tests failed before the fix; existing
tiny-terminal tests continue to check content retention when context cannot fit.

Shared-change coverage in `tests/test_shared_field_changes.py` checks compact common details,
variable website/company values, original numbers, separate field groups, subset Keep/Replace,
Keep both, individual fallback, invalid input, cancellation, end-of-input, and review reset.
It also covers `--apply` review, noninteractive conflicts, exact decision snapshots, ambiguous or
dependent conflict exclusions, duplicate removal occurrences, and tiny-terminal context retention.
The initial display and one-decision replacement regressions failed before implementation; fixture
write counts explicitly exclude the setup label creation. Disabling detail sharing in memory
made the common-website assertion fail (three repetitions instead of one); normal code passes.
Grouped integration also verifies stale-contact rejection and singleton restrictions. Existing
field-save tests retain stale
preview, response/readback verification, preservation, and partial-failure coverage.

**Coverage**

- `test_field_edit.py` uses `fixtures/field-edits.json` to cover all ten supported fields,
  multi-contact selection, one write per contact, idempotence, and exact changed-field masks.
- Validation tests reject invalid files, empty selectors, generated/unsupported fields, invalid
  dates, and excessive size before authorization. Partial date selectors do not relax creation
  validation. Removing whole entries is distinct from removing individual properties.
- Review cases cover Keep/Replace/Keep both, singleton restrictions, multiple saved targets,
  later inputs conflicting with planned state, cancellation, final cancellation, reselection,
  noninteractive preview, and --apply requiring explicit conflict decisions.
- Removal tests cover individual duplicate occurrences, overlapping selectors, nested selectors,
  partial --clear selection, retained primary choices, and allowed promotion after removal.
- Verification tests reject changed unrelated data, lost/extra entries, different source identity,
  altered photo, and lost retained primary choice. Known Google-generated name/address forms are
  allowed without accepting arbitrary extra editable properties.
- Batch tests distinguish explicit rejection, response/readback mismatch, failed readback,
  connection failure, and interruption before/after writing. Uncertain writes are never replayed.

**Output review**

- `test_field_edit_output.py` covers explicit additions, conflict differences, grouped selected
  changes, entry counts within one field, mixed additions/updates, and Keep both as an addition.
- Replacement output exposes omitted singleton components; removal output lists removed entries
  without repeating retained entries. Viewing at confirmation does not save anything.
- Grouped-list tests independently verify compact hidden counts, complete redirected output,
  whole-contact page packing, continued headings, and preservation of every entry on small pages.
- Four output regressions failed against the original generic Review/after-edit presentation,
  then passed after the new rendering was introduced. An isolated in-memory fault removing
  continued contact headings failed the pagination regression; the correct renderer passed.
  Hidden-choice selection and individual duplicate-removal counts are also covered.
- Conflict-review regressions echo terminal answers and verify one timestamp per contact block
  and one blank line between reviews and selected changes. Both failed before the spacing fix;
  cancellation still verifies no writes.

**Fixture and regression evidence**

- The synthetic input fixture independently passes creation validation and has all ten fields.
  A direct HTTP-fixture check establishes multi-field clearing, stale-etag rejection, and unrelated
  field preservation. Product tests additionally inspect exact request masks and bodies.
- Initial addition/individual-removal tests failed against the CLI without the new commands.
- Isolated in-memory faults narrowed the field mask, bypassed the stale-preview check, and
  disabled retained-primary verification. Each targeted regression failed for the intended
  behavior; the unmodified implementation passed afterward. No faulty source was saved.
- `test_field_edit_probe.py` checks offline preview, confinement to the newly created resource,
  cleanup after a known-ID failure, and no retry or deletion after an unknown creation outcome.
  Its cleanup fixture is independently tested. Temporarily retaining fields in the clear request
  caused the intended “Fields not cleared” regression; the correct request was restored and passed.

**Live evidence and limits**

On 2026-11-29 an explicitly authorized isolated probe created a disposable synthetic contact,
replaced and cleared the eight fields using updateContact, independently read both results, and
verified an untouched email remained. Cleanup deleted that contact. Seven requests took about
4.4 seconds total; each had a 15-second deadline and no automatic retries. No existing contact
was changed. The probe lives at `scripts/probes/field_edit.py`; account-specific evidence remains
in ignored local logs, not in the repository.

On 2026-11-30, user-run acceptance testing added seven field types (14 entries) across two
synthetic contacts. Full-list viewing returned to selection and confirmation with the correct
menus, both saves verified, and a repeated command reported no changes needed.

Subsequent user-run testing on November 30 exercised website-label replacement on two contacts,
then grouped review across ten contacts, including selection, full/page viewing, verified updates,
and an unchanged rerun. Cancellation at the initial selection was also observed. This supersedes
the earlier blanket statement that live conflict review had not been tested.

These checks validate the observed paths, not every field combination or future Google behavior.
Remaining live acceptance evidence to record explicitly: generic removal of one stored duplicate,
partial field clearing, cancellation after conflict decisions, and before/after confirmation that
unselected entries and unrelated fields survive. Offline tests cover these paths, but they are not
substitutes for live acceptance. Issue #6 remains broader than this first-stage field set.

### Custom-field JSON adapter

`test_field_custom.py` covers exact pair additions, repeated input suppression, preserved saved
occurrences, same-key/different-value additions, case variants, and ordinary `Created` data.
Removal covers key/value AND and selector OR matching, case markers, overlapping selectors,
individual duplicate occurrences, and partial clearing. Invalid inputs fail before authorization.
Mixed-field tests check masks, one write per contact, cancellation, reruns, stale previews, and
verification of unrelated data and exact occurrence counts. Legacy import marker rules stay intact.

The direct HTTP fixture contract independently checks stale etags, duplicate/case preservation,
custom-field clearing, and an untouched email. Twelve initial custom-field regressions failed
before the adapter; three probe regressions failed before the probe extension. An in-memory
fault disabling saved-data verification makes all four corruption cases fail; no faulty source
is retained. The normal implementation passes those cases.

The synthetic transcript catalog `usability-field-custom.json` adds 11 scenarios (12 captures
including two terminal sizes). Review covers additions, case-only context, mixed fields,
individual duplicate removal, partial clearing, cancellation, reselection, and unchanged reruns.
Existing specialized custom-field transcripts provide comparison for the shared matching helper.

On 2026-12-01, an explicitly authorized isolated probe created one synthetic contact, replaced
and cleared nine fields including `userDefined`, independently read both results, and preserved
an untouched email. Custom pairs included case variants and an ordinary `Created` key. Cleanup
deleted the synthetic contact. Seven requests took approximately 4.3 seconds total, each bounded
by a 15-second deadline with no automatic retries. This verifies the API operation; user-run
acceptance was subsequently exercised through the guided custom-field script on December 1:
add/rerun, same-key and case-variant additions, removing one duplicate occurrence, case-insensitive
removal, partial clearing, and cancelling then approving mixed custom/website edits all produced
the expected CLI results. The cancellation inspection confirmed the work website and absence of
the proposed custom entry. Final independent inspection of unrelated fields and the untouched
second contact remains to be confirmed.

## Phone editing

### Phone listing and duplicate removal

`tests/test_phone_edit.py` covers formatting and canonical-number matching, country-code
boundaries, extensions, unparseable values, primary retention, labels, individual duplicate
selection, returning to selection, cancellation, noninteractive preview, apply, no-ops, and
plural aliases. The shared field-update path is exercised for stale previews and independent
readback. Tests check retained occurrence counts and unrelated data, not just success messages.

The independent fixture contract confirms phone-only replacement, preservation of other fields,
and stale-etag rejection. The initial CLI tests failed before implementation. Temporarily disabling
phone verification makes the six damaged-response cases and independent-readback case fail;
the fault is restored before final verification. No live phone writes are part of these tests.

### Phone formatting

`tests/test_phone_format.py` covers international grouping across multiple countries, significant
leading zeros, canonical forms, extension preservation, unsupported or conflicting values,
no country guessing, no-ops, stable numbering, partial selection, cancellation, returning to
selection, noninteractive preview, apply, and the plural alias. Duplicate entries remain separate.
Concurrent edits prevent writes; damaged update responses and independent readbacks fail verification.

An independent library contract checks international parsing, significant-zero round trips,
impossible length detection, and rejection of countryless parsing. The installed-package test
runs the formatter from a clean wheel installation to verify its dependency is included.

The initial CLI cases failed before implementation. Temporarily bypassing the verification callback
made both damaged-response/readback tests fail; restoring it makes them pass. Tests use synthetic
contacts and local fixtures, with no live Google writes.

### Batch phone formatting

`tests/test_batch_phone_format.py` covers repeatable inline identifiers, combined UTF-8/BOM files,
input validation before authorization, shared file-parser behavior, one matching scan, overlapping
identifier deduplication, ambiguity selection/skip/cancel, missing contacts, and successful no-ops.
Grouped phone-entry selection preserves global numbers and gaps, supports returning to selection,
and keeps unselected contacts and fields unchanged. EOF and noninteractive preview never write.

Every target is read and every proposed update passes local size guards before any write. The
existing phone-only HTTP fixture contract and installed formatter checks remain applicable.
Tests exercise real stale-preview checks and both response/readback content verification: a
contact-specific failure continues, while readback connection failure stops with an unverified
result. Injected explicit rejection, shared error, unknown write outcome, interruption before/after
write, and later-contact failure verify counts, exit status, and preservation of completed work.

Initial batch tests failed 16 cases before implementation. Temporarily removing contact-specific
failure classification caused three stale/response/readback continuation tests to fail; the
classification was restored. The existing single-lookup missing-target test now reflects
`format-phone`'s batch skip behavior; other single-contact commands still error on no match.

### Multiple-contact duplicate phone removal

`tests/test_batch_remove_phone.py` covers repeated/file targets, shared search, deduplication,
within-contact duplicate grouping, primary retention, and individual occurrence selection.
Normalized formats and canonical numbers reuse `test_phone_edit.py` fixtures; distinct extensions,
countryless numbers without canonical forms, and unsupported values remain separate or unchanged.
The independent phone fixture contract verifies field replacement, unrelated-field preservation,
and stale-etag rejection directly against the HTTP fake.

Batch tests cover full/page viewing, hidden numbers, kept-entry rejection, return/cancel,
redirected previews, `--apply`, ambiguity, missing contacts, and validation before authorization.
Twelve-contact all-clear cases prohibit prompts and lists with and without `--apply`, in both
interactive and redirected runs. Shared numbers across contacts never trigger removal.

Real guarded-write tests cover stale previews, explicit rejection, saved-content mismatch,
failed readback, uncertain writes, and interruption after a write. They distinguish continuation
from stopping and check not-attempted totals. Incomplete preview reads never write.
The first six regressions failed against the previous single-contact implementation.

Temporarily disabling the batch phone verifier made the saved-content regression fail because
an incorrect saved list was reported as successful. The verifier was restored before full checks.

### Phone addition and ordinary removal

`tests/test_phone_add_remove.py` covers inline/file input, UTF-8/BOM/comments, repeatable inputs,
label conflict validation before authorization, complete-number identity, extension aliases and
leading zeros, optional plus signs, canonical matching, and no country inference. Star patterns
match normalized whole numbers, including extensions; overlap never duplicates an occurrence.

Addition tests cover per-contact no-ops, unlabeled-to-labeled updates, Keep/Replace and all-remaining
choices, primary-survivor consolidation, retained formatting, partial selection, full/page views,
return-to-selection resets, cancellation/EOF, redirected previews, apply policies, and shared
identifier/file/filter resolution. Removal tests cover exact individual occurrences, patterns,
clearing all supported numbers, and the exclusive duplicate-only mode. Unsupported stored values
are not silently treated as pattern matches.

Both edits use the existing guarded phone-only write path. Tests cover stale snapshots, explicit
rejections, uncertain writes, interrupted writes, failed independent readback, contact-specific
continuation, invalid second-contact previews, and selected size limits before any writes.
An independent HTTP fixture contract verifies addition via phone-only replacement, preservation of
other fields, and stale-etag rejection. Installed tests import the new modules and validate inputs
from the clean wheel environment without network/account access.

The first five CLI scenarios failed before implementation because the commands/options were absent.
With the batch phone verifier disabled only in a separate test process, all six damaged-result
cases failed: value, label, primary choice, count, identity, and independent readback. The normal
implementation passes them. These automated checks use no live Google accounts.

On 2026-11-29, user-run live checks on two dedicated test contacts verified partial batch
addition, equivalent-format no-ops, keep/replace label choices, cancellation after accepting
conflicts, distinct extensions, exact and wildcard removal, and file-based batch additions and
removals. Follow-up listings confirmed retained numbers, labels, and primary status. These
checks complement the offline failure coverage; they do not exercise every failure mode.

`tests/test_phone_adversarial.py` adds coverage for saved national/canonical aliases, contradictory
labels across aliases, ambiguous country mappings, extension isolation, and explicit international
disambiguation. Six cases failed against the initial implementation before the alias fix. Additional
cases verify second-contact preflight before prompts, untouched duplicate groups, keeping conflicts
while adding new numbers, selected-subset size limits, generated metadata on reruns, and shared
email review wording. The size-limit fixture independently checks its starting entry count.

## Gmail sender searches

### Sender-search regression coverage

**Coverage**

- `test_search.py` verifies one-result searches, existing/discovered exclusions, reduced request
  counts for repeated senders, and safe failure on incomplete responses, repeated results,
  unsupported addresses, and query limits.
- All-unique senders can require more requests.
- Google documents the [search query and label combination](https://developers.google.com/workspace/gmail/api/guides/filtering) and [list limits](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list) .
- Multiple-author search behavior is deferred to [issue #4](https://github.com/stansult/contacts-cli/issues/4) .
- Record live validation separately; the issue tracker owns the delivery status.

**Fixture checks**

- The fixture independently tests one-result limits, exclusions, case-insensitive address
  matching, Spam/Trash, and preservation of dot/plus distinctions.

**Regression evidence**

- The 1,000-message/two-new-sender test first failed against the old scan with 1,000 header reads,
  then passed with two reads and three searches.
- A temporary fault disabling accumulated exclusions caused a repeated result and failed the
  regression; restoring the exclusions passed.

**Limits**

- This measures request volume in a synthetic fixture, not live latency.
- Its exact address matching is a deliberately limited model, not evidence of Gmail's live
  matching semantics.

### Sender search input

**Coverage**

- Search-input regression tests cover required/exclusive source options, blank and oversized input
  before authorization, grouped queries, manual exclusions, preview/apply, and metrics privacy.

**Fixture checks**

- A direct transport test independently checks that selection and subsequent sender exclusions.

**Regression evidence**

- New search tests were run before implementation and failed for missing search support; the
  completed implementation passes them.

**Limits**

- The fixture maps explicitly configured base queries to message IDs; it does not parse Gmail's
  search language.

### Gmail label case choices

**Coverage**

- `test_gmail_label_choices.py` exercises the actual collect-email path through the offline
  transport: exact-match precedence, single-match default Yes, multiple-match selection,
  cancellation, noninteractive spelling hints, missing labels, and choices with `--apply`.
- Tests assert the selected label ID is sent to Gmail and cancellation makes no search or write.

**Regression evidence**

- The case-choice regressions failed against the former exact-only implementation.

**Limits**

- They use the existing independently contract-tested label-filtering fixture; no live Gmail
  access is involved.

### Search address criteria (#7)

**Coverage**

- `test_sender_criteria.py` covers positive from/to extraction, quoted values, grouping, negation,
  ignored fields, unsupported values, malformed/nested syntax, case and domain-boundary matching,
  and subdomains.
- CLI tests cover split totals, continuous numbering, empty groups, fallback, no-op runs,
  preserved display labels, and saving both groups.
- Fallback explanation tests verify placement below the total and absence for grouped previews,
  label mode, and no-op runs.

**Fixture checks**

- A direct transport test verifies the synthetic message selection and From headers independently
  of product grouping.

**Regression evidence**

- The three fallback wording cases failed before the explanation was added.
- Regression tests ran before implementation and failed for missing grouping and criteria support.

**Limits**

- The fake does not evaluate Gmail syntax; configured query-to-ID mappings represent server
  results.
- Tests validate the CLI's documented classification rules, not equivalence to Gmail's full search
  semantics.
- No live account reads or writes are part of this coverage.

### Excluding Other senders (#8)

**Coverage**

- `test_exclude_other.py` covers interactive keep/exclude/default decisions, invalid answers, EOF
  cancellation, final write confirmation, explicit flags, and noninteractive preview/apply.
- It verifies the actual saved plan and retained original entries, not just displayed counts.
- It also covers unusable criteria before authorization, no-other/no-results/all-excluded cases,
  manual exclusions, malformed scans, and retained saved-result verification.

**Fixture checks**

- Existing direct transport contracts cover the synthetic selected messages and update/readback
  behavior.

**Regression evidence**

- Output tests check explicit add/skip group summaries and contact-specific confirmation wording;
  eight wording regressions failed before those messages replaced the selected/excluded summary.
- Fifteen cases failed against the prior implementation before the feature was added.

### Own sending identities and redundant output

**Coverage**

- `test_own_addresses.py` verifies primary/alias exclusions in queries and saved data, parser-side
  protection when search exclusions are ignored, and safe failure on missing/malformed send-as
  data or access denial.
- The updated behavior omits labels matching their address case-insensitively and removes the two
  repeated summary count lines.

**Fixture checks**

- Its send-as fixture uses synthetic inputs in `tests/fixtures/send-as.json` and is
  contract-tested independently.

**Regression evidence**

- Before implementation, regressions demonstrated own addresses being added and redundant email
  labels being saved.

**Limits**

- No live account queries are part of these tests.

### Explicit sender exclusions

**Coverage**

- `test_exclude.py` covers repeatable `--exclude` values, trimming and case-insensitive matching,
  deduplication, automatic exclusions, preview/apply behavior, preservation of existing entries,
  and absence of persistence between runs.
- Invalid inputs stop before authorization.
- A transport that returns an excluded sender followed by an empty search verifies candidate
  filtering still blocks writes.
- New sender labels matching a contact display name or company are omitted in preview and saved
  additions, using the same case/whitespace normalization as address matching.
- Tests cover both identities being present, blank identity lists, and distinct labels with a
  shared prefix.
- Existing email entries remain unchanged.
- `test_exclude_files.py` covers combining multiple files with address flags, duplicate/case
  normalization, comments, blank lines, pasted display labels, relative paths, fresh reads, and
  file/line diagnostics before authorization.
- Missing, unreadable, and non-UTF-8 files are covered.

**Fixture checks**

- Existing search-fixture contract tests independently verify query exclusion behavior.
- A synthetic text fixture has its parsing contract checked independently of CLI integration.

**Regression evidence**

- Four omission cases failed before this change.
- Removing that filter causes an incorrect write and fails the regression; the fixture does not
  rely on the repeated-message guard.

**Live evidence**

- The user also verified live previews with four explicit exclusions: seven additions with
  exclusions versus eleven without; both were declined.

### Wildcard sender exclusions

**Coverage**

- `test_exclude_patterns.py` covers inline/file combinations, deduplication, case-insensitive
  whole-address stars, exact-domain versus subdomain patterns, all/no matches, repeated messages
  from an excluded sender, label/search modes, preview/apply, invalid inputs before authorization,
  progress totals, and the query-length guard on discovered exclusions.
- Assertions inspect Gmail queries to verify that patterns never reach Gmail and concrete
  addresses do, while writes preserve existing contact entries.
- Shared matching also retains the email-removal regression suite.

**Fixture checks**

- Existing fixture contracts validate exact sender exclusions and explicit search result sets
  independently.

### Malformed sender headers

**Coverage**

- `test_malformed_skip.py` checks label/search scans with interleaved valid and malformed
  messages, all-malformed results, last-result skips, preview-only and apply behavior, repeated
  page tokens, and failures after a skip.
- Existing search/progress tests now assert completion with skipped counts.
- Log tests check available metadata, parser reasons, owner-only permissions, body/snippet
  omission, and continued scanning when logs cannot be saved.

**Fixture checks**

- Pagination is independently exercised through the fake transport.
- Tests use synthetic headers only.

**Regression evidence**

- The initial regression run passed that fixture check and failed five product cases before the
  implementation.

### Label sync without filter discovery

**Coverage**

- `test_label_sync.py` checks that label runs have no filter-fetch prompt, `--apply` runs without
  prompts, and neither makes filter requests.
- It also verifies that `--label --exclude-other` fails before authorization and refresh-filters
  is absent from help.
- Existing Gmail label-choice, search-criteria, and sender-selection tests retain coverage of
  those supported paths.

**Regression evidence**

- These five regressions failed before removing filter discovery.

## Presentation and interaction

### Viewer menus and page availability

`test_viewer_menus.py` verifies that page controls use actual terminal width, height, wrapping,
and contact context. One-page lists omit `p`; a typed `p` explains how to view the full list.
Terminal resizing is checked again before paging. After viewing, selection, confirmation, and
multipart conflict menus are restored on their original output stream without stale choices
from a previous decision. Repeated viewing does not select or save anything. Read-only full
view still exits. Three regressions failed against the previous behavior and passed after the fix.

### Full-list viewing once per preview

- Regression tests reject repeated full-list printing and redundant blank lines after field
  selection; both were verified to fail before the fix.
- New previews restore full viewing, while pending decision options remain available after
  viewing or a repeated `v`. Read-only full viewing still finishes the command.

### Concise command help

**Coverage**

- `test_help_reference.py` checks documentation links for every command against existing reference
  headings, essential import review guidance, and copyable URLs in narrow terminals.
- Detailed review rules remain in the command reference; inline help focuses on usage and options.

**Regression evidence**

- These tests failed against the previous help before the change.

### Shared selection ranges

**Coverage**

- `test_selection_ranges.py` covers sparse rows, bounds outside the displayed list, empty ranges,
  combined selections, explicit unavailable numbers, reversed ranges, overlaps, display order, and
  enormous bounds without expanding the numeric span.
- CLI regressions exercise broad ranges in contact creation, collect-email, and grouped review after
  earlier entries have been handled.
- No hidden or already reviewed entries are selected.
- The command reference documents the shared rule; help links to that reference.

### Sectioned output and sender labels

**Coverage**

- `test_sender_labels.py` verifies ordered contact/label/search/additions sections and the forced
  final counter for both terminal and redirected streams.
- New From display names populate the People email `type` field; encoded names and missing names
  are covered.

**Fixture checks**

- The fake transport's custom-label persistence is tested independently.

**Regression evidence**

- The counter and label-preview regressions failed against the previous implementation.
- Both the update response and independent read must preserve the proposed label: temporarily
  disabling that verification caused both lost-label regressions to fail, and restoring it passed.

**Limits**

- Live Google normalization and UI display remain separately unverified.

### Operational timestamps

**Coverage**

- `test_timestamps.py` covers date-once behavior across output streams, same-day completion,
  midnight rollover, multiline continuations, undecorated help, timestamped errors, interruption
  cleanup, untimestamped updating counters in terminal and redirected output, and forced final
  progress.
- Existing output-content tests remove only date/time decoration when checking their original
  contracts; timestamp tests independently check the exact decoration and ordering.
- The output convention is documented in [Contributing](../CONTRIBUTING.md#operational-timestamps) .

**Fixture checks**

- Clocks are injected; no sleeps or live Google access are needed.

### Shared stage progress

**Coverage**

- Progress reporting tracks [issue #3](https://github.com/stansult/contacts-cli/issues/3) .
- Sender-search optimization is tracked in [issue #2](https://github.com/stansult/contacts-cli/issues/2) .
- `test_stage_progress.py` exercises the generic helper independently of Gmail: the 5-second and
  10-second boundaries, fixed start timestamps, backward wall-clock changes, monotonic durations,
  midnight completion, plain redirected output, final details, and updater cleanup on error and
  interruption.
- A synchronized stream observes animation while the main thread waits, then confirms that a
  prompt stops the updater.
- Existing scan, CLI, and timestamp tests now expect one completion line carrying the final sender
  counts and cover unchanged processing results.

**Fixture checks**

- Timing tests use an injected clock; no sleeps or live calls are required.
- The scan callback also runs against the independently tested Google transport fixture to check
  actual inspected-message and invalid-header counts.
- Test-only injected clocks and disabled background animation allow deterministic boundary checks;
  these are not CLI flags.

**Regression evidence**

- Nine regressions failed before the helper existed.
- Regression tests first failed because no status was emitted before the contact request.

### Command active timing

**Coverage**

- `test_command_timing.py` checks monotonic elapsed time excluding input waits, EOF and
  interruption while waiting, nested waits, repeated commands, and footer output on normal and
  exceptional exits.
- An AST check ensures terminal prompts use the shared timing wrapper.
- Help remains undecorated; the timestamp suite checks footer ordering at midnight.
- Browser authorization uses the same wait context.
- Stored collect-email metrics retain their previous elapsed-time semantics.

### Explicit multi-option prompt defaults

- `tests/test_prompt_wording.py` covers separate email conflict options, label removal/replacement,
  duplicate consolidation, Keep/Enter behavior, legacy keys, and returning to selection.
- Existing merge and grouped-review tests assert explicit default wording while preserving their
  saved-state, cancellation, selection, and no-write checks.
- Seven new email/duplicate prompt cases failed against the previous UI. The selection default
  case also checks that Enter actually returns to selection rather than confirming a write.
- Historical layout regressions verified indentation and separation. Current conflict menus
  show one email inline or unnumbered duplicate rows; later cleanup tests cover the revised layout.
- Simple yes/no confirmations retain their existing behavior and notation.

### Batch email, phone, and label listings

`tests/test_batch_lists.py` covers repeatable identifiers combined with UTF-8/BOM files,
validation before authorization, resolved-ID deduplication, and one target read per contact.
Ambiguous inputs support all/subset/skip/cancel; redirected ambiguity errors, and EOF cancels
before target reads. No mutation method may be called during listing.

Output checks cover stable contact numbers after missing targets, single-contact headings,
empty lists, and email/phone duplicate references scoped to each contact. Label tests verify
that both pages of the fixture's label response are read once for the batch and that memberships
remain contact-specific. Existing label fixture-contract and account-count tests retain their
independent pagination, field-mask, and no-contact-mode checks.

Read failures and interruptions preserve earlier output, stop before later reads, and report
listed/skipped/failed/not-attempted counts. Malformed email, phone, and membership data cannot
appear as an empty successful list. An empty contact file never becomes account-label mode.

The initial cases failed 21 tests against the old single-contact implementation. Temporarily
refetching labels for each contact failed the pagination/reuse test; continuing after a read
failure failed all six interruption/failure cases. Both faults were restored before final checks.
Older lookup assertions now reflect missing-target skips and shared batch ambiguity presentation
for these three listings; other commands retain their documented targeting behavior.
The worker-cleanup regression now injects failures at the shared listing entry point and still
verifies subprocess/pipe/transport cleanup on success, reported errors, interruption, and unexpected
exceptions across repeated invocations. Missing-input tests retain the pre-authorization guard;
validation now accepts either inline identifiers or a file instead of requiring `--contact` alone.

#### Repeated targets on single-contact commands

`tests/test_contact_argument.py` checks both single-contact commands: repeating `--contact`
with either the same or a different value fails before authorization. The second occurrence also
uses `--contact=VALUE` to cover that spelling. Single targets still parse, while the eleven
batch-capable commands retain repeated inputs. Main-help assertions cover plural label wording.
The original implementation failed 17 cases; all 30 pass after the change.

### Compact lists and browsing

`tests/test_compact_lists.py` covers the shared terminal view: lists over ten items and tall
multiline lists collapse, retain original numbers, and expose full or paginated details.
Tests check threshold boundaries, terminal-width wrapping, page navigation, invalid choices,
EOF, interruption, and command-local cleanup. Redirecting any standard stream keeps complete
output without browsing prompts. Time spent browsing is excluded from active time.

Selection tests cover hidden eligible numbers, selecting all, returning from a subset to the
complete list, and multiple pending lists. Viewing cannot approve a write. Integration cases
exercise long merge conflicts, possible matches, and phone-formatting previews; conflict target
indices remain unchanged. The batch-list suite checks all three field listings with thirteen
synthetic contacts, both interactively and redirected: one combined results list, no preliminary
matching list, complete details when expanded, unchanged reads, and no writes.

Two initial regression cases failed before implementation. Raising the compact threshold to
1,000 temporarily made the compact-output test fail; restoring ten made it pass. Existing
selection and email-review assertions were updated for hidden-item wording and numbered
unchanged entries while retaining their outcome checks. These checks use synthetic local
fixtures, not live Google contacts.

### Informational rows in selection previews

The shared list renderer accepts unnumbered informational rows and retains their dash markers
in compact, full, paginated, and redirected output. All four renderer regressions failed before
implementation. Email-removal coverage checks that kept email entries and unchanged contacts
are dashed while removable occurrences retain selectable numbers; a number outside the eligible choices
is rejected without changing the selection. Email, phone, label, and custom-field previews use
the same distinction. Ordinary read-only lists and selectable similar-field matches stay numbered.

A separate failing regression caught duplicate-reference suffixes pointing to removed row numbers
in unchanged email lists. Those informational rows now show each stored entry without a numbered
duplicate reference; numbered read-only lists retain their references.

#### Preview block timestamps

- `tests/test_timestamps.py` covers nested preview scopes, blank lines, fresh blocks,
  and cleanup after an exception.
- `tests/test_batch_remove_email.py` checks a timestamped removal heading, plain kept-entry
  heading, and fresh timestamps for selection and subset review without writes.

### Pager boundary controls

`tests/test_compact_lists.py` verifies first, middle, last, and single-page prompts;
only usable directions are offered. Enter advances until the last page, then returns.
Unavailable directions and invalid input do not reprint page content. EOF returns and
interruption restores viewer state. A command-level test returns from the last page to
selection, cancels, and verifies no writes. Five boundary regressions failed against the
old unconditional prompt before the shared pager was changed.

## Transport and diagnostics

### Expired or revoked authorization

**Coverage**

- `test_expired_authorization.py` exercises a rejected refresh through the real worker process,
  credential loader, and CLI.
- Coverage includes acceptance and command resumption, decline, Enter, EOF, noninteractive
  options, failed authorization, and a second rejection without a prompt loop.
- Negative cases keep transient refresh failures, invalid clients, connection failures, DNS
  errors, and misleading message text out of the browser-recovery path.
- Existing authorization tests verify successful token replacement and preservation on denied or
  timed-out consent.

**Fixture checks**

- The network-blocked worker fixture supplies a structured OAuth `invalid_grant` error; a separate
  protocol test verifies its exception type and reason.
- Synthetic token bytes remain unchanged unless the authorization flow explicitly saves
  replacement credentials.

**Regression evidence**

- Seven prompt/recovery cases failed against the previous generic-error handling before the fix.

**Limits**

- No live tokens or Google calls are used.

### Isolated read deadline transport

**Coverage**

- `test_read_deadline.py` exercises `DeadlineHTTP` and the production worker protocol with a
  synthetic transport in `fixtures/deadline_worker.py`.
- No Google access or credentials are needed.
- Coverage includes DNS and response stalls, continuous response delay, retry backoff, worker
  termination and forced kill, Ctrl+C cleanup, refreshed credentials reused by subsequent reads,
  HTTP error bodies, long GET queries encoded as POST, write rejection inside a read, unchanged
  parent-side writes, initial token-refresh deadlines, and parent-side metrics/diagnostics.
- The connected-client test verifies Gmail and People reads use the deadline transport;
  authorization tests verify refreshed tokens are saved.

**Fixture checks**

- The fixture disables sockets and uses blocking pipes for stalls; direct protocol tests
  independently verify success, HTTP rejection, and DNS failure responses.
- Fixture marker files establish that each stalled worker reached the intended operation.

**Regression evidence**

- The elapsed-time regression failed with a deliberately doubled deadline and passed after
  restoring it.
- The connected-client assertion failed before activation.

**Live evidence**

- The transport was independently validated with authorized read-only Gmail-label and contact
  reads before activation.

**Limits**

- Offline tests do not establish live service latency or network reliability.

### Persistent read transport

**Coverage**

- [The transport design and benchmark guide](persistent-reader-prototype.md) describes the worker and its local-only test server.
- Intentional DNS-stall scenarios still test the client resolver independently.
- These tests now import the production worker and IPC client directly.
- `test_read_deadline.py` also verifies successful retries reuse the process, connection failures
  replace it, backoff shares the original deadline, refreshed read credentials reach parent-side
  writes, and command exits close resources on success, handled errors, interruption, and
  unexpected exceptions.
- Repeated CLI invocations get separate workers.
- The installed-wheel suite starts the real packaged worker and checks its write guard with
  external actions blocked.

**Fixture checks**

- `test_persistent_reader_probe.py` runs a child fixture with real loopback HTTP keep-alive,
  synthetic credentials, explicit stalls, and protocol failures.
- Server startup skips `HTTPServer`'s reverse-DNS lookup; a regression test forbids both hostname
  and reverse-address resolution while exercising a complete fixture request.
- Deadline probes prepare the blocking operation and receive an explicit readiness reply before
  starting the unchanged 0.4-second parent deadline. DNS readiness comes from the resolver stub;
  slow-body readiness follows the partial response flush. There are no marker-file rewrites.
- `test_reader_fixture_readiness.py` independently checks flush-before-ready ordering, no readiness
  after a failed flush, and the preparation/blocking protocol using a raw subprocess without the
  production reader. Worker cleanup and restart assertions remain in the product probes.
- The retry fixture independently proves a 503-then-200 sequence.
- The fake Google transport exposes close calls, and the installed subprocess guard appends
  evidence from both parent and worker.

**Regression evidence**

- The server-startup DNS regression failed at `HTTPServer.server_bind` before the override.
- Integration regression sensitivity was checked with reversible faults: disabling connection
  reuse, skipping command cleanup, dropping refreshed credentials, and extending the read deadline
  each failed the corresponding test.
- The December 1 macOS failure in [run 46767677825](https://github.com/stansult/contacts-cli/actions/runs/46767677825)
  found an empty marker during the slow-body timeout probe. The fixture could be killed between
  truncating and rewriting that marker; its marker also preceded the partial-body flush.
  This was classified as a test-harness race, not evidence of a product timeout failure.
  Moving the new readiness signal before flush makes both flush-order contract tests fail.
- Each fault was restored before the final complete suite.

**Limits**

- The loopback fixture is an explicit exception to socket-free child fixtures: it binds only
  localhost and never contacts Google.

### People API pacing and rate recovery

**Coverage**

- `test_people_quota.py` covers the 80-request rolling window, shared read/write accounting, Gmail
  isolation, explicit rate rejections, bounded retries, Retry-After, daily/unknown quota failures,
  uncertain writes, and cancellation before another request.
- No Google calls or real quota waits are needed.
- Display-name tests verify both redundant and meaningful names and unchanged underlying data.

**Fixture checks**

- `test_people_quota.py` uses independently checked scripted HTTP responses and a virtual clock.

### Metrics

**Coverage**

- `test_metrics.py` checks the [metrics contract](metrics.md) : real discovery-client call counts, partial runs,
  outcomes, private-data exclusion, storage failures, and summary grouping.

**Fixture checks**

- Retry measurement uses a synthetic HTTP transport with independently checked attempts and
  disabled backoff sleeps.
- Tests redirect logs into temporary directories; they never record real runs.

### API error logging

**Coverage**

- `test_error_logs.py` verifies full JSON, non-JSON and binary error bodies, HTTP status and
  method, command context, unique private files, request-data exclusion, read/write failures, and
  failure to save a log without masking the original error.

**Fixture checks**

- A real Google HttpRequest with a synthetic transport checks exact response preservation and no
  mutation retries.
- Tests redirect logs into temporary directories through `CONTACTS_CLI_ERROR_LOG_DIR`.

### Email verification diagnostics (#10)

**Coverage**

- `test_verification_details.py` checks named field differences, raw omitted versus true
  sourcePrimary values, unpaired duplicate counts, and update-response versus readback stages.
- Verification now allows primary assignment when no source-primary choice was recorded, while
  preserving explicit choices, email content, and duplicate counts.
- The affected diagnostic test now expects success; additional regressions cover explicit-primary
  loss and content loss during normalization.
- Success creates no verification log.
- Email verification failures still save bounded local evidence as described below.

**Fixture checks**

- `test_primary_normalization.py` independently checks synthetic transport normalization, then
  exercises the actual update response and independent readback through the API.

**Regression evidence**

- The original seven cases failed before the diagnostics were added.
- A later user reproduction confirmed that omitted-to-true sourcePrimary caused a false
  verification failure.
- Both API regressions and the omitted/false-to-true unit regressions failed before the fix.

**Limits**

- Tests use synthetic contacts and do not establish other Google normalization behavior.

### Verification log retention

**Coverage**

- `test_verification_logs.py` covers raw before/expected/saved email snapshots, both failure
  stages, command context, owner-only files, no logging on success, and unavailable readback.
- Retention uses independently created files with explicit timestamps to verify exactly 20
  verification logs remain and HTTP/unrelated files survive.
- Storage failures preserve the original unverified error.

**Regression evidence**

- Six regressions failed before logging was implemented.

### Opt-in run diagnostics

**Coverage**

- `test_run_diagnostics.py` reads the flushed log from inside a pending message-list request, then
  checks success, timeout/retries, interruption, exit codes, exception frames, credential
  redaction, file permissions, and context reset.
- Retry backoff is removed only in tests; the client still performs its actual retry logic.
- Retention uses independently created files with explicit timestamps and checks that unrelated
  log types survive.
- Storage failure must preserve the command result.

**Fixture checks**

- `test_run_diagnostics.py` runs collect-email with `--diagnostics` through the real API client and
  synthetic transport.

**Regression evidence**

- Four regressions failed before implementation.
- The default-run regression confirms that omitting `--diagnostics` creates no run trace or
  diagnostic messages; it failed against unconditional tracing before the opt-in gate was added.

**Limits**

- These tests do not call Google or establish the live failure cause.

### Quota wait countdown

`tests/test_quota_countdown.py` uses virtual time and an in-memory terminal to check countdown
updates, fractional and zero waits, 60/121-second boundaries, oversleep handling, clean redirected
output, and nested progress restoration. Retry integration confirms the full Retry-After delay
before replay and no second write after interruption. Failures clean up the live line; quota
waiting remains included in active time. Existing quota tests retain rolling-budget and bounded
retry coverage, including the independently checked scripted HTTP rejection fixture.

Three countdown regressions failed against the previous implementation before the change.
These tests use no network requests or real waits.


#### Readability follow-up

Compact-view tests check field values in previews, one viewing menu, whole-entry page packing,
continued headings for oversized entries, and preservation of every field on narrow pages.
Batch listing tests retain single-contact numbering and verify unnumbered multi-contact fields,
duplicate markers, label membership isolation, and summaries only for incomplete outcomes.
Countdown tests verify remaining-only text, selective completion summaries, and resumed outer-stage
timing; interruption and retry safety assertions remain in place. Initial output regressions
failed before the changes; existing assertions for removed completion lines and success summaries
were updated alongside the approved behavior. All examples are synthetic and offline.


Dash-alignment regressions cover one-, two-, and three-digit contact numbering in full and paged
views, plus compact-preview numbering independent of the complete list width. Field values,
labels, and duplicate markers remain intact; batch tests cover all three field-list commands.
All four new cases failed before the alignment change. Single-contact numbered lists are unchanged.


Inline empty-status cases cover email, phone, and label batch listings while keeping single-contact
output unchanged. Phone-format examples preserve international, national, and extension text
without dash prefixes. Pager regressions check that invalid input repeats only the prompt and
that page transitions have one blank line. All five cases failed against the previous behavior;
fixtures use synthetic contacts and no writes.


Read-only full-view regressions supply only `v` (also after returning from pages), so any extra
prompt fails the test. Batch listings run with the same single-answer contract. Existing
selection and confirmation cases verify that viewing still returns to the pending decision
and cannot authorize a write. Both new cases failed before the read-only exit change.

## Testing infrastructure

### Testing documentation checks

- `test_ci_scope.py` permits lightweight checks for the exact `tests/README.md` path, alone or
  with other ordinary documentation. Mixed code changes, fixture Markdown, and other Markdown
  under `tests/` still require full checks.
- `test_repository_checks.py` verifies that a missing file or heading linked from the tests README
  fails documentation checks, then repairs each link and verifies success.
- Two routing cases and both broken-link cases failed before the implementation change.
  Temporary fixture directories contain only synthetic Markdown; no application or Google calls
  are needed to establish these contracts.


### Label and custom-field transcript review

- `usability-label-custom.json` exercises account and contact label operations, case choices,
  wildcard and subset removals, custom-field exact pairs and case variants, duplicate counts,
  mixed unchanged contacts, cancellation, reselection, partial success, reruns, and long views.
- Eight transcript regressions failed before correcting all-unchanged label viewing prompts
  and zero-heavy label/custom-field completion summaries. The corrected flows finish no-ops
  directly and retain nonzero failure information in one summary block.
- Existing failure-policy assertions now require absent zero counts while still asserting
  continuation, interruption, unverified writes, and remaining unattempted contacts.
- The independent last-membership fixture contract failed when its guard was temporarily
  disabled, then passed after restoration. No temporary fault is retained.
- The scenario runner checks account group definitions and the unrelated fixture contact as
  well as every target's complete editable state. These are synthetic offline outcomes;
  transcript inspection remains a separate usability review.

## Whole-contact removal

`test_contact_removal.py` covers required targets, silent plural alias, identifier/file overlap,
filters, ambiguous matching with `--apply`, preview-only runs, subset selection, returning to
selection, cancellation, stale source/etag/content, missing targets, and independent readback.
It distinguishes explicit absence from malformed responses, retained contact data, profile-only
responses, and verification failures. Contact-specific rejection continues; uncertain outcomes,
shared failures, and interruptions stop. HTTP deletion failures are checked for no replay.

The raw HTTP fixture contract tests independently verify deletion, not-found readback, repeated
missing deletion, rejection without mutation, profile preservation, and exclusion from matching
lists while unrelated contacts remain intact. The fixture retains deleted records internally for
assertion evidence; `deleted` determines their visibility. It does not emulate Trash restoration.
The transcript runner asserts the exact deleted-resource set, as well as unchanged unrelated
account data, and records that set in exported evidence.

Regression sensitivity was checked by temporarily bypassing the stale guard, bypassing retained
contact verification, disabling fixture deletion, and corrupting the transcript's expected deleted
set. Each fault produced its intended assertion failure; all temporary faults were restored.

An authorized isolated live probe on November 30, 2026 verified `deleteContact`, not-found readback,
and recovery through Google Contacts Trash with the same resource ID. Tested fields included
name, email, phone/extension, company/title, notes, custom fields, and default membership; photo and
custom-label recovery were not tested. This validates the new API operation, not a live test of the
finished CLI. The public API has no restore endpoint. The offline suite never accesses an account.

## Terminal-sized pages

`test_compact_lists.py` verifies terminal heights of 4, 10, 24, 40, and 60 rows: the content
budget is height minus five, with a minimum of one row. Tall terminals use their available
space; complete contact blocks remain together, no rows disappear, and subsequent page views
recompute geometry after resizing. Tall-page and resizing regressions failed against the old
20-line cap before the fix. The compact-preview threshold remains 20 lines, independently of
page size.

## Retained quota wait summaries

Virtual-time tests in `test_quota_countdown.py` check the one-second local-pacing threshold,
actual elapsed time including sleep overshoot, and retained Google rate-limit retry numbering.
They check the final visible text after countdown erasure, not only raw redraw output. Every
retry wait retains a completion line, even below the local-pacing threshold. Nested progress
resumes without resetting its clock; short pacing pauses add no completion lines. Interruption
and sleep failure do not claim successful completion, and redirected output retains its existing
single plain wait message. The substantial-pacing, retry, and elapsed-time regressions failed
against the previous silent-cleanup implementation before the change.

## Contact-removal recovery wording

Preview, verified completion, explicit rejection, and uncertain deletion tests keep the recovery
URL, Recover action, and 30-day retention together. Operational output omits the CLI restore
limitation; help and documentation retain it. The uncertain-outcome warning and distinction
between verified and unverified removals remain intact. Four wording regressions failed before
the change; removal transcript scenarios also reject the previous wording and check repetition
only when completion warrants recovery guidance.

### Contact removal review and interrupted-wait wording

`test_return_to_selection_labels_candidates` checks that both Enter and `n` restore the full
contact-removal candidate heading while subset confirmation retains its selected heading.
`test_interrupted_countdown_has_no_cancel_instruction` checks local pacing and Google retry
waits with virtual time: the live instruction remains available, but the final visible message
reports the remaining time without telling the user to cancel again. All four cases failed
against the preceding implementation before the fixes and pass with the corrected behavior.

### Long contact display boundaries

`tests/test_contact_display_pages.py` checks first-page content, intact multiline addresses,
continued contact/field context, line preservation on tiny screens, nonduplicated formatted
addresses with unique structured components retained, and singular field labels. The heading-only,
missing-context, duplicate-address, and field-label regressions failed before the display fix.
The compact-list tests require a single hidden-details notice. The synthetic
`contact-all-field-pages` scenario exercises the actual CLI viewer with long notes and addresses;
its local transcript is reviewed alongside shared list and field-edit examples.

IM-account and relationship display tests cover readable value order and missing components,
with input data preserved. Five new wording assertions failed against the previous formatter
before the correction; label-only relationships already had the intended presentation.

### Generic email JSON adapter

`test_field_email.py` covers case-insensitive address identity with exact labels/display names,
omitted-property and primary preservation, no-op duplicates, ambiguity and one-entry replacement,
Keep both, grouped and individual review, subset selection, cancellation/reselection, partial
clearing, selector AND/OR, validation before authorization, stale previews, and exact verification.
Eight initial regressions failed before adapter support. A direct HTTP fixture test independently
checks mixed email/custom writes, duplicate preservation, an untouched phone, and stale rejection.
The shared all-fields fixture now exercises ten field types and exact mixed-update masks.

On 2026-12-01, an explicitly authorized isolated probe updated and cleared emails with the nine
existing generic fields, read back both results, and preserved an unrelated phone. It checked
identical duplicate emails, labels, case spelling, and a supplied display name. The synthetic
contact was deleted during cleanup. Seven requests completed in approximately 5.0 seconds,
with a 15-second limit per request and no automatic retries. This establishes the request shape,
not acceptance of every interactive adapter path. User-run adapter acceptance remains pending.

The email transcript catalog covers eight scenarios (nine terminal captures), including grouped
and ambiguous choices. Disabling readback verification in an isolated test process made all four
corruption checks fail; the normal verifier passes them. No fault was retained in source.

## Persistent request budget across CLI runs

`test_persistent_quota.py` exercises real temporary SQLite files with injected monotonic time:

- Consecutive instances share the rolling 80-request window and prune expired reservations.
- Four separate processes contend for one file: exactly 80 of 120 reservation attempts succeed.
- A direct SQLite transaction test independently establishes exclusion and rollback behavior.
- Production connection setup shares the default file across token paths, creates it lazily with
  private permissions, and attaches the same budget to People reads and writes. Gmail bypasses it.
- Retry cooldowns survive interruption and exhausted retries; shorter cooldowns cannot replace
  longer ones. Waiting releases the lock and rechecks any subsequent cooldown extension.
- Clock reset preserves remaining waits. Invalid state, unsupported versions, and disk errors
  stop before another request; transactions roll back incomplete reservations.
- State stays small, contains timing data only, and leaves no permanent journal/lock file.

The installed-package test reserves a complete window and verifies a second instance's remaining
wait outside the checkout. No test reads real tokens or contacts, or accesses the user's budget.
Existing deadline, uncertain-write, quota-retry, and countdown tests retain their contracts.

Regression sensitivity was checked by disabling both shared acquisition and cooldown recording in
an isolated test process: three wait/interruption tests failed for missing behavior and passed
with the real implementation. No temporary fault was written into product source. Countdown
wording remains unchanged; existing terminal/redirected-output tests cover its presentation.

### Generic phone JSON adapter

`test_field_phone.py` covers normalized/canonical aliases, extension isolation, omitted labels,
format and primary preservation, duplicate no-ops, single-occurrence replacement, Keep both,
partial selectors/clear, invalid input before authorization, mixed updates, reruns, conservative
conflict grouping, and verification of label/extension/count/primary/unrelated-field corruption.
Three focused regressions failed before implementation because canonical aliases were added as
new entries instead of matching existing phones. Probe regressions first failed without the new
option, then passed; injected readback faults independently verify detection and cleanup.
The fixture's mixed phone mask and preservation behavior are asserted independently. It does not
regenerate canonical phone output after writes; the canonical-alias rerun test explicitly restores
that output-only field and checks that writes omitted it.

On December 1, 2026, an explicitly authorized isolated probe updated and cleared all eleven fields
including phones, emails, and custom fields. Seven requests took approximately 4.4 seconds.
Readbacks preserved exact phone formatting, base/extension identities, duplicate counts, labels,
and an unrelated external ID. The newly created synthetic contact was deleted; existing contacts
were not read or changed. Private evidence remains in the ignored local logs folder.

`usability-field-phone.json` covers grouped replacement, individual Keep/Replace, ambiguous saved
entry choice, Keep both, partial clearing, mixed cancellation, duplicate no-op, and long subset
selection at two terminal sizes. These offline scenarios do not substitute for user live acceptance.

### Field review sequence (#13)

- `test_field_review_sequence.py` checks immediate email-group individual review before phone
  review, mixed decisions, cancellation without writes, subset leftovers, and dependent same-target
  edits evaluated against earlier decisions.
- Selected previews retain proposal field/identity order, including subsets and pre-existing custom
  fields. Saved-phone replacement choices omit canonical forms while retaining extensions and
  primary markers; the original data remains intact.
- New sequence and canonical-display assertions failed against the previous implementation.
  Synthetic mixed-group transcripts complement these behavioral checks; live acceptance is separate.

### Single-conflict preview reuse

`test_single_field_review.py` checks ordinary/ambiguous phone conflicts, explicit apply,
cancellation, changed snapshots, and fresh context after subset selection or reselection.
Five assertions failed on the duplicated-detail implementation before the fix. The generic phone
transcripts also cover a long single conflict with full viewing and local saved-entry selection.
Only exact, immediately preceding single-conflict proposals are reused; mutation decisions and
final approval remain separate.

### Contextual input errors

`test_input_error_messages.py` covers explicit email filters, inline and file-based email edits,
control characters, JSON filesystem/encoding/syntax errors, duplicate keys, nonstandard constants,
and malformed contact-list responses. Invalid CLI inputs stop before authorization. Contact-read
errors are shared across lookup and duplicate checking without referring to contact creation;
actual Gmail parsing retains its header-specific diagnostics.

Before the fix, 25 new cases failed for the intended missing context or misleading wording.
The two duplicate-key cases already preserved their path and reason. These tests use local files
and injected response values; no live Google access is involved.

### Collect-email command name and silent alias

`collect-email` is the visible command; `sender-sync` remains a silent alias normalized before
argument parsing. `test_collect_email_name.py` checks canonical help under either spelling,
global options before the command, and real fake-API label/search saves followed by no-op reruns.
The existing sender workflow tests now exercise `collect-email`, including exclusions, malformed
headers, selection, diagnostics, metrics, and verification. Installed-package help covers both names.
Nine rename assertions failed against the old parser; the two existing legacy workflows passed.

### Participant discovery and checkpoint foundation

The initial isolated stage for #12 was tested before CLI integration, without a contact writer.
See [participant discovery](participant-discovery.md) for the contract and limits.

- Extraction tests cover independent From/To/Cc fields, malformed/repeated headers, encoded names,
  empty groups, own-address and explicit exclusions, conservative query criteria, case, dots and tags.
- Store tests use real SQLite transactions, verify interrupted candidate writes roll back with the
  processed marker, preserve counts on replay, cap provenance examples, reject wrong accounts and
  settings, refuse corrupt/future stores, and verify private file modes and explicit deletion.
- An independent subprocess reports that it holds the actual scan lock; a second owner is refused.
  Killing the process then allows another owner, establishing crash recovery without stale PID guesses.
- Coordinator tests cover complete enumeration with known senders/new recipients, repeated IDs,
  expired tokens, partial review and resume, missing-message gaps, unresolved save outcomes,
  low estimates, large-scan consent, and mailbox changes without claiming snapshot semantics.
- Probe fixtures independently validate actual client-built GET requests, metadata masks and
  endpoint restrictions. Tests verify sample bounds, zero retries, deadline accounting, exclusive
  evidence logs, and offline defaults. No test accesses a live account.
- Seven discovery-only transcripts cover completion, pause/exit/review/continue, workload consent,
  invalid answers and malformed-header gaps. Their assertions run with the full suite; export and
  human-readable review remain separate.

Controlled faults that committed candidate state before the processed marker, removed To/Cc from
the request, or disabled account verification each failed the corresponding targeted test. The
correct implementations were restored and the focused suite passed. These checks establish local
behavior, not live Gmail compatibility; the new read probe remains a separate integration gate.

### Collect-contact discovery integration

The discovery-only CLI reuses the live-probed metadata shapes; it has no contact-write route.
`test_collect_contact.py` runs the real entry point through a strict fake Gmail HTTP transport.
It checks query and label modes, local scan listing/deletion without credentials, confirmation,
invalid-input preflight, account mismatch, saved exclusion-file contents, large-scan refusal and
resume, label-ID persistence, correct custom-store resume instructions, omissions, interruption,
and active scan ownership. Completed scans perform only account verification before redisplay.

`test_gmail_discovery.py` checks actual client-built requests and error causes: explicit expired
page tokens map to a bounded restart; unrelated 400/401/403 responses do not. Message 404 becomes
an omission, while listing 404 stays an error. Real SDK transient retries stop after four attempts;
production transport requests enter the shared 15-second deadline and clear it on failure.
The underlying worker/deadline fixture contracts remain independently covered by existing tests.

Ten CLI tests failed before the command existed. Full entry-point transcript checks then exposed
stamped menu rows (five failures) and unindented name alternatives (six failures); fixes passed the
same assertions. Nine synthetic CLI transcripts cover both sources, workload prompts, partial
review/continue/exit, and compact/full/page browsing. Installed-package checks include command help
and a local empty scan listing with the network/browser guard active.

The authorized query and label probes established small-sample read compatibility, not complete
CLI live acceptance, large-mailbox throughput, or contact creation. No new live access is part of
the automated suite. Current saved-scan and contact-write limitations remain documented explicitly.

## Readable duration output

`test_duration_output.py` exercises active-time summaries, live stage elapsed time,
completion durations, and terminal/redirected quota waits with virtual clocks. It
covers minute/hour rounding boundaries and durations over 24 hours, preserving
existing precision and actual wait lengths. Eight cases failed against the old
seconds-only output before the formatter was wired in; the short-duration case
already passed. Existing timing tests retain input-wait exclusions and interruption
coverage. Numeric diagnostic durations are unchanged.

### Discovery workload and presentation cleanup

`test_discovery_cleanup.py` independently checks a synthetic 100-ID page fixture, then exercises
real SQLite queue state and the discovery coordinator. Actual 500/601-message scans with an
estimate of 201 require consent before any header read; a small scan with a large estimate does
not. Decline/resume reuses queued IDs, interruption preserves the listing cursor, and ten
preliminary pages with an undetermined size require consent instead of unbounded counting.
Noninteractive refusal, explicit consent, empty scans, completed-scan redisplay, singular counts,
measured interrupted segments, quoted executable resume commands, shared/mixed account lists,
and bounded observed-name previews with complete paginated/redirected details are covered.

Ten initial cleanup regressions failed against the pre-cleanup behavior before implementation;
the corrected implementation passed those same assertions. Controlled faults that extended the
preliminary page budget or replayed the result prompt twice also failed their targeted regressions;
the correct implementations were restored and passed.

Authorized read-only live acceptance on December 2 confirmed the revised guard: Gmail returned
201 as its estimate on each of five listing pages, but 500 actual IDs triggered consent before
any header reads. An operation audit confirmed five list GETs and no message-header requests;
noninteractive execution stopped with explicit-consent guidance. Completed-scan redisplay made
only the sending-identity request. A printed resume command worked from another directory;
interruption preserved an increased inspected count, showed the measured segment duration, and
returned bounded partial results with resume instructions. A real candidate with 183 observed
names used 12 detail pages; next/back/return navigation worked. This verifies discovery cleanup,
not contact creation or saving. Private evidence remains in ignored local live-test records.

### Bare resume scan picker

`test_scan_picker.py` exercises bare `--resume` through the real parser and local SQLite store.
Six scenarios failed before optional-ID parsing and selection were implemented. Tests cover
incomplete-first/newest-first ordering with continuous numbers, completed-result routing without
message reads, normal incomplete-scan discovery, wrong-account protection, cancellation/EOF/Ctrl+C
before authorization, empty stores, noninteractive explicit-ID guidance, invalid combinations,
no single-item or Enter default, and full/page browsing with a custom store. The fixture's saved
completion flags and timestamps are independently checked. Synthetic transcripts cover mixed
selection and paging/full-list/cancel transitions; explicit-ID tests remain in the discovery suite.

Picker cleanup regressions reproduce a three-incomplete/five-completed store whose combined
output needs pages even though neither group alone exceeds the old threshold. Tests verify
page access, preserved numbering, a bounded preview, one shared account, no redundant row
status, and singular observed-name overflow. Three regression scenarios failed against the
previous implementation before the fix.

Terminal-geometry regressions cover short (24-line), medium (40-line), and tall (65-line)
pickers with short and wrapping queries. They check both group headings, exact visible-plus-hidden
scan totals, page availability, and preservation of all IDs through full/page views. Three
medium/tall cases reproduced the second-compaction bug before the fix. The shared renderer's
explicit compaction opt-out also has terminal/redirected coverage; temporarily ignoring the opt-out
made its prepared-summary regression fail, and the fault was restored before final verification.

User-run live acceptance on December 2, 2026 confirmed all eight saved scans appeared in the
correct incomplete/completed groups, with continuous numbering and a single shared account.
Selecting an incomplete scan resumed the intended checkpoint, advanced its inspected count
from 79 to 143, and interruption/exit saved progress. Earlier checks covered invalid answers,
cancellation, and completed-result redisplay. The final compact/page geometry is verified by
offline terminal-size regressions; no claim of a final live paginated retest is made.

### Candidate selection, combining, and names

`test_candidate_review.py` covers the pure session-local plan: query criteria versus header origin,
one-list fallbacks, case/subdomain matching, stable source numbers, explicit cross-address
combining, name alternatives, blank/typed names, optional email labels, undo, and detached outputs.
Same names never silently combine candidates, and plans leave source candidates/provenance intact.
Temporary faults disabling grouping, dropping combined addresses, and bypassing unresolved-name
checks were each detected by the intended regression, then restored.

`test_candidate_review_cli.py` exercises review transcripts and the real CLI through the existing
strict Gmail metadata fixture. It covers new discovery, completed resume and bare-picker resume,
interrupted incomplete review, gaps, own/explicit/exclude-other filtering, option validation before
authorization, noninteractive email-label rejection, cancellation/EOF/Ctrl+C, reselect/reset,
and name-list pages.
Invalid combinations, wrong source numbers, repeated viewing and viewer-letter text input are
checked without a contact API. Completed resume performs only the sending-identity request, while
saved discovery candidates remain unchanged and review labels/choices are not carried into reruns.
The original CLI regression first failed because its review options were absent; the subsequent
automatic-review simplification removes the temporary `--review` flag.

Synthetic transcripts are reviewed under the ignored local transcript directory; export instructions
are in [usability review](usability-review.md#candidate-contact-review). This is offline verification,
not live acceptance of candidate review or evidence that the later save workflow exists.

The review milestone passed 3,595 full-suite tests. Two final name-review regressions then
covered restoring a single observed name after an override and one timestamp per name-review
block; both failed before the correction. The final focused rerun passed 333 tests across review,
discovery, selection/viewers, criteria, checkpoint storage, help, and global options. No new live
Google access or contact-writing verification was performed for this local review milestone.

### Automatic collect-contact review and partial-scan opening

`test_collect_contact_flow.py` verifies automatic review after query/label discovery, bare-command
examples without store/account access, removal of `--review`, and the incomplete-scan menu.
Enter/`r`, `q`, EOF, and Ctrl+C perform only account verification, with snapshots, candidates,
warnings, and outcomes unchanged. Picker selection reaches the same default review path.
Explicit continuation reads only pending messages and retains workload consent; invalid menu
answers reprompt. The strict metadata fixture rejects contact writes and unexpected requests.
Regressions for saved review, exit without discovery, automatic review, and bare usage failed
against the previous flow before the fix. The synthetic partial fixture contains one inspected
and one pending message; assertions verify both the saved state and exact network-call boundary.

Updated full CLI transcripts cover automatic selection after discovery, full/page return,
name alternatives, and interrupted partial review. Focused verification passed 359 tests across
candidate review, discovery/coordinator/storage, fixture contracts, picker/viewers, help, criteria,
and global options. Ruff lint/format and local documentation links passed. This is offline
verification; no live Gmail/Contacts access, full-suite rerun, commit, or push was performed for
this simplification.

### Editable candidate preview cleanup

`test_candidate_cleanup.py` covers one editable proposal list, direct retained-number name review,
Enter-to-close, available-action errors, no redraw after returning without a name edit, single-group
headings, one shared name-alternative explanation, and quoted runnable usage examples. Narrow,
normal, and tall terminal cases retain all candidate numbers and name choices through pages.
The initial five regressions failed against the previous review flow before implementation.

CLI partial-scan tests assert one timestamp for the candidate introduction and no extra blank line
on entry. Interruption review retains progress/duration but omits the exit-only resume command.
Temporary faults restoring the extra blank line and the partial-review resume command were each
detected, restored, and rerun successfully. Existing exit/failure resume guidance remains covered.
Updated synthetic transcripts exercise combining, undo, name alternatives, typed/blank names,
reselection, cancellation, pages, and interruption without a separate preview step.

The final focused run passed 368 tests across review, discovery, checkpoint storage, metadata
fixture contracts, selection/viewers, help, criteria, and global options. Ruff lint/format,
documentation links, and whitespace checks passed. Transcript inspection confirmed the shorter
flow. These are offline checks, not a full-suite/package rerun or live account acceptance test.

## Shared-information assignment

`test_shared_information.py`, `test_shared_information_ui.py`, and
`test_shared_information_cli.py` cover the optional file/model stage of `collect-contact`:

- Allowlisted editable fields, existing JSON validation, stripping model metadata/generated values,
  source ownership checks, detached projections, and separate organization entries/components.
- All-recipient defaults, explicit subsets/none, stable candidate numbers, retained scopes after
  name edits, and invalidation after candidate combinations.
- Lazy model reads using the existing full-contact request, ambiguity/cancellation/missing models,
  no contact writes, and unchanged saved discovery during partial review.
- Explicit phone opt-in, multiline addresses/notes, reset/backtracking, and long-list viewing in
  38×12, 90×24, and 140×65 terminals. Tall one-page views do not advertise pagination.

Controlled faults assigning every entry to everyone and retaining source-primary metadata each
failed the intended regression test; both were restored and the tests passed. Synthetic transcript
review removed doubled spacing before name editing and kept long values out of repeated page
headings. Transcript exports remain ignored and reproducible. These checks verify local behavior;
this milestone does not implement contact saving or claim live model-contact acceptance.

Final local verification passed 3,679 tests, lint/format and documentation checks, plus 30
installed-package tests and clean archive/install checks. Live acceptance is deferred by the user
until after the next collect-contact milestone, so assignment and saving can be tested together.


## Collection matching and saving

`test_collection_reconcile.py` and `test_collection_saving.py` cover the saving continuation of
`collect-contact`, using the real CLI and SQLite journal with strict fake Google transports:

- Match by candidate email/full name, excluding shared phone/company identity; handle ambiguous
  targets, create-separately decisions and multiple proposals consolidated into one saved target.
- Reuse grouped additions and email-label review; preserve saved names, email spelling/display
  names, unrelated fields and shared-information recipient scopes.
- Select a subset, cancel or return before writing, repeat a successful save as a no-op, and
  require explicit final consent for incomplete discovery or omitted messages even with `--apply`.
- Allow clean noninteractive new contacts/shared-file defaults and already-complete results;
  reject unresolved names or changed existing targets requiring review.
- Preflight size and current target state before label creation; continue after contact-specific
  rejection or verification mismatch while reporting only verified successes.
- Record intent before writes and created target IDs before verification. Stop after unknown
  writes, interrupts or journal failures; reconcile uncertain contact/label results without
  automatic retry, then rebuild decisions from current saved data.
- Resume partial success without duplicating created contacts, retain target ownership if its
  email changed, and require normal save consent when a verified prior target was deleted.
- Exercise compact/full final previews in narrow, normal and tall terminals without saving
  through viewer actions; scan deletion explains loss of save/recovery evidence and cancellation
  preserves it.

Fixture checks independently verify candidate extraction/checkpoint completeness and transport
create/read/update behavior. Controlled faults allowing shared identity into matching, suppressing
the created-target journal callback, and bypassing incomplete-scan consent each failed the intended
regression, were restored, and passed afterward. Transcript review is documented in
[the usability guide](usability-review.md#collection-matching-and-saving).

This milestone reuses established Google request shapes and guarded writers. Local verification
is not live Google acceptance; shared assignment and saving still need the combined live retest.

Final local verification passed 3,724 tests, lint/format and documentation checks, plus 30
installed-CLI tests and clean archive/install checks. The 45 new tests include identity isolation,
end-to-end saving, independent fixture contracts and the scan-deletion evidence wording.
The singular unchanged-contact summary and scan-deletion wording assertions also failed against
the previous wording before their corrections, then passed. No live Google writes were performed.

## Matching saved discovery scans

`test_scan_reuse.py` covers the interactive new-search suggestion, using real CLI routing,
SQLite records and the existing metadata-only fake HTTP transport:

- Account, sending identities, exact query/resolved label ID, normalized exclusion patterns and
  exclusion mode determine matching. Label renames retain identity; different query spellings
  do not imply equivalence. Latest update wins regardless of completion state.
- Review reads saved participants without message reads or checkpoint changes; continue uses
  the original scan without a second resume-choice prompt; Enter/new starts fresh and preserves
  the older record. Cancel/EOF, including cancellation from the filtered picker, make no scan.
- Completed scans cannot continue. Terminal `--apply` still asks; redirected runs start fresh.
  Older choices expose only matching records with stable numbering and normal viewer controls.
- Dates use the local year boundary, omit the current year and show other years. Summaries retain
  singular counts and omission notices, and use one timestamp per block.
- Narrow, normal and tall terminal captures retain all matching scan IDs through full views.
  Fixture checks independently establish completed/incomplete records and ordering; populated
  saved-result review preserves the seven candidates independently produced by discovery.

Initial CLI/date/matching regressions failed before implementation. Controlled faults ignoring
exclusions, omitting noncurrent years, and changing Enter from fresh to saved review each failed
the intended tests. All faults were restored and the 26-test file passed. Transcript review checked
matching-only picker groups, compact counts, menu choices and return behavior. No live account
access was needed; existing sending-identity and label-resolution request shapes are unchanged.

Verification passed 3,750 full-suite tests, lint/format/documentation checks and 30 installed-CLI
checks with clean archive/install validation. Final transcript review then removed a duplicate
cancellation message when leaving the matching-only picker. Its assertion failed before the fix;
all 49 scan-reuse/picker tests passed afterward, as did lint, formatting and documentation checks.
That last output-only correction was verified with focused checks, not another complete rebuild.

## Continue through unresolved collection names

`test_candidate_continue.py` exercises the actual name picker from Continue: combined proposals,
multiple unresolved proposals in displayed order, skipping resolved names, observed/typed/blank
choices, returning with and without prior edits, retrying only unresolved names, cancellation/EOF,
and automatic transition to shared information or the save coordinator. Direct-number editing
keeps its existing return-to-preview behavior. Source discovery observations remain unchanged.
Seven new interaction regressions failed against the prior warning-loop implementation, then
passed after the change. Existing shared-model tests now verify entry into name review before
loading model data, rather than the removed warning. Real CLI tests in `test_collection_saving.py`
verify that cancellation during names or final consent leaves both Google fixture writes and the
save-outcome journal empty.

Representative combined/return/shared transcripts were inspected. Final focused verification
passed 146 tests across candidate review, shared-information and collection saving/flow, plus lint,
formatting, local documentation links and whitespace checks. This is focused local evidence;
no full-suite/package rerun or live Google access was performed for this interaction change.

### Company-only collection and interactive model selection

- `test_candidate_company.py` covers organization-only proposals, validation before mutation,
  company changes/undo, identity isolation, scoped shared data, same-company augmentation, and
  model/name prompt cancellation. Its initial 11 cases failed before implementation and passed
  afterward; detached materialization and recipient-scope cases additionally protect shared state.
- `test_collection_saving.py` exercises company-only creation through CLI, strict fake HTTP and
  readback: interactive model choice, the existing `--shared-from` shortcut, replacement of a JSON
  source, phone exclusion by default, unchanged model data, and cancellation without journal/write.
  Existing fixture-contract tests independently validate the fake service boundary.

Local verification: `make check` passed 3,781 tests plus lint, formatting, and documentation links.
A final focused run passed 103 tests, including three additional cancellation/scope cases added
while the full suite ran. `make check-package` passed all 30 installed tests and clean archive/wheel
checks. No live Google writes were used for this change.

### Collection transcript-review findings

Five strengthened full-CLI assertions failed on the baseline for review-return wording, ambiguous
merge intent, merge block spacing/timestamps, and uncertain-save descriptions; all passed after the
fixes. Candidate group pagination failed at narrow and normal terminal sizes before explicit group
context was added; the tall-terminal case remained complete. Tests preserve every candidate address
exactly once across pages. `test_collection_review_paths.py` adds three fixture-driven cross-stage
cancellation/backtracking cases with model, journal, and write assertions. Existing transcript,
strict HTTP, and saved-scan fixture-contract tests remain the independent supporting checks.

The full local check passed 3,790 tests plus lint, formatting and documentation links.
A final transcript regeneration passed 143 focused tests. A subsequent save-preview alignment
check failed at all three terminal sizes before the correction; final focused verification covers
that correction separately from the full-suite result. All account writes were synthetic.

Before the December 4 sync, `make check` passed all 3,790 tests on the final code, including
the spacing and alignment corrections, plus lint, formatting and documentation links.
`make check-package` passed 30 installed CLI tests, archive inspection and clean wheel installation.
This supersedes the earlier focused-only qualification for those final presentation changes;
live account acceptance remains separate.

### Collection diagnostics and contact-read evidence

- `test_run_diagnostics.py` covers private contact-ID evidence, malformed batch responses,
  not-found and validation reasons, transport failures, and expected-absence handling.
- `test_collect_contact.py::test_collection_diagnostic_lifecycle` checks flushed request events,
  success/failure/interruption exit records, context cleanup, and unavailable log storage.
- `test_collection_saving.py::test_matching_read_failure_diagnostics` exercises a per-contact
  error inside an HTTP-success response through saved-scan matching; tracing remains opt-in,
  preserves the error, performs no writes, and excludes email values and sender aggregate metrics.

The missing flag and absent failure events were confirmed as regression failures before the fix.
These are offline tests; diagnosis of a particular live failure still requires its trace.

### Deleted verified collection results

`test_collection_saving.py` covers deletion after a successful save, cancellation of the new
proposal, recreation after consent, repeat no-ops, matching another existing contact, and changing
a deleted combined result into separate contacts. Historical outcome rows remain intact.
The deletion regressions failed against the old implementation before the fix.

An independent fixture check verifies explicit per-resource not-found and distinguishes it from
permission status. Transport and validation failures still stop without writes; pending, unverified
and reconciled missing targets retain their stricter handling. Existing edited-identity and partial
save tests preserve the useful behavior of remembered IDs. Live acceptance remains separate.

### Earlier company-contact review (superseded UI)

- `test_shared_information.py` verifies detached proposal-local copying, shared-default exclusion,
  and combine/undo/name-edit behavior. Disabling recipient exclusion caused the intended regression
  failure (an unwanted second organization); the correct behavior was restored and retested.
- `test_candidate_company.py` covers transactional return/cancel and selection from shared review.
- `test_collection_saving.py` exercises ID and partial-company lookup, ambiguous source selection,
  multiple company entries, default component/phone choices, cancellation, separate recipient
  scopes, and source preservation through actual CLI and fake Google writes.

These scenarios use the established fake HTTP and transcript fixtures; live acceptance remains
separate. The company-source chooser reuses existing API operations.

The company follow-up regressions first reproduced blank-input trapping and the missing
email-based suggestion picker against the unfixed implementation. They now cover combined
addresses, case-insensitive email matching, distinct sources with different offices, per-source
read deduplication, explicit entry selection, manual-search fallback, lookup misses (company,
email, phone and deleted ID), API-failure propagation, and unchanged proposal/history on back
or cancellation. Existing invalid-text and viewer-letter tests retain their validation assertions.

### Collection single-preview redesign

The new interaction contract replaces the historical assignment/undo UI assertions above while
retaining identity, data-preservation, write-journal and verification assertions. Tests exercise
the real CLI with strict fake Google requests and real temporary SQLite stores. The fixture's
create/get/targeted-patch contract remains independently tested.

`test_collection_redesign.py` first failed against the previous company/copy menus, then passed
with company-name-only selection. The local Back regression failed because only the first source
was loaded; after the fix it verifies both source choices, one destination prompt, and exact
recipient fields. Atomic copying is tested with a conflict on the second destination after the
first would gain data: an in-memory incremental-write fault caused the intended assertion failure;
the restored staged implementation passes with neither draft changed. No fault is retained.

Updated candidate, shared-information, and collection-saving tests cover local Back/blank/Cancel,
invalid input, reset consent, name edits preserving copied data, field removal, explicit phones,
role-field exclusion from interactive sources, source immutability, optional file/model shortcuts,
ambiguous targets, conflict choices, final Back, partial/uncertain outcomes, stale targets, and
noninteractive restrictions. Three terminal geometries exercise wrapped fields and destination
lists. Current transcript findings are recorded in the [usability review](usability-review.md).
Live acceptance of the redesigned controls is still pending.

The copied-field conflict Back test also failed before its fix (the field-selection answer was
left unused). It now verifies the field prompt returns, no draft changes occur, and leaving that
prompt returns to the source step. This is distinct from Back during saved-contact conflict review,
which returns to the main draft.

Transcript inspection exposed the shared test terminal helper resetting geometry to 90×24.
Explicit size assertions failed for the intended 38×12 and 140×65 cases. The copying helper now
sets dimensions after terminal setup; final checks assert the effective size, bounded wrapped
page lines, no pager on the tall fitting lists, and exact selected fields on only the chosen drafts.

### Saved-source search navigation

The search Back/retry scenarios in `test_collection_saving.py` cover company-name and optional-copy
lookups through the real CLI and strict fake API. They exercise pages/full results, invalid single
selections, `b` and Enter returning to search, a subsequent ID lookup, preserved combined drafts,
and no writes or outcome records. They failed before the change. An isolated in-memory fault that
turned Back into cancellation also failed with unconsumed retry answers; no fault was retained.
`test_candidate_company.py` verifies q/EOF still cancel rather than restarting search. Focused
collection, copying, navigation, and shared-selection checks passed (158 tests), and the resulting
Back/retry transcripts were reviewed. Generic single-contact selectors are unchanged.

### Command discovery and sender-collection transcripts

`test_collect_email_transcripts.py` uses `usability-collect-email.json` for parser/help discovery
and complete sender-collection interactions. It is included in `make review-transcripts` alongside
the established editing catalog. Assertions cover no account access for help/errors, exact selected
addresses and unrelated-field preservation, rerun no-ops, cancellation/EOF, interrupted header reads,
explicit apply, redirected preview, rejection and unverified readback. An independent fake-transport
contract distinguishes rejected writes from saved data whose verification read fails.

Eight initial regression scenarios failed before the help/error guidance, plain-search note, and
empty-list fixes. Two follow-up regressions covered the root command description and malformed-only
summary. Existing no-op expectations were updated to the same contract; warning-only scans still
report malformed-message evidence. Narrow/normal/tall scenarios use explicit intentional paths:
pages only where the rendered list requires them, full views otherwise. Review findings and limits
are recorded in the [usability review](usability-review.md#command-discovery-and-collect-email-review).
