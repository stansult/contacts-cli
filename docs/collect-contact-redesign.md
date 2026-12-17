# Collect-contact interaction redesign

Status: implemented locally; redesigned live acceptance remains pending. The
[command reference](command-reference.md#collect-contact-discovery) documents current behavior.
This contract preserves the agreed scope and navigation rules.

## Goal

Make the common task understandable without knowing the implementation. A user should be able to
collect people as separate contacts or combine selected addresses into one company contact,
optionally add information, and see exactly what will be created or updated before saving.

The existing flow exposes separate candidate, proposal, name, company-source, model-field,
company-component, phone, shared-recipient, matching, and confirmation loops. Several actions
reset other choices. Adding clearer labels alone will not solve this.

## Three stages

### 1. Choose email addresses

Keep Gmail search/label discovery, exclusions, scan reuse, interruption and resume. Keep matching
and other-address groups when the query supports them. Describe these as email addresses or
participants, not as proof of company membership.

Select addresses with the existing numbers/ranges/all controls. The next screen shows separate
contacts by default, explicitly labeled as such. Do not add a mandatory layout question.

Offer one clear action: Combine all selected addresses into one contact. For this first redesign,
do not offer arbitrary subsets, several combined groups, or a combination-history undo stack.
Users needing different groups can run the command separately with different selections.
This action combines new drafts; it never merges existing Google contacts together.

A combined contact can use a person name, company name, or neither. Combining different people
must not silently choose one person's name. Show that a name/company choice is needed; Continue
opens the relevant editor rather than repeating an error.

### 2. Review contacts in one place

Use one draft representation and one review screen as the home for all edits. Do not describe
these as models, shared entries, or recipient assignments in normal UI text.

For a single contact, show its name/company and selected addresses directly, with actions for:

- Edit name or company.
- Copy additional information from a saved contact.
- Continue with this contact, or continue with one combined contact and offer Undo combination.
- Back to address selection, or Cancel.

For multiple contacts, show a compact contact list. A contact number opens the same editor used
for one contact. Lead with Continue with N separate contacts and Combine into one contact.
Offer optional copying below these choices. Avoid a separate shared-information review screen.

The editor shows all draft content once, supports clearing a name/company and removing copied
information, and returns to the same review screen. Editing a name must not silently remove
company/address/website information. Choosing company-only identity explicitly clears the personal
name, and says so. A person may still have a company without losing their personal name.

Company selection means selecting a company name, not a source for unrelated fields:

- Offer distinct company names found on saved contacts matching any selected email address.
- Identical company names appear once, even when found on several people. Keep the deterministic
  displayed spelling, with normalized case/spacing used only for deduplication.
- Also allow typing a company or searching other saved contacts for a company name.
- Selecting a name applies it to the local draft and returns to review. It does not copy job titles,
  custom fields, phones, or websites. There is no extra confirmation to set a draft field.
- If no company names are found, allow typing/searching without suggesting a company from a domain.

Example after combining and choosing a company:

```text
Proposed contacts: 1
  1. Company: Example Company
     - alice@example.com
     - bob@example.com
     - casey@example.com
     - drew@example.com

  s       Continue with 1 combined contact
  u       Undo combination

  e       Edit name or company
  a       Copy information from a saved contact

  b       Back to address selection
  q       Cancel
```

The draft leaves creation or update open until matching. The company appears once.
Long contents use the existing compact/full/page viewer.

### Optional copying

Copying is deliberately separate from choosing a company name. It is an optional edit, not a stage
that Continue visits automatically.

1. For multiple drafts, choose destination contacts first; for one draft this is implicit.
2. Choose the source contact, with relevant email-matching contacts suggested and manual search
   available. The source is read only and is not thereby chosen as an update target.
3. Select information from one flat list. Phones are visible in that list and unselected by default;
   there is no second phone prompt. All means every displayed selectable entry, including phones.
4. Apply the selected information to those drafts and return to the main preview. No separate local
   acceptance prompt; the actual save still has final confirmation.

For company information, offer the company name and office/location as a plainly described entry.
Remove the interactive component-by-component company selector for now: copying someone's job
title, department, or other individual role details is deferred. Websites, addresses, notes,
custom fields and phones remain explicitly selectable; no field is silently copied merely because
its source was chosen. Display custom keys and values clearly, including IDs such as Pipeline ID.
Names, email addresses, photos and contact labels are not inherited from the source.

One copying action applies one selected set of information to one selected group of drafts.
Repeat the action to use another source or a different destination group. Remove the persistent
per-field recipient matrix and the separate local-versus-shared override semantics. Once copied,
fields belong to the drafts and can be removed there. Preserve omitted fields and ask about a
conflicting draft value rather than silently replacing it.

Keep --shared-from and --shared-file as shortcuts into this same draft workflow, not alternate
review modes. An explicitly supplied file remains intentional data and keeps existing validation;
it may contain supported role details that the simplified interactive copier does not offer.
In interactive use, allow destination selection for the supplied information. Preserve documented
noninteractive behavior and --apply restrictions; do not silently ignore or drop supplied flags.
If these shortcuts cannot use the same draft representation without a second assignment system,
resolve that implementation decision before coding rather than retaining the confusing old UI.

### 3. Check matches and confirm changes

Continue performs existing-contact matching and prepares the final save plan:

- No match: show Create contact.
- One unambiguous email match: show changes to that saved contact. Avoid an extra “merge?” prompt
  for conflict-free additions already shown in the final plan.
- Already complete: report no changes needed, with no empty confirmation.
- Ambiguous targets or name-only matches: ask which saved contact to update, create separately,
  skip, or go back. Do not silently pick a target.
- Conflicting values: review only the differences. Keep existing values by default; retain
  Replace/Keep both where supported. Reuse validation and merge computation, not every old prompt.

Compare incoming and existing details together. For one name match offer Update (`u`).
For multiple saved contacts, number the choices and show the match reasons.

The final screen lists Create and Update actions in draft order, with field changes and
new contact labels under the affected contact. Writes follow that order. Offer Save / Back to edit /
Cancel. This is the only ordinary save confirmation. Existing-contact decisions must identify
whether the user is updating an individual contact or creating a new combined company contact.
Combining four people cannot implicitly merge those four saved contacts.

Preserve source-etag checks, readback verification, partial-failure reporting, diagnostics,
existing-contact identity rules, deleted verified-result handling, and uncertain-write reconciliation.
An unknown prior write still requires review before a possible duplicate save. Those exceptional
prompts remain necessary even though ordinary navigation is simplified.

## Navigation contract

- Back returns one level and does not commit edits made in an unfinished child dialog.
- Blank typed input goes back; it never means clearing a field. Clearing is an explicit action.
- q cancels the command; before final saving this performs no writes.
- At edit/subselection prompts, Enter goes back unless an explicit harmless default is shown.
- At main review, Enter stays on the current step with concise guidance; it does not unexpectedly
  exit. At final approval, Enter returns to editing and never saves.
- Opening and leaving an editor without changes does not reprint a long list. Re-render relevant
  content after a real edit; invalid input re-prompts without duplicating the whole screen.
- Back from final review retains all draft edits. Fresh matching is required before saving again;
  previous target/conflict choices are reused only if their inputs and saved snapshots still match.
- Back to address selection keeps the previous selection. Accepting the same selection returns to
  the unchanged drafts. If changing selection or layout would discard edits, explain which edits
  and ask before rebuilding; cancelling that change keeps the existing drafts. No silent reset.
- Existing full/page view behavior and terminal-height handling remain shared.
- Resume still retains discovery and save evidence, not interactive drafts; say this once when
  relevant, not in every screen. Persisting review drafts is outside this redesign.

## Keep, simplify, defer

| Keep | Simplify or defer |
| --- | --- |
| Discovery, label/query grouping, exclusions, resume, scan management | Do not redesign discovery while replacing review |
| Separate people or one combined contact | Defer multiple independently combined groups and combination undo history |
| Name/company choice, including blank and multiple observed names | One editor; choosing company does not launch copying |
| Optional copying and destination subsets | One selected bundle per action; remove per-field recipient matrix |
| Websites, addresses, notes, custom fields, explicit phones | One field list; defer interactive job-title/department/component selection |
| Shared-file/from shortcuts, email/contact labels, diagnostics | Feed the same draft model; no second shared-review flow |
| Existing matching, conflicts, final consent and verified saves | Remove repeated conflict-free merge approvals and redundant previews |
| Incomplete discovery and uncertain-save protection | Retain exceptional prompts only when those conditions apply |

## Implementation sequence

1. Specify the screens and transitions with short synthetic walkthroughs before implementation.
   Use the real Eggs Unlimited interaction shape, but synthetic identities in committed tests.
   Check separate contacts, combined company, optional copying and ambiguous existing matches.
2. Replace the review controller with one draft model and explicit navigation results. Company
   selection, typing, copying and CLI-supplied fields edit the same drafts. Adapt existing planners
   and writers; retire the obsolete assignment and combination menus rather than hiding them.
3. Connect matching to the final changes screen, suppress redundant conflict-free approvals,
   and retain existing conflict/verification protections. Scope new prompt wording to collection
   so add-contact and generic field-editing callers do not change accidentally.
4. Run focused regression and transcript reviews, update help and current product docs, then do
   the representative live retest. Complete full relevant suites and package checks before push.

Deliver this as one coherent usable milestone. Do not ship an intermediate UI with “saving coming
soon” or one that mixes the old and new review flows. Existing uncommitted work must be accounted
for explicitly; do not discard diagnostics or deleted-result fixes while replacing recent UI work.

## Acceptance and verification

Usability acceptance:

- Separate contacts with usable names need address selection, Continue, and final Save; no copying
  or name menus appear unless needed.
- Combining, choosing a company, and continuing does not open a component, phone, or model picker.
- Every ordinary edit lands at the same preview; every screen explains what its numbers select.
- Choosing a company never selects a personal job title or Pipeline ID.
- Optional copying asks for destinations at most once per bundle and presents one field list.
- A user can correct a wrong menu choice without restarting or losing unrelated edits.
- Final output clearly distinguishes draft edits, planned creates/updates, and verified saves.

Representative automated and transcript scenarios:

1. Separate new contacts; single participant; already-complete saved contacts.
2. Combine all, use a deduplicated company suggestion, or type a company; leave name blank.
3. Wrong name/company action, Enter/Back, invalid input, cancellation at each depth.
4. Same company on multiple source contacts; different companies; missing and ambiguous sources.
5. Copy one source to all or a subset; explicit phones/custom fields; remove copied fields; repeat
   copying with a different source; role fields absent from the interactive picker.
6. Shared-file/from shortcuts and labels through the same drafts; noninteractive restrictions.
7. One existing match, several matches for a combined draft, name-only matches, conflicting values,
   create-separately choice, skip, return from final preview and edit.
8. Incomplete scans, omitted messages, deleted prior result, pending/unverified prior write,
   stale contact, authorization failure, and partial-save outcomes.
9. Compact/full/page output at small, typical and tall terminal sizes, including wrapped values.

Before fixes, prove focused regressions can detect the navigation/copying problems. Independently
validate supporting fixtures. Reuse invariant/outcome tests rather than retaining assertions for
obsolete prompts. Review transcripts for comprehension, not merely correctness; avoid exhaustive
option permutations or brittle full-output snapshots. Use the repository's
[testing guide](testing.md) and [transcript-review process](usability-review.md).
