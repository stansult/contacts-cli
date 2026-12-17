"""Interactive, provisional contact review. No API client or persistence is accepted."""

import shutil

from .candidate_review import candidate_groups, name_alternatives
from .list_view import DetailRow, GroupHeading, list_pages, numbered_lines, wrap_lines
from .output import emit, emit_list
from .timing import read_input


class CancelReview(Exception):
    pass


def answer(prompt):
    emit(prompt, end="", primary=False)
    try:
        value = read_input().strip()
    except EOFError:
        raise CancelReview from None
    if value.casefold() == "q":
        raise CancelReview
    return value


def candidate_row(item):
    names = name_alternatives([item])
    title = f"{names[0]} — {item['email']}" if len(names) == 1 else item["email"]
    if len(names) > 1:
        return DetailRow(title, [f"\t{len(names)} observed names"])
    return title


def show_candidates(candidates, settings):
    groups = candidate_groups(candidates, settings)
    rows = []
    for heading, items in groups:
        if len(groups) > 1:
            rows.append(
                (
                    "",
                    GroupHeading(
                        f"{heading}: {len(items)} {'candidate' if len(items) == 1 else 'candidates'}"
                    ),
                )
            )
        rows.extend((item["number"], candidate_row(item)) for item in items)
    count = len(candidates)
    title = "1 email address found" if count == 1 else f"{count} email addresses found"
    if len(groups) == 1 and groups[0][0] != "Discovered candidates":
        title = f"{groups[0][0]}: {count}"
    size = shutil.get_terminal_size(fallback=(80, 24))
    overflow = (
        len(list_pages([(title, rows, None)], max(20, size.columns - 1), max(1, size.lines - 5)))
        > 1
    )
    summary = None
    if overflow:
        for limit in (2, 1):
            summary = []
            for heading, items in groups:
                if len(groups) > 1:
                    summary.append(
                        (
                            "",
                            f"{heading}: {len(items)} {'candidate' if len(items) == 1 else 'candidates'}",
                        )
                    )
                summary.extend((item["number"], candidate_row(item)) for item in items[:limit])
                remaining = max(0, len(items) - limit)
                if remaining:
                    summary.append(
                        (
                            "",
                            f"  … {remaining} more {'candidate' if remaining == 1 else 'candidates'}",
                        )
                    )
            if (
                len(wrap_lines(numbered_lines(summary), max(20, size.columns - 1)))
                <= size.lines - 10
            ):
                break
    emit_list(
        title,
        rows,
        show_count=False,
        unit=("candidate", "candidates"),
        summary_rows=summary,
        auto_compact=False,
    )


def review_candidates(*args, **kwargs):
    from .collection_flow import review_candidates as review

    return review(*args, **kwargs)
