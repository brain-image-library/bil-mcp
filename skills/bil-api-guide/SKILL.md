---
name: bil-api-guide
description: How to find, describe, access and cite datasets in the Brain Image Library (BIL), the BRAIN Initiative archive of brain microscopy and spatial transcriptomics data, using only URLs of its public API. Use when the user asks about BIL data (bildids like ace-ban-win, DOIs 10.35077/...) and you cannot run commands or scripts, only fetch web pages, or only give the user links. If you can run commands, use the bil-cli skill instead.
---

# Brain Image Library (BIL) through its web API

BIL has a public JSON API that needs no account. Every request below is a plain GET, so any tool that
fetches a URL can use it. If you cannot fetch URLs at all, give the user the exact URLs to open; never
guess counts or ids.

Identifiers:
- **bildid**: three words, e.g. `ace-ban-win`. One dataset.
- **Dataset DOI**: `https://doi.org/10.35077/<suffix>`, e.g. `https://doi.org/10.35077/rut`.
- **Collection (group) DOI**: `g.<n>`, e.g. `g.8`.

## The requests

Base: `https://api.brainimagelibrary.org`

| Purpose | Request | Answer |
|---|---|---|
| Datasets where one field matches | `/query/<endpoint>?<variable>=<value>` | `{"success":"true","bildids":[...]}` |
| Free text | `/query/fulltext?text=<words>` | same |
| Full record of one dataset | `/retrieve?bildid=<id>` or `/retrieve?doi=<doi>` | `{"success":"true","retjson":[record]}` |
| A collection DOI | `/retrieve/groupdoi?bildid=g.8` | `{"success":"true","doc":{...}}` |
| Page for people (link to give the user) | `/web/view?bildid=<id>` | HTML |

`<endpoint>` and `<variable>` for every searchable field: [references/fields.md](references/fields.md)
(e.g. species is `/query/specimen?species=`, technique is `/query/dataset?technique=`).

## Rules of the API (checked against the live API, Dec 2026)

1. **One variable per request.** `?technique=MERFISH&generalmodality=spatial` is refused
   ("Multiple Variables, endpoint only accepts one variable"). For several conditions, send one request
   per condition and keep the bildids that appear in every answer (intersection).
2. **The value is a case-insensitive regular expression, found anywhere in the field**, so a plain word
   works as a substring: `consortium=BICAN` finds `Brain Initiative Cell Atlas Network (BICAN)`.
   Escape `. ( ) [ ] + * ? ^ $ |` with `\` when you mean them literally, and percent-encode the value
   in the URL. An invalid pattern returns HTTP 500.
3. **Substring matching is wrong for sex:** `sex=male` also matches `Female`. Anchor it: `sex=^male$`,
   sent as `sex=%5Emale%24`. (Dec 2026: `male` 11,569 datasets, `^male$` 7,325, `female` 4,281.)
   A dataset has a sex if ANY of its specimens has it, so one dataset can be in both answers.
4. **No hits is HTTP 404 with JSON** `{"success":"false","message":"GET failure, no entry found"}`.
   That is an empty result, not an error. A 404 with an HTML page means the endpoint does not exist.
5. `success` is the string `"true"` or `"false"`, not a boolean.
6. **Free text with several words is OR-ed** (`MERFISH xenium` finds datasets with either word).
   For AND, query each word and intersect.
7. **Values are not normalized.** One organism has several spellings (`mouse`, `mus musculus`, ...):
   query every spelling and take the union. The exact queries for each organism are in
   [references/species.md](references/species.md); they are anchored so `mouse` does not also return
   `spiny mouse`. Contributor names appear in both orders (`Zeng, Hongkui` and `Hongkui Zeng`):
   query both and take the union.

## The record

`/retrieve` returns one record with these sections: Submission, Contributors, Funders, Publication,
Instrument, Specimen, Dataset, Tags, Assets, Image. Most are lists (a dataset can have several
specimens or contributors). Where to find what people usually ask:

| Question | Field |
|---|---|
| Title, technique, modality | `Dataset[0].title`, `.technique`, `.generalmodality` |
| License | `Dataset[0].rightsidentifier` (or `.rights`) |
| DOI | `Dataset[0].doi`, else `Submission.doi`; both can be empty |
| Where the files are | `Dataset[0].bildirectory`, e.g. `/bil/data/cf/1c/cf1c1a431ef8d021` |
| Size, number of files | `Dataset[0].dataset_size`, `.number_of_files` |
| Organism, sex, age, genotype | `Specimen[].species`, `.sex`, `.age` + `.ageunit`, `.genotype` |
| BICAN donor / tissue / section ids | `Specimen[].linkage[].xid` with `.relationship` |
| People | `Contributors[].contributorname`, `.affiliation`, `.contributortype` |
| Consortium, project, ingest date | `Submission.consortium`, `.project`, `.bildate` |
| Voxel size, channels | `Image[].stepsizex` / `y` / `z` (microns), `.channels` |

## Recipes

**Find datasets (e.g. human MERFISH).** Query each organism spelling from species.md and take the union;
query `/query/dataset?technique=MERFISH`; intersect. Report the count and the URLs you used. Read a few
records with `/retrieve?bildid=` to describe them. Don't fetch hundreds of records one at a time: give the
count, offer to narrow, and say that breakdowns over many datasets need the bil-cli skill or the BIL MCP
server.

**Describe one dataset.** `/retrieve?bildid=<id>`; report from the table above, and flag empty fields.

**Get the files.** From `bildirectory` `/bil/data/<a>/<b>/<rest>` the download folder is
`https://download.brainimagelibrary.org/<a>/<b>/<rest>/`, and the whole dataset can be fetched with
`wget -r -np -nH --cut-dirs=3 <that URL>`. On the PSC Bridges-2 supercomputer the files are at the
`bildirectory` path itself. Globus is also available (https://www.brainimagelibrary.org/download.html).
Never start a download unless the user asks: datasets are often terabytes.

**Related datasets (same donor, tissue or section; mostly BICAN).** Take each `Specimen[].linkage[].xid`
(e.g. `DO-OHTO1697`) and query `/query/specimen/linkage?xid=<xid>`.

**Cite.** Use the dataset DOI. If it is empty, say the dataset has no DOI yet and give the bildid and the
viewer link instead. For a collection, `/retrieve/groupdoi?bildid=g.<n>` lists its creators and datasets.

## Reporting to the user

- For every dataset: its bildid and viewer link `https://api.brainimagelibrary.org/web/view?bildid=<id>`.
- For every search: the request URLs, so the user can repeat it.
- Say what you could not check (for example, records you did not read) and what the metadata does not say.
