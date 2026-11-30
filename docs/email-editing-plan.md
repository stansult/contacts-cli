# Email editing design rationale

The [command reference](command-reference.md#add-email-and-remove-email) defines current usage,
matching, conflict choices, and output. This document records why the editing model works that way.

## Normalize before resolving conflicts

Inline and file addition normalizes addresses and labels, suppresses labels duplicating the
address or contact identity, and deduplicates the resulting entries before comparing them
with stored data.
A bare address and the same address with a suppressed label therefore express the same request:
an email without a label. Conflicting resulting labels in the input are rejected rather than
resolved through prompts, so the meaning of a file does not depend on interactive choices.

Address parsing and file handling are shared with sender exclusions. Email removal matches only
the address; labels in a removal list do not identify individual stored entries.

## Preserve or explicitly consolidate

A stored address can appear more than once. Keep preserves the entire matching group; Replace
consolidates it into one entry with the requested label or no label. This gives duplicate entries
a defined outcome without silently discarding them. When present, the primary matching entry
survives; otherwise the first match survives. Primary status comes from Google metadata, not
array position. The survivor retains its address spelling and applicable metadata.

Removal offers all matching entries for selection; choosing one duplicate preserves the others.
`all` and `--apply` remove every matching entry. It is not an undo of an earlier addition;
[issue #5](https://github.com/stansult/contacts-cli/issues/5) tracks a separate command-history/undo proposal.

## Separate conflict decisions from write approval

Replace/Keep choices determine the plan; the final confirmation approves the resulting changes.
The `a` conflict choice applies to current and remaining stored-entry conflicts, not unrelated
new addresses. The `all` selection choice selects all proposed changes.
`--apply` alone preserves conflicts; `--replace-existing` explicitly authorizes replacement and
duplicate consolidation. This keeps scripted operations predictable without new prompt policies.

## Share display and naming conventions

Email lists use the shared numbered renderer. Editing displays existing entries only when needed
for a conflict decision; `list-email` provides the complete list. Additions and updates share
continuous numbering; removals number individual stored entries.
Not-found informational rows use dashes after proposed changes. Kept entries
appear in an unnumbered Unchanged list. Conflict review shows one existing email inline or
multiple entries as dash rows, because its options act on the whole group rather than row numbers.
Help and examples use singular commands in list, add, remove order; plural forms are accepted
silently for convenience.


## Webpage input carries no label-change intent

URL extraction supplies addresses without labels. It skips existing addresses, preserving their
labels and duplicate entries, instead of treating missing page context as a request to remove labels.
New addresses are reviewed through reusable numbered selection before final confirmation. Label
inference is deferred until representative pages establish useful behavior.

## Select approved address changes

For a single resolved contact, conflict decisions establish eligible changes before selection.
Batch addition instead shows all proposals first, then reviews only selected conflicts; returning
to selection discards that round’s conflict decisions. Each selected update includes
its complete duplicate consolidation; removal selects individual snapshot occurrences.
Rebuild the selected result from the original contact and selected approved inputs, preserving
unselected entries. A single-contact selection reuses its conflict decisions; batch selections
start a fresh review. Validate the selected contact size
and retain the existing fresh-read/etag checks before writing.

## Removal patterns

Expand `*` patterns once against the original contact snapshot, then deduplicate overlapping
matches without repeating any snapshot occurrence. Selection uses original entry indexes,
so even identical duplicates can be removed independently, and stored `*` characters stay literal.
Never expand again after selection or against a newer
contact. Existing concurrency checks still reject a changed contact before writing.

## Duplicate-only removal

Duplicate-only mode uses the same occurrence selection and save verification as ordinary removal.
Its candidate indexes exclude one survivor per normalized address: the first primary entry, or
the first stored occurrence if no primary is marked. Labels do not change duplicate identity.
Keep survivor indexes separate from removable indexes so identical dictionaries cannot cause
the retained occurrence to become selectable. Preview survivors as informational entries.


## Separate existing decisions from new additions

Use a noninteractive planning pass to collect actual existing-email decisions after normalization;
do not count raw inputs as conflicts. The interactive pass removes each reviewed address from
that set, so batch choices appear only when another decision remains. Both passes share the
same planner rules. Kept entries retain their stored data and appear as Unchanged, while new
additions continue to final selection/confirmation. A single new addition is named explicitly.

## Describe the effect of an update

Keep original matching entries and the replacement as structured update data. The preview and
single-update confirmation use that same data to describe label addition/removal/replacement or
duplicate consolidation. Do not serialize a dense before/after sentence and then parse it for
confirmation. Selection still rebuilds only approved changes against the original snapshot.

## Batch removal preserves occurrence identity

Contact lookup is shared with other batch commands, but email plans remain contact-local.
An address shared across contacts is not itself a duplicate. Keep selection tied to the original
contact and stored occurrence index, and reject a changed preview before writing. Re-expanding
patterns or reassigning duplicate positions after approval could remove an unapproved entry.
Use the same planner, subset builder, and full-list verifier for one contact and many contacts.
Batch result classification distinguishes a content mismatch from an uncertain write/readback,
so only independent contact-specific failures allow processing to continue.
