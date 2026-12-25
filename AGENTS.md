<!-- ops-sync:begin — synced from portolan-sdi/portolan-ops. Edit there, not here. -->
# Portolan agent norms

All agents MUST read this document before starting work, with no exceptions, ever. (Claude Code does not read `AGENTS.md` but imports this file via a one-line `CLAUDE.md`.) Most of this content is synced downstream from `portolan-ops`. Put repo-specific instructions in `AGENTS.md`, never in `CLAUDE.md`, which the sync overwrites.

## Ground rules

Before you start work, read [norms/repos.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md). Also read each norm the task touches: [norms/ci.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/ci.md) for a workflow or CI change, [norms/prose.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/prose.md) for prose you publish, and [norms/docs.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/docs.md) for docs. The [policies](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/) cover contribution, conduct, AI use, and security. Read the policy a task touches. Report a vulnerability as [SECURITY.md](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/SECURITY.md) says.

The [portolan-spec](https://github.com/portolan-sdi/portolan-spec) repo is the absolute ground truth for the Portolan spec. All other tools are downstream of it.

Before documenting any command, flag, or API, verify that it exists.

Use conventional commits always.

All tickets and PRs MUST follow the [templates](https://github.com/portolan-sdi/portolan-ops/blob/main/templates/).

GitHub applies issue forms only in the web UI. With `gh issue create`, write each form field as a `### <field label>` heading, in the form's order. Include each field the selected form requires. When the form has a Priority field, give one of `P0` to `P3` from the [priority rubric](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md#priority). Pass the form's type label with `--label`, and pass the body with `--body-file`.

## Org-wide facts

The canonical homepage is <https://www.portolan-sdi.org/>.

Community discussion happens in the [Portolan Google Group](https://groups.google.com/g/portolan) and the [Portolan channel](https://cloudnativegeo.slack.com/archives/C0A1JBH9529) in Cloud-Native Geo Slack. Planning happens in [org-level GitHub projects](https://github.com/orgs/portolan-sdi/projects/1).

Files between `ops-sync` markers are synced from [portolan-ops](https://github.com/portolan-sdi/portolan-ops). They are overwritten on every sync run. To change one, edit it in portolan-ops.

One canonical home per fact. If a value like a color, URL, or policy line exists in portolan-ops, link to it rather than copying it.
<!-- ops-sync:end -->

# CEC North American Land Cover (NALCMS): git-backed Portolan mirror

The tools and the tracked metadata of a Portolan catalog of the CEC's North
American land cover maps (30 m: 2010, 2015, 2020; 250 m: 2005, 2010),
published to Source Cooperative at `s3://portolan-mirrors/cec-nalcms-land-cover`
and served at
<https://data.source.coop/portolan-mirrors/cec-nalcms-land-cover/catalog.json>.
Tracking issue: [portolan-data#200](https://github.com/portolan-sdi/portolan-data/issues/200).
Contact: nissim@radiant.earth.

The CEC publishes each edition only as a zip, and the one other copy (GEO
BON's COG of 2020) sends no CORS headers. This mirror hosts converted COGs,
so it holds data, not only metadata (about 20 GB).

### Edit the generator, not its output

`tools/build_catalog.py` writes every STAC object, README.md and AGENTS.md
under `catalog/`, the styles and the `items.parquet` files, from `state/`.
`tools/make_thumbnail.py` renders the thumbnails and `tools/icon.py` the icon.
Nothing under `catalog/` is hand-written: edit the generator, run it, and
commit its output. `tests/test_generated.py` fails when a rebuild would
change a tracked file.

### State

`state/<edition>.json` holds everything the build needs about an edition:
the CEC's zips (URL, size, Last-Modified, sha256), the COG (size, sha256,
md5, grid, WKT), the overview and web COG, the CEC's documents with their
digests, the metadata page's summary and credits, and the classes with
their legend colours, Spanish and French names and pixel counts.
`tools/convert.py` and `tools/make_overview.py` write it; never hand-edit it.

### Data files

The COGs, overviews, web COGs and the CEC's documents are git-ignored.
`tools/build_catalog.py --data work/data` hard-links them into each item
directory so that `tools/publish.py` uploads them. A tree without them (CI)
still publishes metadata: `publish.py` refuses only when a declared file is
neither local nor in the bucket at its declared size.

### Publishing

CI publishes: `.github/workflows/sync.yml` (weekly; converts and publishes
a new or revised edition) and `.github/workflows/publish.yml` (every push to
main, while that commit is the tip), both with the org's OIDC role. To
publish by hand from the VM, through the `source-coop-proxy` profile (never
export `source-coop creds` into the shell):

```bash
env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy --confirm
```

`publish.py` runs `tools/preflight.py` first, uploads only changed files
(data, leaf metadata, indexes, then the root catalog) and never deletes. This
repository does not use `portolan push`.

### Sync

`tools/sync.py --dry-run` prints which editions are due. When the sync issue
opens, read the failed run's log: a CEC 5xx is retried by the next run; a
pixel mismatch, a class count that differs from the CEC's attribute table, a
legend colour that changed outright, or a class name change stops the build
on purpose and needs a person.

### Validation

`CI_LIGHT=1 python3 tests/run_all.py` after a build (without CI_LIGHT the link
check needs every edition's data files locally). `tests/test_doc_queries.py`
runs the documented queries (published URLs, or `DOCS_BASE=catalog` for the
local item index). Do not run `portolan check` with the data scope: it reads
every COG (about 20 GB).
