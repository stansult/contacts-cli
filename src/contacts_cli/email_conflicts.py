"""Shared email conflict decisions; batch scope is explicit and cancellable."""

import sys

from .contact_resolution import describe_contact
from .email_edit import make_edit_plan
from .output import email_rows, emit, emit_list, preview_block
from .timing import read_input


class EmailReviewCancelled(Exception):
    """Cancel the whole review before writing."""


def conflict_sizes(person, entries):
    sizes = []

    def collect(address, matches, label):
        sizes.append(len(matches))
        return False

    make_edit_plan(person, entries, resolve=collect)
    return sizes


class EmailConflictReview:
    def __init__(
        self,
        args,
        *,
        interactive,
        pending,
        batch=False,
        pending_duplicates=0,
        kind="email",
        render=None,
    ):
        self.kind = kind
        self.render = render or (lambda entry: email_rows([entry])[0][1])
        self.apply = args.apply
        self.replace_existing = getattr(args, "replace_existing", False)
        self.interactive = interactive
        self.pending = pending
        self.pending_duplicates = pending_duplicates
        self.batch = batch
        self.all_choice = None

    def resolve(self, address, matches, label, *, person=None):
        self.pending -= 1
        self.pending_duplicates -= int(len(matches) > 1)
        if self.replace_existing:
            return True
        if self.apply or not self.interactive:
            return False
        if self.all_choice is not None:
            return self.all_choice
        with preview_block():
            if self.batch:
                emit(f"Contact: {describe_contact(person)}")
            if len(matches) == 1:
                emit(f"Existing {self.kind}: {self.render(matches[0])}")
            else:
                emit_list(
                    f"Existing {self.kind}s",
                    [(i, self.render(entry)) for i, entry in enumerate(matches, 1)],
                    numbered=False,
                )
            if not label:
                emit("You supplied no label.", file=sys.stderr)
        if len(matches) > 1:
            replacement = (
                f"Combine {len(matches)} entries into one labeled {label!r}"
                if label
                else f"Combine {len(matches)} entries into one with no label"
            )
            keeping = f"Keep all {len(matches)} existing entries"
        else:
            old_label = matches[0].get("type", "")
            replacement = (
                f"Change the label to {label!r}" if label else f"Remove the {old_label!r} label"
            )
            keeping = (
                f"Keep the {old_label!r} label" if old_label else "Keep the entry without a label"
            )
        batch = self.pending > 0
        indent = "  "
        duplicates = len(matches) > 1 or self.pending_duplicates > 0
        all_action = "Use requested labels" + (" and combine duplicates" if duplicates else "")
        scope = " across selected contacts" if self.batch else ""
        while True:
            emit(
                f"\n{indent}r   {replacement}\n{indent}k   {keeping}",
                file=sys.stderr,
                primary=False,
                menu=True,
            )
            if batch:
                emit(
                    f"\n  a   {all_action} "
                    f"for this and remaining conflicts{scope}\n"
                    f"  s   Keep existing entries for this and remaining conflicts{scope}",
                    file=sys.stderr,
                    primary=False,
                    menu=True,
                )
            if self.batch:
                emit("\n  q   Cancel command", file=sys.stderr, primary=False, menu=True)
            emit(
                "\nChoose an option (Enter = keep existing entries): ",
                file=sys.stderr,
                end="",
                primary=False,
            )
            try:
                choice = read_input().strip().casefold()
            except EOFError:
                if self.batch:
                    raise EmailReviewCancelled() from None
                self.all_choice = False
                return False
            finally:
                emit("", file=sys.stderr, primary=False)
            if self.batch and choice == "q":
                raise EmailReviewCancelled()
            if choice in {"a", "s"}:
                self.all_choice = choice == "a"
                count = self.pending + 1
                noun = self.kind if count == 1 else self.kind + "s"
                if not (self.batch and self.all_choice):
                    emit(
                        f"Selected requested changes for {count} conflicting {noun}."
                        if self.all_choice
                        else f"Kept existing entries for {count} conflicting {noun}."
                    )
                return self.all_choice
            # Preserve previously accepted keys for interactive compatibility.
            if choice in {"", "k", "keep", "n", "no", "r", "replace", "y", "yes"}:
                return choice in {"r", "replace", "y", "yes"}
            emit(
                ("Choose r, k, a, s, or q." if batch else "Choose r, k, or q.")
                if self.batch
                else "Choose r, k, a, or s."
                if batch
                else "Choose r or k.",
                file=sys.stderr,
            )
