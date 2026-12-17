# contacts-cli

A Python command-line tool for reviewing and updating Google Contacts in batches. Find contacts,
import or merge JSON records, collect email addresses from Gmail or webpages, and clean up fields
without opening each contact individually.

## When it is useful

The Google Contacts interface is convenient for browsing and editing individual cards. This tool
is useful when the work starts from a file, a Gmail search, or the same change across many contacts:

| Task | What contacts-cli provides |
| --- | --- |
| Collect an organization's sending addresses | Search a Gmail label or query, exclude unwanted senders, and add selected addresses to one contact |
| Discover people mentioned in Gmail | Discover unique From/To/Cc addresses with pause/resume; keep separate or combine, edit names/companies, optionally copy fields, then review and save |
| Import information from another tool | Validate Person JSON, compare possible matches, and review additions or conflicts before creating or merging |
| Update a set of contacts | Find them by name, email, phone, company, or label; select changes and confirm once |
| Clean up email and phone entries | Remove extra occurrences within each contact, retain primary entries, or standardize phone formatting |
| Apply information from a list | Read contact identifiers and email addresses from separate text files; add labels, emails, or custom fields |
| Edit other contact details in batches | Add or remove websites, companies, addresses, names, Notes, dates, and nicknames using inline fields or partial JSON |
| Copy a contact as a starting point | Duplicate editable fields and optionally replace the name, emails, or phones and omit the photo |

Changes are previewed before saving, and saved results are verified. Long lists offer full or
paginated views; numbered selection lets you act on a subset. The CLI works directly with your
Google account through Google's APIs. It requires your own OAuth client setup.

## Install and authorize

