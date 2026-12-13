# Generic field editing

[Command reference](command-reference.md#add-field-and-remove-field) ·
[Multiple-contact rules](batch-contacts.md) · [Contact JSON format](contact-input.md)

Use `add-field` and `remove-field` to edit existing contacts without importing a complete contact
record. These commands accept inline fields or one partial Google Person JSON object and apply
them to each resolved contact. They do not create contacts. Silent plural aliases `add-fields`
and `remove-fields` work.

## Supported fields

| JSON field | Displayed as | Addition and conflict behavior |
| --- | --- | --- |
| `names` | Name | One entry; review replacement of an existing name |
| `organizations` | Company | Match normalized company name; fill missing details or review differences |
| `addresses` | Address | Skip information already present; append other distinct entries |
| `urls` | Website | Match the exact URL; fill missing details or review label differences |
| `biographies` | Notes | One entry; review conflicting text or content type |
| `birthdays` | Birthday | One entry; fill missing date components when valid, or review replacement |
| `events` | Event | Skip information already present; append other distinct entries |
| `nicknames` | Nickname | Match the exact value; review differing type if supplied |
| `userDefined` | Custom field | Exact key/value pairs; skip existing pairs, append different pairs |
| `emailAddresses` | Email | Case-insensitive address identity; preserve omitted details and stored duplicates |
| `phoneNumbers` | Phone | Normalized complete number and extension; preserve formatting and duplicates |

Phone JSON edits supplement `add-phone`/`remove-phone`; use `format-phone` to standardize formatting.
Email JSON edits supplement `add-email`/`remove-email`; their partial-update rules differ as described below.
Custom fields support JSON edits as well as the specialized custom-field commands. Contact labels
remain separate label commands; photos are outside this feature's scope. Do not infer that every field the API exposes
is editable through these commands.

File errors distinguish missing/unreadable files, invalid UTF-8, and invalid JSON before
authorization. Syntax errors identify the path, line, and column; duplicate keys and nonstandard
constants identify the rejected content.

## Inline inputs and field discovery

Find the real field and property names without connecting to Google:

```sh
./contacts-cli list-fields
./contacts-cli list-fields organizations
```

The catalog shows each field, its Google name and any aliases. Narrow terminals stack
the information under each field. The full catalog appears when it fits. On shorter
screens, use `v` for all fields or `p` when multiple pages are available. Redirected
output always includes every field.

Use `list-fields company` or `list-fields organizations` for examples, alias mappings,
writable paths, types, addition requirements and removal matching rules.
It uses the bundled schema used to validate JSON files. Generated properties are excluded.
To inspect a contact's saved values instead, use `list-contact --all-fields` with a target.

Use `--field PATH VALUE [PROPERTY VALUE ...]` for **one entry**. Keep related properties
together and repeat `--field` to start another entry. For example, these commands propose
two company names on one contact and two jobs on another.

```sh
./contacts-cli add-field --contact Carta \
  --field company 'Carta, Inc.' \
  --field company 'eShares, Inc.'
./contacts-cli add-field --contact 'Jane Example' \
  --field company Example title Engineer department Cloud \
  --field company 'Another Company' title Advisor
./contacts-cli add-field --contact 'Jane Example' \
  --field street '123 Main St' city Boston state MA zip 02108 \
  --field email jane@example.com type work \
  --field phone '+1 202-555-0142' type mobile
```

The first path or alias determines the field. Later properties can be relative to that field,
fully qualified, or compatible aliases. All of these describe the same company entry.

```sh
--field company Example title Engineer
--field title Engineer company Example
--field organizations.name Example organizations.title Engineer
--field organizations '{"name":"Example","title":"Engineer"}'
```

Use `list-fields company` to see the organization reference. Aliases are case-sensitive and
apply only to inline edits and field discovery. Files and `--clear` use canonical field names.

| Alias | Path |
| --- | --- |
| `company`, `organization` | `organizations.name` |
| `title`, `department` | `organizations.title`, `organizations.department` |
| `street`, `city`, `state`, `zip`, `country` | `addresses.streetAddress`, `addresses.city`, `addresses.region`, `addresses.postalCode`, `addresses.country` |
| `email`, `phone` | `emailAddresses.value`, `phoneNumbers.value` |
| `website`, `url` | `urls.value` |
| `notes`, `note` | `biographies.value` |
| `nickname` | `nicknames.value` |
| `name` | `names.unstructuredName` |

Within an entry, exact property names take priority. In `--field title Advisor name Example`,
`name` means the company name. Starting a group with `name` supplies a personal name.
Start with an email or phone before using `type` since several fields have that property.
A title alone does not identify which saved company should receive it.

Nested paths stay relative to the field root. For example, use
`--field birthdays.date.month 2 date.day 3` or `--field birthdays.date '{"month":2,"day":3}'`.
A nested object may have sibling properties, as in `--field events.date '{"year":2020}' type work`.
A whole entry object takes its own `--field`. Duplicate or overlapping paths, unrelated properties,
array indexes and missing values are rejected before authorization. Singleton fields such as
`names` still accept only one supplied entry.

Text values stay literal, including `null`, numeric text, or JSON-looking Notes. Integers and
booleans use JSON syntax (`2020`, `true`, `false`); object paths require one nonempty JSON object.
Quote values containing spaces or shell characters. For text that looks like a command option,
use an object such as `--field biographies '{"value":"--apply"}'`. Generic phone/email values
do not interpret ` - label`. Supply `type` alongside the value in the same group. The same validation and conflict rules apply
as for files; inline syntax does not enable additional fields or generated properties.

For removal, properties within a group must all match (AND). Separate groups offer the union
of matching entries (OR).

```sh
# Only Engineer entries at Example
./contacts-cli remove-field --contact 'Jane Example' --field company Example title Engineer
# Any entry at Example, plus any Engineer entry at any company
./contacts-cli remove-field --contact 'Jane Example' --field company Example --field title Engineer
```

**Removal deletes the whole selected entry**, not just the named
property. Other properties on that entry are removed too. Partial selectors need not satisfy
addition requirements. Empty values and JSON null never clear fields.

Use either `--field` or `--file`, never both. `remove-field --clear FIELD` may accompany either
input form for different fields, but cannot overlap selectors for the same field. As with files,
previews, entry selection, conflict review, confirmation, and saved-result verification remain in place.

## Choose contacts

To inspect saved fields without an edit preview, use
`list-contact --search 'Jane Example' --all-fields`. It includes custom fields, websites, and
contact labels; identical stored entries are shown separately.

```sh
./contacts-cli add-field --contact 'Jane Example' --file additions.json
./contacts-cli add-field --contact c123 --contact c456 --file additions.json
./contacts-cli add-field --contact-file contacts.txt --file additions.json
./contacts-cli remove-field --company Example --file removals.json
```

Use repeated identifiers and/or one identifier file, or use search filters. Do not mix the two
modes. `--name`, `--email`, `--phone`, `--company`, `--filter-label`, and `--search` find contacts;
they do not supply replacement values. `--exact` affects contact lookup, not field selectors.
Unmatched contacts are skipped; ambiguous identifiers require selection. See the shared batch rules.

## Add information

`additions.json`:

```json
{
  "urls": [{"value": "https://example.com/jane", "type": "LinkedIn"}],
  "organizations": [{"name": "Example Company", "title": "Recruiter"}],
  "biographies": [{"value": "Met at the conference.", "contentType": "TEXT_PLAIN"}]
}
```

Unlike new-contact JSON, an edit does not require a name, email, phone, or company identity.
All supplied entries must otherwise meet the [contact input validation](contact-input.md#validation-rules).
Empty arrays, empty objects, blank text, generated properties, unsupported fields, duplicate JSON
keys, and nonstandard JSON constants are rejected before authorization. UTF-8 with or without a
BOM is accepted. A top-level array of different contact edits is not supported.

- Existing information is skipped; distinct entries are proposed as additions.
- Missing properties on a recognized existing entry can be filled. Omitted properties remain
  unchanged for multi-entry fields; an omitted label is not an instruction to remove it.
- Conflicts offer Keep, Replace, and Keep both where multiple entries are supported. If several
  saved entries match, Replace requires choosing one; it does not consolidate duplicates.
- Names, Notes, and birthdays cannot Keep both. Replace replaces that singleton entry, so omitted
  components can be removed. The resulting field is shown before final confirmation. Names use
  the existing import name-review rules, including the narrow matching-surname case.
- Address and event similarity is not guessed: entries that do not already contain the supplied
  information are appended. Adding a changed street address is not an implicit replacement.
- Company name matching ignores case and extra whitespace. Other supplied text remains significant.
  Custom-field key/value addition identity is exact and case-sensitive.
  URL standard type aliases and the generic nickname type follow existing import normalization.
  The [organization type limitation](contact-input.md#companies) still applies.

## Remove matching entries

`removals.json`:

```json
{
  "organizations": [{"name": "Example Company"}],
  "urls": [{"type": "work"}],
  "events": [{"date": {"year": 2020}}]
}
```

```sh
./contacts-cli remove-field --contact 'Jane Example' --file removals.json
```

Each object is a selector for **whole stored entries**. Removing a company entry also removes its
associated title, department, and other details. Removing an event removes that complete event,
not only the year supplied in its selector. Selectable previews show the stored entry.

- Properties within one selector use AND; separate selectors use OR.
- Nested selectors may be partial: a date containing only a year selects events with that year.
  Supplied dates still require valid component types and ranges; impossible month/day combinations
  are rejected. Creation-only required properties need not be present in a removal selector.
- A company `name` uses normalized comparison. Email address values and custom-field selectors
  ignore case; other properties use exact matching. A full-name selector can match Google's full-name representation or equivalent
  parsed components.
  Custom-field key/value selectors ignore case; case-different matches are marked in the preview.
- No wildcard or substring interpretation applies to field selectors. Contact lookup filters keep
  their normal search behavior.
- Overlapping selectors offer a stored occurrence only once. Identical stored duplicates remain
  separate selectable entries, so one can be removed while another is kept.
- No matches means no write. Removal does not require the remaining contact to meet new-contact
  identity requirements.

## Custom-field JSON

Addition requires both a nonblank string `key` and `value`:

```json
{"userDefined": [{"key": "Status", "value": "Active"}]}
```

Exact existing pairs are skipped, and identical incoming pairs are offered once. A different
value under the same key is a separate addition, not a replacement conflict. Case variants are
also separate additions. Similar saved pairs appear as unnumbered context and remain unchanged.
Existing duplicate occurrences are preserved; addition never consolidates them. All keys,
including `Created`, are ordinary user data in these edits. Text is preserved as supplied.

Removal selectors can contain `key`, `value`, or both:

```json
{"userDefined": [{"key": "Status", "value": "Active"}]}
```

Omit `value` to offer all values for that key, or omit `key` to offer that value under any key.
Supplied properties use case-insensitive AND matching; separate selectors use OR. There are no
wildcards. A stored entry appears once even if several selectors match it. Matches that differ
only by case are marked `(case differs)`; an exact match to any selector takes precedence.

Every stored occurrence has its own selection number, even when pairs are identical. This is the
generic removal contract; `remove-custom-field` continues to group identical pairs together.
`--clear userDefined` offers all custom fields and still allows partial selection. Do not combine
it with `userDefined` selectors in the same request. Blank text and empty arrays never mean clear.

Custom fields can be combined with other supported fields in the same file. Review and saving
still use one final confirmation and one guarded update per changed contact. Custom pair additions
do not introduce replacement prompts; conflicts in other fields retain their normal review.

## Phone JSON

```json
{"phoneNumbers": [{"value": "+1 202-555-0142 ext. 42", "type": "work"}]}
```

Additions require a phone `value`; `type` is optional. Identity ignores formatting and a leading
`+`, using Google's saved canonical number when available. Extensions are significant:
a base number, extension 42, and extension 43 are different entries. No country is guessed and
no suffix matching is used for edits. Ambiguous saved canonical aliases require a complete number.
`canonicalForm` and metadata are output-only and cannot be supplied in edit JSON.

An omitted label preserves the saved label. An already-satisfied request changes nothing,
including when duplicates exist. Missing labels can be filled; conflicting labels offer Keep,
Replace, or Keep both. Replace preserves the saved number's formatting and primary metadata;
when multiple entries match, choose one saved occurrence. Keep both adds the incoming entry
without consolidating saved duplicates. Supplied labels compare exactly, including case.
Use `add-phone` for explicit label removal and `format-phone` for formatting changes.

Removal selectors may contain `value`, `type`, or both. Supplied properties must all match;
selectors are alternatives. Values use normalized complete-number/extension identity, labels
match exactly, and wildcards are not supported here. Each stored occurrence has its own selection
number. `--clear phoneNumbers` also permits partial selection. Blank values do not mean clear.

Phone edits can share a file with all other supported fields, with one guarded update per contact.
Independent conflicts can be reviewed together; overlapping aliases remain individual so earlier
choices cannot silently change the target of a later decision. Cancellation saves nothing.

## Email JSON

Addition requires a valid `value`; `type` (the entry label) and `displayName` are optional:

```json
{"emailAddresses": [{"value": "jane@example.com", "type": "work"}]}
```

- Address identity ignores case, preserving saved spelling. Dots and plus tags remain significant.
- Omitted properties preserve saved data. A new address without `type` is unlabeled.
- Missing supplied details can be filled. Conflicting labels or display names offer Keep,
  Replace, or Keep both. Replace overlays supplied properties on one saved entry and preserves
  its other properties and primary metadata. Keep can still accept nonconflicting gap fills,
  which appear in the selected changes before final confirmation.
- An already-satisfied request makes no change, even when identical saved duplicates exist.
  Repeated equivalent incoming entries are offered once. Different requested labels remain
  distinct requests, not implicit deduplication instructions.
- Existing duplicate occurrences are never consolidated. If multiple entries match and none
  satisfies the request, Replace asks which one to update. Keep both explicitly adds another
  entry with the supplied properties; it does not copy omitted properties into that new entry.
- Labels and display names compare exactly, including case. Blank/null values remain invalid;
  omission never clears a label. For explicit email-label removal, use `add-email` and its review.

Removal accepts `value`, `type`, `displayName`, or a combination:

```json
{"emailAddresses": [{"value": "jane@example.com", "type": "work"}]}
```

Properties within one selector use AND; separate selectors use OR. Address values ignore case,
while labels and display names match exactly. Values must be complete valid email addresses;
use `remove-email` for wildcard patterns. Each stored occurrence remains separately selectable,
and overlapping selectors offer it once. `--clear emailAddresses` offers every entry and permits
partial selection; it cannot be combined with email selectors in the same request.

Email edits can share a JSON file with the other supported fields. Independent email conflicts
use grouped review; edits to the same address stay individual because earlier decisions can
change later matches. Noninteractive `--apply` accepts only conflict-free plans and never resolves
conflicts by guessing. All changes are reviewed before any write, with one guarded update per
contact and verification of occurrence counts and unrelated data.

## Clear a field explicitly

```sh
./contacts-cli remove-field --contact 'Jane Example' --clear biographies
./contacts-cli remove-field --company Example --clear urls --clear nicknames
```

`--clear` offers all entries in each named field for removal. Interactive selection can still
keep some entries. `--apply` approves all offered removals. Use the exact supported JSON field
names. You may combine a file and `--clear` for different fields, but not both for the same field.
`[]`, `{}`, `null`, and blank values never mean “clear”.

## Review and saving

Identical additions and selected updates share one detail block and list their affected contacts.
Different added values or labels, or different before/after update details, form separate groups.
This includes extra entries chosen with Keep both.

Page viewing packs consecutive change groups together when they fit, separated by a blank line.
Small groups stay together; larger groups repeat their heading and shared details when continued
on another page. Page sizing accounts for wrapped lines and leaves room for navigation. If all
groups fit on one page, only full viewing is offered.

1. Validate the whole edit file and target inputs before account access.
2. Resolve contacts and read their current fields.
3. Select entry edits by number or range. Numbers are unique across the batch; removal numbers
   identify stored occurrences. Information-only summaries are unnumbered.
4. Resolve selected addition conflicts. Decisions operate on the accumulated plan, so later
   supplied entries can require review against an earlier choice.
5. Review selected additions, replacements, and removals, then confirm once.
   Returning to selection discards the previous plan.

Previews say **Add** for new entries and show saved/incoming differences for conflicts. Selection
numbers identify individual entry requests, even when several belong to one contact. The final
preview lists only changes: additions and removals show their entry, while replacements show the
old and new values, including omitted singleton components that will be removed. Unchanged entries
are preserved but not repeated. Proposed counts refer to edit requests (including unresolved
conflicts), while selected counts refer to actual entry additions, updates, or removals, not field
categories. Two new websites count as two additions. Keep both counts as an addition; its decision
summary states that saved entries are kept and incoming entries will be added.

Across contacts, previews and selected changes group similar operations by field. Selected groups
follow proposal field/identity order, omitting unchanged or unselected changes; display ordering
does not reorder the actual edits. Shared details appear once above the affected contacts; different
values remain alongside each contact. For example, ten identical website label changes show the website and saved/incoming labels once.
Different websites can share the label-change heading while each row retains its own URL.
Different company titles remain visible per contact. Additions and removals use the same grouping;
identical stored occurrences still have separate selection numbers. A single contact retains its
contact-based view. When selecting all of one unchanged conflict group, review reuses the
preview above and shows the decision options without printing the same list again. Likewise,
a single proposed conflict leads directly to its decision menu, reusing the exact details already
shown. Multiple saved matches still require a separate saved-entry choice after Replace.
Subsets of larger proposals, mixed groups, and changed conflict snapshots show fresh review
details. Full/page viewing remains available for compact previews.
Label-only choices name the change (for example, “Change label from 'work' to 'home'”); different
labels retain per-contact details. Individual label review uses the same explicit label wording,
and its Enter default names the label that will be kept. A blank line separates details from
options. Selected label updates say `Label: work → home`.

Independent conflicts offer **Keep**, **Replace**, and **Keep both** (where supported) for all
listed entries, a number/range subset, or individual review. After a subset decision, remaining
entries stay grouped until you choose individual review or only one remains.
Individual review then starts immediately for that group, before the next group is shown.
For example, email group → individual emails → phone group → individual phones → combined
selected preview. Independent decisions remain bound to the exact saved entries reviewed.
Returning from a subset discards that pending subset choice; returning from final confirmation
starts review again.
Different saved or incoming values are shown explicitly before a shared decision. Independent
edits within one field can stay grouped: for example, adding a different URL does not force an
existing website label change into individual review. Independence uses exact URLs and nicknames,
and normalized company names, matching the normal field rules. Edits targeting the same identity,
multiple selected singleton edits, unknown identities, missing-property fills combined with
conflicts, and multiple saved matches remain individual. These ungrouped edits run after independent
groups, in original input order, so later edits see earlier decisions. Singleton fields never offer
Keep both.

Grouped ambiguous-match previews describe the matching labels or saved details without local entry
numbers. Only batch edit numbers are selectable at that stage. For multiple saved matches,
Replace then lists the stored entries with their own numbers, labels, and details. Phone choices
show stored formatting, extensions, labels, and primary markers, omitting generated canonical forms.
Choose one local saved-entry number; these are not batch-edit or contact numbers. Only that entry
changes, and the other stored entries remain intact. Enter has no default; ranges and out-of-range
numbers are rejected. `q` or end-of-input cancels the whole command before anything is saved.

Long previews show the first groups/entries with hidden counts. Full and paginated views retain
all groups, details, and original numbers. A blank line separates shared details from contact rows
in compact, full, and paginated views. Continuation markers belong to group headings, not stored
values or labels. Shared change context repeats on each page when space allows; on very small terminals it is split without dropping content. The page option appears only
when multiple pages are needed. After viewing, the selection or confirmation menu returns. Viewing
never approves a save. Individual conflict blocks have one timestamp, with one blank line between
reviews and the selected-changes preview.

Nothing is saved during review. Cancellation or end-of-input saves nothing. Long lists use the
shared full/page viewer. With noninteractive input and no `--apply`, the command only previews.
`--apply` selects every proposed edit and skips final confirmation, but still requires interactive
conflict decisions. An unresolved noninteractive conflict stops the whole command before writes.

Saving uses one update per changed contact, with only changed fields in the update mask. The
complete selected result for each changed field is sent, preserving its unselected entries.
A fresh read and source etag protect against stale previews. Response and independent readback
checks verify the selected result, surviving explicit primary choices, unrelated fields, and photo.
Known generated name/address representations and primary promotion after removal are allowed.

Contacts are processed sequentially. Contact-specific rejection, stale preview, or verified content
mismatch is reported and remaining contacts continue. Authorization, connection, unrecovered quota,
interruption, and uncertain writes/readbacks stop the batch. No uncertain write is replayed and
completed changes are not rolled back. Exit codes and concise summaries follow the shared batch rules.

## Scope and related work

This implements the first field group in [issue #6](https://github.com/stansult/contacts-cli/issues/6).
Custom-field, email, and phone JSON adapters are implemented.
Google Contacts CSV import is tracked separately in [issue #11](https://github.com/stansult/contacts-cli/issues/11). These edit files are
People JSON instructions, not Google Contacts CSV or vCard import/export files.
