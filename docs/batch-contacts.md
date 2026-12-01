# Shared rules for multiple-contact commands

[Back to command reference](command-reference.md).

These commands share multiple-contact input and review rules:

- Remove whole contacts: `remove-contact`.
- Read contacts and fields: `list-contact`, `list-email`, `list-phone`, `list-label`.
- Edit emails: `add-email`, `remove-email`.
- Edit phones: `add-phone`, `remove-phone`, `format-phone`.
- Edit labels: `add-label`, `remove-label`.
- Edit custom fields: `add-custom-field`, `remove-custom-field`.
- Edit other supported fields: `add-field`, `remove-field` ([JSON editing rules](field-editing.md)).

Without contact identifiers or search filters, `add-label` creates account labels and `list-label` lists account
labels with contact counts.
Other commands remain single-contact commands unless their help explicitly says otherwise.

## Inputs and matching

- Accept repeated `--contact` and one optional `--contact-file`, together or separately.
- Process inline identifiers in their supplied order, then file entries in file order.
- Files are UTF-8 (a BOM is accepted), one identifier per line. Ignore blank lines and lines
  whose first non-whitespace character is `#`. This is not a contact JSON file.
- Validate all inputs before account access. Missing inputs, malformed identifiers, unreadable
  files, and invalid file encoding stop the command. Empty files add no identifiers; another
  valid inline identifier may still supply the targets.
- Deduplicate identical identifiers before lookup, then deduplicate resolved contact IDs.
  Each contact is processed once, even if several identifiers select it.