Requires macOS or Linux, Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/) ([install](https://docs.astral.sh/uv/getting-started/installation/) uv if you don't already have it).

From a checkout:

```sh
uv sync --locked
./contacts-cli --help
```

Follow [Google setup](docs/google-setup.md) to create the Desktop OAuth client file and save it as
`~/.config/contacts-cli/credentials.json`. Then authorize your account:

```sh
./contacts-cli authorize
```

Later commands reuse the saved authorization. Local file validation needs no Google setup.

## Find contacts

```sh
./contacts-cli list-contact --search 'Jane'
./contacts-cli list-contact --name Jane --company Example --filter-label Recruiter
./contacts-cli list-contact --phone '2025550142'
./contacts-cli list-contact --search 'Jane' --all-fields
./contacts-cli list-contact --contact c123456789 --all-fields
./contacts-cli list-contact --contact-file contacts.txt --all-fields
```

Names and companies match partially; phones match a suffix. Add `--exact` for complete matching.
Emails match completely, ignoring case. Filters combine with AND. Generic `--search` uses company
names for company-only contacts; `--company` also finds named people by employer.
See [matching rules](docs/command-reference.md#list-contact).

Use `--all-fields` to inspect websites, custom fields, addresses, Notes, dates, contact labels,
and other supported saved details. Empty fields and technical metadata are omitted; duplicate
entries stay visible. The default remains a compact identity, email, and phone listing.
Use repeatable `--contact` and/or `--contact-file` for complete identifiers instead of search
filters. Ambiguous identifiers offer a choice; overlapping inputs are listed once.

For commands acting on contacts, choose one of these input styles:

| Input | Example | Matching |
| --- | --- | --- |
| Identifier | `--contact 'Jane Doe'` | URL, ID, complete name/company-only name, email, or complete phone number |
| Identifier file | `--contact-file contacts.txt` | One identifier per line; can combine with repeated `--contact` |
| Search filters | `--company Example --filter-label Recruiter` | Partial/exact search as above; cannot combine with identifier inputs |

Email, phone, label, custom-field, and generic field-editing commands support multiple contacts. `duplicate` and
`collect-email` each take one `--contact`; ambiguous identifiers require a choice.
See [batch commands](docs/batch-contacts.md) for the complete list and shared rules.

## Add contacts

```sh
./contacts-cli add-contact --name 'Jane Doe' --email jane@example.com
./contacts-cli validate-contact --file contacts.json
./contacts-cli add-contact --file contacts.json --label Recruiter
```

A JSON file contains one Person object or an array, with names, emails, phones, companies,
addresses, notes, custom fields, and other supported details. Inline `--email` takes a bare address;
use JSON `type` for an email label. `--name` supplies a full name for Google to parse; explicit
`--first-name` and `--last-name` are also supported.

Possible duplicates are reviewed before saving. Skip an input, create separately, or merge into a
chosen match, keeping or replacing conflicting values—or keeping both where supported. Similar
changes can be reviewed together. A first name alone does not suggest a duplicate.

See the [JSON format](docs/contact-input.md) and [import guide](docs/importing-contacts.md).

## Discover Gmail participants

```sh
./contacts-cli collect-contact --search 'from:example.com OR to:example.com OR cc:example.com'
./contacts-cli collect-contact --label 'Work/Example'
./contacts-cli collect-contact --list-scans
./contacts-cli collect-contact --resume SCAN_ID
```

Reads From, To, and Cc, excludes your sending addresses, and saves discovery progress locally.
Press `s` to continue with separate contacts or `c` to combine selected addresses into one contact.
Review personal names or choose a company-only contact; optionally copy selected company,
address, and other information from a saved contact or JSON file. Company-name selection
does not copy unrelated fields. After checking for existing contacts, the CLI shows which
contacts it will create or update. Review the changes and confirm before saving.

Ctrl+C offers pause/resume or incomplete results. Scans with 500+ listed messages or an
undetermined size require workload confirmation. Saved scans retain discovery and save-outcome
evidence; interactive review choices last for the session.
See [discovery and saved scans](docs/command-reference.md#collect-contact-discovery).

## Collect addresses from Gmail or a webpage

```sh
./contacts-cli collect-email --contact 'Example Delivery' --label 'Shopping/Delivery'
./contacts-cli collect-email --contact 'Example Delivery' --search 'from:example.com'
./contacts-cli add-email --contact 'Example Delivery' --from-url 'https://example.com/contact'
```

Collect-email adds missing `From` addresses, excluding your Gmail sending identities and addresses
already on the contact. Review the list or exclude patterns such as `--exclude '*@unwanted.example'`.
Gmail labels may contain unrelated senders. Search mode can separate addresses matching full
`from:`/`to:` addresses or domains from other senders; label mode does not infer those criteria.

Webpage extraction reads static HTML and adds selected addresses without labels. It leaves
existing entries untouched. See [collect-email](docs/command-reference.md#collect-email-preview-and-apply)
and [webpage input](docs/command-reference.md#webpage-email-input) for limitations.

## Update and clean up contacts

All examples preview changes before asking to save. Replace the example names and values with
your own; selecting a company or label can target many contacts.

```sh
# Add a contact label to contacts already carrying another label
./contacts-cli add-label --filter-label Recruiter --label Follow-up

# Add a shared email or custom field to matching contacts
./contacts-cli add-email --company Example --add 'support@example.com - Support'
./contacts-cli add-custom-field --company Example --field Status Active

# Remove extra copies within each contact, not contacts that share an address or phone
./contacts-cli remove-email --company Example --duplicates
./contacts-cli remove-phone --company Example --duplicates

# Standardize known international phone numbers, preserving extensions and labels
./contacts-cli format-phone --contact-file contacts.txt
```

Email additions accept the keyboard-friendly `address@example.com - Label` format. Existing
labels and duplicate entries can be kept or replaced during review. Phone formatting leaves
numbers without a known country code unchanged. Removing duplicates offers individual surplus
entries; differing labels still count as duplicates, so review which entries are retained.

More commands and details:

| Task | Commands / guide |
| --- | --- |
| Move whole contacts to Trash, with browser recovery | [remove-contact](docs/command-reference.md#remove-contact) |
| Inspect fields | [list-email](docs/command-reference.md#list-email), [list-phone](docs/command-reference.md#list-phone-and-remove-phone), [list-label](docs/command-reference.md#list-label) |
| Add/remove emails, including quoted `*` removal patterns | [add-email / remove-email](docs/command-reference.md#add-email-and-remove-email) |
| Add/remove phone entries, clean up duplicates, or format numbers | [add-phone](docs/command-reference.md#adding-phones), [format-phone](docs/command-reference.md#format-phone), [remove-phone](docs/command-reference.md#list-phone-and-remove-phone) |
| Create labels, attach them, or remove them from contacts | [add-label](docs/command-reference.md#add-label), [remove-label](docs/command-reference.md#remove-label) |
| Add/remove custom key/value fields | [custom fields](docs/command-reference.md#add-custom-field-and-remove-custom-field) |
| Duplicate with optional field replacements and photo omission | [duplicate](docs/command-reference.md#duplicate-a-contact) |

`list-label` without contact inputs lists account labels with contact counts. `add-label` without
contact inputs creates account labels. `remove-label` detaches labels from contacts; it does not
delete account labels. Phone additions use the same `number - Label` syntax as email additions:

```sh
./contacts-cli add-phone --contact 'Jane Doe' --add '+1 202-555-0142 - work'
./contacts-cli remove-phone --contact 'Jane Doe' --remove '+12025550142'
```

Use `--add-file` or `--remove-file` for phone lists. Phone edits preserve stored formatting;
use `format-phone` separately to standardize it. Exact removal includes the extension; quoted
`*` patterns can select several numbers for review.

## Edit other contact fields

```sh
./contacts-cli list-fields company
./contacts-cli add-field --contact Carta --field company 'eShares, Inc.'
./contacts-cli add-field --contact 'Jane Doe' --field company Example title Advisor
./contacts-cli add-field --company Example --file additions.json
./contacts-cli remove-field --contact 'Jane Doe' --file removals.json
./contacts-cli remove-field --contact 'Jane Doe' --clear biographies
```

Group related properties in one `--field` and repeat it for another entry.
Use aliases, canonical paths, or partial Person JSON for names, companies, addresses, websites,
Notes, birthdays, events, nicknames, custom key/value fields, emails, and phones. Omitted email/phone labels preserve saved data;
phone edits retain saved formatting and distinguish extensions.
Review additions or conflicts, select individual removals, and confirm once.
See [generic field editing](docs/field-editing.md) for file examples and clearing rules.

## Review and saving

- Choose `all` or numbers/ranges such as `1,3-5` where selection is offered. Long lists provide
  `v` for the full list and `p` for pages. Viewing never approves a change.
- Final confirmation saves the selected changes. Returning to selection or cancelling saves
  nothing during review. Read-only commands never change contacts.
- `--apply` selects all eligible changes and skips final confirmation, but some decisions still
  require review. For email additions, it keeps conflicts unless `--replace-existing` is supplied.
  Redirected runs without `--apply` only preview.
- Contact updates check for concurrent edits and verify saved results. Batch failures can leave
  earlier changes saved; there is no automatic rollback or undo. Read the outcome before retrying.

People API pacing is shared across consecutive and simultaneous runs on one computer, using a
small local request-budget file. Google rate-limit retries remain available.
See [request pacing](docs/command-reference.md#google-contacts-request-pacing).

Use `./contacts-cli --help` to browse commands by task and `./contacts-cli COMMAND --help`
for options. See the
[command reference](docs/command-reference.md) for matching, selection, conflicts, and exit codes.

## Testing

Tests use **pytest** with synthetic Google API responses, covering previews, selected changes,
verification, and failure handling. Automated Google-facing tests use no real accounts or credentials.
**pytest-socket** blocks network access by default; **Ruff** checks Python style and formatting.
Packaging checks also build and test a clean installation. GitHub Actions runs full checks on
Linux/Python 3.11 and macOS/Python 3.13; ordinary documentation changes use lightweight checks.

Start with the [testing overview](tests/README.md) for the suite's structure and tools.
See the [testing guide](docs/testing.md) for commands and contributor procedures, or
[regression evidence](docs/regression-coverage.md) for specific tested behavior and limitations.

## More information

- [Command reference](docs/command-reference.md): detailed behavior and command options.
- [Contact input](docs/contact-input.md) and [importing contacts](docs/importing-contacts.md): JSON, duplicates, merging, and partial failures.
- [Batch rules](docs/batch-contacts.md): identifier files, search filters, selection, and outcomes.
- [Google setup](docs/google-setup.md): credentials, permissions, and authorization troubleshooting.
- [Diagnostic logs](docs/error-logs.md): API errors, email-verification failures, and collect-email traces.
- [Local metrics](docs/metrics.md): collect-email timing and API counts; `make metrics` summarizes runs.
- [Contributing](CONTRIBUTING.md): development workflow and checks.
