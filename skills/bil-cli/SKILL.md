---
name: bil-cli
description: Search, count, describe, access and cite datasets in the Brain Image Library (BIL), the BRAIN Initiative archive of brain microscopy and spatial transcriptomics data, by running the `bil` command. Use when the user asks about BIL data (bildids like ace-ban-win, DOIs 10.35077/...) and you can run shell commands. If you cannot run commands, use the bil-api-guide skill instead.
---

# Brain Image Library (BIL) from the command line

## Run the command

```
scripts/bil <command> [options]
```

`scripts/bil` is in this skill's folder. It runs an installed `bil` if there is one; otherwise it
installs the `bil-mcp` package from GitHub on first use (about 30 s, needs github.com and pypi.org).
Every command needs https://api.brainimagelibrary.org.

- Output: JSON on stdout.
- Errors: one line on stderr starting `error:`, exit code 1. Read it: it says what to change.
- A mistyped option is rejected with exit code 2. Check `scripts/bil <command> --help`.
- All commands and options: [references/commands.md](references/commands.md).

## Workflow: find → inspect → access → cite

1. **Find.** `scripts/bil search --filter species=mouse --filter technique=MERFISH`
   - Different keys are AND-ed; the same key twice is OR-ed (`--filter technique=MERFISH --filter technique=fMOST`).
   - Free text: `--text "visual cortex"` (every word must match; `--text-mode any` for any word).
   - Filter keys: `scripts/bil fields`, or [references/fields.md](references/fields.md).
2. **Read the reply.** `total`; `filters` (matches per filter, with a `query_url` the user can open);
   `breakdowns` (species, technique, consortium, contributor, specimen sex); `datasets` (20 newest);
   `notes`; `next_steps`; `result_id`.
3. **Go further only when the question needs it.**
   - Narrow: add a filter with a value from a breakdown.
   - Count by another field: `scripts/bil count technique --filter species=human`
   - All ids or more rows: `scripts/bil read-result <result_id> --part datasets --offset 20`
4. **Inspect.** `scripts/bil summaries --bildid ace-ban-win --bildid ace-can-ill`;
   one full record: `scripts/bil get --bildid ace-ban-win --section Specimen`.
   Same donor or tissue (BICAN): `scripts/bil related ace-ban-win`.
5. **Access.** `scripts/bil access ace-ban-win` (HTTPS URL, wget command, Bridges-2 path, license);
   `scripts/bil files ace-ban-win` lists one folder level. Never start a download unless the user asks:
   BIL datasets are often terabytes.
6. **Cite.** Give the dataset DOI from `summaries` or `access`; for a collection, `scripts/bil group-doi g.8`.

## How matching works (needed to read results correctly)

- **species** is matched by organism, not by spelling: `mouse`, `macaque` (the genus), `monkeys`,
  `NCBI:txid9606` all work. `species_report` says which BIL spellings were queried and which related
  names were left out (e.g. `spiny mouse`): tell the user. Spellings: [references/species.md](references/species.md).
- **sex** is matched exactly (`male` does not match `female`). A dataset matches if ANY of its specimens
  matches; `specimen_sex` on each row shows the mix (e.g. `male 8 / female 4`).
- **contributorname** is searched in both name orders (`Zeng, Hongkui` and `Hongkui Zeng`).
- **Everything else** is a case-insensitive substring: `consortium=BICAN` finds
  `Brain Initiative Cell Atlas Network (BICAN)`.
- **0 hits:** tell the user which filter emptied the search (see `notes`) and suggest real values from
  `scripts/bil count <field> ...`. Don't retry silently with guessed values.
- **More than 2000 matches:** the reply has counts only (`partial: true`). Ask the user whether to
  narrow the search or wait for `--fetch-all`.

## Translating `next_steps`

Replies are produced by the same code as the BIL MCP server, so `next_steps` and `notes` name MCP tools
and arguments. Run the matching command instead:

<!-- BEGIN GENERATED: tool-commands -->
| MCP tool name in `next_steps` | run instead |
|---|---|
| `search_datasets` | `bil search` |
| `get_dataset_summaries` | `bil summaries` |
| `get_dataset` | `bil get` |
| `count_by_field` | `bil count` |
| `find_related_datasets` | `bil related` |
| `get_access_info` | `bil access` |
| `list_dataset_files` | `bil files` |
| `get_group_doi` | `bil group-doi` |
| `read_result` | `bil read-result` |
| `list_fields` | `bil fields` |
| argument `fetch_all=true` | option `--fetch-all` |
| argument `filters={key: value}` | option `--filter key=value` |
<!-- END GENERATED: tool-commands -->

Each `scripts/bil` run is a new process, so nothing is cached between commands: where `next_steps` says
records are cached, a follow-up command queries BIL again (usually a few seconds). Saved results
(`result_id`) are files and stay readable for 7 days.

## Reporting to the user

- For every dataset: its bildid and `viewer_url`, so the user can check it.
- For every search: the `query_url` of each filter, so it can be reproduced.
- Say plainly what the metadata could not answer, and when a result is partial.