- Use complete-name/company-identity, complete-email, and complete-phone matching as described under
  [contact identifiers](command-reference.md#contact-identifiers). Do not guess countries.
- Read matching fields once when names, emails, or phones need resolution. ID-only inputs avoid
  that scan; each target is still read before its preview.

Progress distinguishes these stages: “Finding matching contacts” resolves search criteria or
identifiers, then “Reading current email addresses” (or phone numbers, contact labels, or custom
fields) prepares a field-specific batch preview. Commands reading a whole contact retain
“Reading contact.” These messages describe the purpose of each read, not its API field mask.

## Search instead of identifiers

The batch commands above also accept `--search`, `--name`, `--email`, `--phone`, `--company`,
`--filter-label`, and `--exact`. Use filters **instead of** `--contact`/`--contact-file`; mixing
these modes is an error before account access. `--exact` alone is not a search.

Matching follows [list-contact](command-reference.md#search-options): partial names and companies,
phone suffixes, complete emails, and complete existing label names. Filters combine with AND.
`--search` combines only with `--company` and `--filter-label`. It uses company identity when no
meaningful name exists or all names equal stored companies;
named employees require the explicit `--company` filter.
Each filter takes one value. No country is inferred; `--exact` requires complete names, companies,
and phone base numbers. Identifier mode retains its complete-name/phone matching.

`--filter-label` finds contacts already carrying a label. In `add-label`, `--label` specifies what
label to add; in `remove-label`, it specifies labels to detach. Filter spelling choices never
create a label; a missing filter label produces zero contacts. In redirected runs, case-only label matches require exact spelling even with `--apply`.

```sh
./contacts-cli add-label --filter-label Recruiter --label Follow-up
./contacts-cli format-phone --company Example
./contacts-cli list-email --name Jane --filter-label Recruiter
```

Search results are sorted by contact description and ID and receive stable contact numbers.
Multiple results are intentional targets, not ambiguous identifiers. There is no separate contact
selection prompt: read-only commands list every match; `add-label` selects contacts in its existing
preview; `format-phone` selects phone changes grouped by contact; `remove-label` selects individual
contact–label removals; `remove-email` and `remove-phone` select individual stored occurrences;
`remove-custom-field` selects exact key/value pairs within a contact;
`add-custom-field` selects individual contact–pair additions;
`add-email` selects individual contact–address additions or updates.
`--apply` processes all proposed
changes among the matches. Without it, noninteractive mutations only preview. Existing spelling
choices, final approval, concurrency protection, and verification still apply.

Zero matches finish successfully with no changes and never fall back to account-label mode.
`add-label` and `list-label` use account-only mode only when no identifiers or filters are supplied.
Search reads matching fields once across all pages, including memberships when filtering by label;
ID/URL searches avoid the account scan. Commands then read full target details as before. Read
failures stop before mutations. No new Google operation or authorization scope is required.

## Ambiguity and missing contacts

Multiple matches offer all or numbers/ranges. `s` skips only the current identifier; `q` or EOF
cancels the command before any writes. A skipped identifier does not exclude contacts selected
through another identifier. Noninteractive ambiguity stops before writes, even with `--apply`.

Report unmatched identifiers and explicitly missing IDs, then continue with resolved contacts.
Omit matching totals when identifiers map directly to distinct contacts, including straightforward
batches and direct IDs whose existence is checked next. For unmatched or ambiguous inputs, show
the selected contact count in plain language alongside the detailed unmatched/skip information.
When inputs overlap, explain that each contact will be processed once. Avoid zero-count bookkeeping.
If none remain, finish successfully without changes. Other read failures stop before any writes.
An identifier can match several contacts and several identifiers can match one. Any counts shown
must distinguish input identifiers from distinct contacts.

## Review

In mixed selection previews, number only eligible choices. Show informational rows (kept entries,
not-found inputs, and unchanged contacts) with dashes. Keep totals and full/page viewing, without
a nonselectable-number warning. Ordinary read-only lists retain their numbering.

Resolve all inputs and prepare previews before writing. Assign contact numbers when first
encountered and preserve them wherever selectable contact rows recur. Informational rows use
dashes instead of competing with selection numbers.

The command defines its selection unit: contacts for adding labels, contact–label pairs for
removing labels, stored email entries for removal, and phone entries for formatting. Generic field additions select
contact–input entries; generic removals select individual stored occurrences.
For commands selecting field changes, entry numbers must be unique across a batch. Prompts
identify what the numbers select; contact headings are not field-entry choices. Filtering leaves gaps instead of renumbering.

Offer one final confirmation for all selected changes. Selecting contacts during matching does
not approve changes. `--apply` selects all proposed changes and skips final confirmation, but
never resolves ambiguity automatically. Noninteractive runs without it only preview.

## Saving and outcomes

Process selected contacts sequentially, retaining each command's concurrency checks and response
and readback verification. Show contacts processed out of selected contacts.

| Result | Batch behavior |
| --- | --- |
| Explicit contact-specific rejection or stale preview | Report failure and continue |
| Saved content fails verification for one contact | Report unverified result and continue |
| Authorization, connection, unrecovered quota, or shared-resource failure | Stop |
| Write outcome unknown, or verification read cannot complete | Stop; do not replay the write |
| Interruption | Stop and report progress |

Completed changes remain saved; there is no batch rollback. A failure summary distinguishes
verified, failed-before-verification, unverified, and unattempted contacts. Report contacts needing
no changes and contacts omitted by selection separately. An interrupted contact whose write began
is unverified, not safely failed. Never automatically replay an uncertain write.

Deliberate skips and no-ops are successful. Any failed operation returns a nonzero exit status:
1 for failures, 3 if any write remains unverified, or 130 for interruption. Retry only explicit
transient rejections through the existing request policy, not uncertain writes.

## Shared labels and partial contact results

`add-label` creates and verifies all missing labels needed by selected contacts after final
approval, before applying any memberships. A shared-label failure stops and reports created
labels; all contacts remain unattempted. Labels already created remain saved.

Each contact can receive several labels. A later addition can fail after earlier additions were
verified. Report the verified labels, the failed or unverified label, and remaining unattempted
labels for that contact. Count a contact as verified only when all selected labels are satisfied.
A failed or unverified contact may therefore contain successful partial changes. The summary
separates saved additions from memberships already applied concurrently since preview.

A missing contact reported by the membership response is contact-specific; a rejected shared
label operation is not. A content mismatch after a successful verification read can continue;
a failed verification read leaves the write uncertain and stops.

## Read-only field listings

`list-email`, `list-phone`, and `list-label` share input validation, complete-identifier matching,
ambiguity selection, deduplication, and missing-contact skipping. `list-email` and `list-phone`
require identifiers or search filters. Supplying an empty `--contact-file` to `list-label` is an
input error, not a request to list account labels.

There is no change preview, final confirmation, or `--apply`. After resolving all identifiers,
read each distinct contact once. Multiple contacts appear in one combined list: each numbered
contact row contains its name and ID, followed by detail rows aligned with its name using each
view’s number width. Emails and labels have dash prefixes; phone numbers do not. Stored phone
formatting, extensions, labels, primary indicators, and duplicate markers are preserved.
Contact numbers retain their original matching numbers; fields are not numbered again and
later duplicate occurrences use `[duplicate]`. Empty statuses appear on the contact line:
“No email addresses”, “No phone numbers”, or “No labels”. These contact numbers
are informational, not selection choices. A single resolved contact retains its numbered field
list and precise duplicate references, including when that one contact has many entries.

Do not print a separate matching-contact list before these results. Identifier ambiguities still
require their resolution prompt. One progress stage reports contact reads; the complete combined
list follows. Long results use the [shared compact view](command-reference.md#long-lists): total,
first two contacts with field values, and one full/page viewing menu. No data is dropped from
expanded or redirected output. This display change does not eliminate the per-contact detail reads.

Empty single-contact lists still show zero entries or labels. For contact-specific `list-label`,
read the paginated label names once for display and reuse them across contacts (label filtering
separately resolves its label); do not show account-wide contact counts on these lists.

Explicitly missing contacts are skipped. Other read failures, including incomplete data, stop
the listing with exit status 1; interruption returns 130. Complete results collected before the
failure are still reported, and the command says the listing is incomplete. Multiple-contact runs
with skips or failures summarize listed, skipped, failed, and not-attempted contacts. Successful
complete listings omit this redundant summary; the results heading already gives the total.
An interrupted read counts as failed.
Unmatched identifiers remain in the separate input-resolution summary. A successfully displayed
empty list counts as a listed contact. No matching contacts is a successful empty result.

## Batch label removal

`remove-label` requires identifiers or filters and never deletes account labels. Read all target
previews before writing and reuse one label catalog for removal matching. Only active user labels
on those contacts are candidates. Expand case-insensitive names and `*` patterns once; overlapping
requests do not duplicate a membership. Later matching labels are not added to the plan.

Each numbered removal identifies a label and its contact; case-only matches are marked. Numbers
are unique across the batch and retained after subset selection. This allows different labels to
be removed from different contacts. Long previews use compact/full/page views. A single resolved
contact retains its existing label groups and selection. Contacts with no candidates are unchanged.

One final confirmation gives the selected membership and contact counts. Save sequentially using
the shared outcome rules above. Recheck identity and memberships for each operation, skip labels
already removed since preview, and verify other memberships remain. A refusal to remove a contact's
last group is contact-specific: stop that contact and continue with the next. Shared label failures
and uncertain writes stop the batch. Report earlier verified removals and unattempted labels when
a contact partly succeeds. Completion totals distinguish saved removals from already-removed ones.

## Batch email removal

When `--duplicates` finds no duplicates in any checked contact, print one summary with the
checked contact count and finish. Do not show a zero-removal preview, unchanged-contact list,
or viewing menu. This applies to interactive and redirected output, including `--apply`.

`remove-email` applies the same address/pattern inputs to each resolved contact, or uses
`--duplicates` independently within each contact. Sharing an address across contacts is not a
removal reason. Existing duplicate-survivor rules remain: first primary occurrence, otherwise
first stored occurrence. Labels do not distinguish duplicate addresses.

Read all contacts before writes and build plans using original stored occurrence indexes.
Selectable numbers are unique across the batch and retained after subset selection. Each row
identifies the entry and its contact; kept duplicates and unmatched requests are informational.
Long lists use compact/full/page views. One remaining contact uses the existing single-contact
layout. Validate the selected resulting email lists before final approval and saving.

Save each selected contact once through the existing email-only guarded update. Reject stale
previews rather than rebuilding them: duplicate positions may identify different entries after
an edit. Verify the full remaining email list, retained primary choices, and other contact fields.
Content mismatches are unverified contact-specific results; failed verification reads and uncertain
writes stop the batch. Shared failure and interruption rules apply. Completion counts verified
removals as stored entries, not distinct addresses, alongside contact outcomes and no-op/omitted
contacts. No-op contacts receive no write. Removing every email leaves the contact intact.

## Batch duplicate phone removal

`remove-phone --duplicates` accepts the same identifier/file and filter modes. Duplicate groups
are local to each contact: sharing a phone across contacts is not a removal reason. Reuse the
existing normalized-number and extension rules, without country guessing or reformatting values.
Keep the first primary occurrence in each group, otherwise its first stored occurrence.

Read all previews before writing. Select individual surplus occurrences using unique batch
numbers; kept entries are informational and cannot be selected. Preserve numbers through subset
review and compact/full/page views. Confirm the selected entry and contact counts once.
A single resolved contact retains its existing layout. `--apply` removes all proposed extras;
redirected runs without it only preview.

If every checked contact has no duplicates, print one count summary and finish without lists or
a viewing prompt. Otherwise report contacts needing no changes separately from those not selected.
Update each selected contact once, only changing `phoneNumbers`. Reject stale previews rather
than recalculating duplicates. Verify retained values, labels, primary choices, identity, and
unrelated fields. Follow the shared failure and uncertain-write rules above; count removals as
stored entries. This mode does not format numbers. Ordinary removal is described below.

## Batch custom-field removal

`remove-custom-field` accepts repeated identifiers, a contact file, or shared search filters.
Apply required `--key` and optional `--value` independently to each contact. Offer exact matches
first, then case-different matches, using the existing matching rules. Whitespace remains
significant. A matching pair on another contact is a separate choice.

Numbers are unique across both groups and all contacts. Each row identifies its contact;
identical key/value pairs within that contact share one number and show their entry count.
Selecting a pair removes all its identical occurrences. Totals and confirmation count stored
entries, not selectable pairs. Preserve original numbers for subsets; long lists offer full/page
views. A single resolved contact retains its current layout.

Read all previews and validate selected updates before saving. Confirm once; `--apply` selects
all matches but never resolves ambiguous identifiers automatically. Redirected runs otherwise
only preview. No candidates across the batch means one checked-contact count summary, with no
list or viewing menu. Do not show existing or remaining custom-field counts.

Save each selected contact once through the guarded `userDefined` update. Reject stale previews
rather than recalculating matches. Verify retained values, order, metadata, and unrelated fields.
Follow the shared contact-specific/uncertain-write failure rules; completed changes remain saved.
Report removed entry counts, contact outcomes, and contacts unchanged or not selected.

## Batch custom-field addition

`add-custom-field` accepts repeated identifiers, a contact file, or shared search filters.
Each supplied `--field KEY VALUE` is proposed for every resolved contact. Deduplicate identical
input pairs in their supplied order. Skip exact pairs already present without consolidating
stored duplicates; case variants and different values under the same key are separate additions.
No existing custom-field value is replaced.

Each selectable number identifies a contact and one new pair. Select all or numbers/ranges,
then confirm the entry and contact counts once. Preserve original numbers in subset previews,
and offer compact/full/page views for long lists. Similar existing pairs are informational,
use unnumbered dash rows, and remain unchanged. A single resolved contact retains
its existing layout. If every requested pair already exists on all checked contacts, print
one summary and finish without lists or a viewing menu.

Validate all inputs before account access and all projected updates before approval or writing.
Read every target preview first. Append only selected new pairs in input order, retaining the
existing entries' order and metadata. Save selected contacts in resolved order, once per contact.
`--apply` selects all additions but never resolves ambiguous identifiers; redirected runs otherwise
only preview. Do not show existing or remaining custom-field counts.

Addition and removal share target reads, guarded `userDefined` updates, verification, and batch
outcomes. Reject stale previews without rebuilding them. Follow the shared continuation and
uncertain-write rules. Report added entry counts, contact outcomes, and unchanged/unselected
contacts. Adding different data to different contacts requires separate inputs/commands; there
is no contact-specific field mapping file in this command.

## Batch email addition

`add-email` applies common inline/file addresses or one webpage’s addresses to each resolved
contact. Reuse the shared identifier/filter rules and email planner. Evaluate normalization,
redundant-label suppression, and conflicting incoming labels separately for every target;
finish this preflight before asking about stored-entry conflicts. No writes occur during review.
Show the complete proposal in contact order before asking any conflict questions. Describe
pending label differences and duplicate counts on their rows; explain Replace/Keep review once
below the proposal, only when unresolved conflicts exist. Select changes
first; only selected conflicts are reviewed. Then show addition/update counts for the resulting
plan and ask for final approval once. Returning to selection discards that round's conflict
decisions and reviews the new selection afresh. Keeping every selected conflict ends without
a save prompt or writes.

Stored-entry conflict prompts identify the contact. Replace/Keep apply to one contact/address;
all-remaining choices explicitly span only the selected conflicts across selected contacts. `q` or EOF cancels batch
review before writes. Existing single-contact conflict behavior is retained. `--replace-existing`
approves conflicts but not final saving; `--apply` alone preserves conflicts. Unlabeled existing
entries can gain labels without a conflict prompt. Equal entries need no change.

Use continuous change numbers across additions and updates, preserving them in subsets. Each
number identifies one change on one contact; duplicate consolidation is indivisible. Rebuild
selected plans only after resolving conflicts for the selected changes. Validate selected
subset sizes before confirmation and all selected bodies before any write. Preserve unchanged
entries, primary choices, spelling, and other metadata. Save contacts in resolved order.

Fetch webpage input once before Google access, and add only addresses missing from each contact.
Do not alter existing labels or consolidate existing duplicates for webpage input. All-no-op
batches produce a summary without a viewer. Partial batches summarize kept conflicts and unchanged
contacts; previews contain only eligible changes. One resolved contact uses the existing layout.

Addition and removal share target reads, guarded email updates, verification, and failure handling.
Conflict review uses an inline existing email or unnumbered rows, with consistent option
indentation. Apply-to-all wording reflects remaining selected conflicts; its acknowledgement is
combined with the selected-change summary rather than repeated on a separate line;
unselected duplicates do not affect that wording. Selected summaries omit zero counts and are
unnecessary for a single proposal without selection or conflict decisions.
Save once per selected contact. Email completion leads with verified additions, updates, or
removals and the number of affected contacts. Report failed, unverified, and not-attempted
contacts only when nonzero; unchanged and unselected contacts have separate plain-language lines.
If no changes could be verified, say so without implying that uncertain writes were rolled back.
Apply the shared continuation, interruption, and uncertain-write rules above.


## Batch phone addition and ordinary removal

`add-phone` and `remove-phone` accept the same repeated identifiers, identifier files, or search
filters. Common phone inputs apply independently to each resolved contact. `--phone` finds
contacts; `--add` / `--remove` choose phone entries. See the
[phone command reference](command-reference.md#adding-phones) for input and normalization rules.

Addition selects contact/number changes before reviewing selected conflicts, for both one and
many contacts. Keep/Replace and all-remaining choices reuse email conflict review. Returning to
selection resets those decisions. `--apply` keeps conflicts unless `--replace-existing` is
supplied. Consolidation is indivisible and retains the primary or first occurrence's spelling.
Saved national/canonical aliases are resolved per contact before review. Ambiguous mappings or
conflicting labels for the same saved identity stop before any writes. No country inference,
suffix matching, or automatic formatting is performed.

Ordinary removal expands exact numbers or star patterns against each saved preview once.
Select individual stored occurrences with globally unique numbers. Overlapping requests are
deduplicated; extensions remain part of exact identity. `--duplicates` remains an exclusive mode.
Read every target and validate data before review; validate all selected update bodies before
saving. Each selected contact gets one guarded phone-only update. Shared stale-preview,
contact-specific failure, uncertain-write, interruption, and verification rules apply.

Phone completion summaries use one timestamp, lead with verified changes, and omit zero-count
failure bookkeeping. Unchanged and unselected contacts are reported separately when nonzero.

## Whole-contact removal

`remove-contact` (alias `remove-contacts`) follows the same identifier/file/filter, ambiguity,
selection, and batch-outcome rules. Inputs are mandatory. Each number represents one whole
contact, not one field. Final confirmation explicitly names Google Contacts Trash.

Previews show identifying details, then each selected contact is read afresh before deletion.
A changed source, etag, or returned contact state refuses that deletion. Unlike field updates,
Google's delete endpoint has no etag precondition, so a final read/write race remains possible.
Explicit absence before deletion is a no-op. After deletion, independently verify absence of the
saved contact source; malformed responses and failed reads are not proof of removal.

Completion reports verified removals, already-absent and unselected contacts, and nonzero failure
counts. Uncertain writes stop the batch without replay. Recovery is through Google Contacts
Trash, not a CLI restore endpoint; see [removal and recovery](command-reference.md#remove-contact).

## Generic custom-field JSON

`add-field` and `remove-field` accept `userDefined` alongside other supported JSON fields.
Addition shares exact pair identity with `add-custom-field`; removal shares case-insensitive
key/value matching but selects individual stored occurrences, rather than grouping identical
pairs as `remove-custom-field` does. Case-different removal matches remain visible. Mixed-field
edits use one guarded update per changed contact. See [custom-field JSON](field-editing.md#custom-field-json).

## Generic email JSON

`add-field`/`remove-field` accept `emailAddresses` in mixed-field files. Generic additions preserve
omitted labels and existing duplicates; specialized `add-email` retains its explicit requested-label
and duplicate-combining review. Generic removals select individual occurrences, with case-insensitive
address values and exact other properties. See [email JSON](field-editing.md#email-json).

## Generic phone JSON

`add-field` and `remove-field` accept `phoneNumbers` alongside other supported fields in one
masked update per contact. Complete-number identities include extensions and saved canonical
aliases; no country or suffix is inferred. Preserve omitted labels, saved formatting, primary
metadata, and duplicate occurrences. Review independent conflicts together; overlapping aliases
remain individual. See [phone JSON](field-editing.md#phone-json).
