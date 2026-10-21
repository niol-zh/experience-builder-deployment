# Workflow

## The release loop

```bash
python exb_deploy.py status                 # 1. where do both orgs stand
python exb_deploy.py sync-schema            # 2. schema drift report
python exb_deploy.py sync-schema --apply    #    additive changes only
python exb_deploy.py deploy-app --dry-run   # 3. validate, write nothing
python exb_deploy.py deploy-app             # 4. draft lands on prod
#                                             5. check it in the prod Builder
python exb_deploy.py deploy-app --publish   # 6. the app goes live
```

**Schema before app.** Experience Builder widget configs cache field lists, so production
needs the new fields before the new app config arrives. If nothing changed in the data model,
`sync-schema` prints `in sync` and you skip it — the two commands are independent, the order
is a recommendation, not a dependency.

One caveat on skipping: Experience Builder creates `exb_*` indexes on the underlying layers
by itself when a widget filters or aggregates on a field. "I only changed the app" can
therefore still mean the schema moved. `sync-schema` without `--apply` writes nothing and
takes seconds, so running it as a pre-check costs nothing.

`--map <path>` selects a different `deploy_map.json` for any command.

---

## status

Read-only. Signs in to both orgs and reports, per experience: title, item id, URL, the
`status:` typeKeyword, `exbVersion`, and whether the draft and the published version agree.

`DIVERGED` means the draft is newer than the published config — somebody has unpublished
changes in the Builder. A `deploy-app` will overwrite that draft.

Then it checks every `deploy_map.json` entry: unmapped ids, items missing in prod, and type
mismatches.

## init-map

Creates or extends `deploy_map.json`. See [SETUP.md](SETUP.md#creating-it).

## clone-once

The **first** transfer only. Refuses to run once `experience.prod` is set, pointing at
`deploy-app` instead.

```bash
python exb_deploy.py clone-once --dry-run --copy-data
python exb_deploy.py clone-once --copy-data
```

| Flag | Effect |
|---|---|
| `--copy-data` | Also clone data sources prod does not have yet, **including their records**. |
| `--interactive` | Ask about data sources that are not mapped yet. |
| `--folder` | Target folder in prod. |
| `--dry-run` | List what would be created, change nothing. |
| `--yes` | Skip the confirmation. |

Without `--copy-data` it **refuses** when a data source has no production counterpart, and
lists them. That guard exists so it cannot duplicate data into an org that already holds it.
The normal production case is the opposite of the test case: the data is already there, so
you map it first and clone only the app.

The dry run expands dependencies — a web map brings its feature services with it, so the real
item count is larger than the data sources named in the config.

Afterwards it reads the `source-<id>` typeKeyword off each cloned item to work out which prod
item came from which dev item, and writes `experience.prod` plus every `items` pair into
`deploy_map.json`.

## deploy-app

Pushes the dev release into the existing prod experience item.

| Flag | Effect |
|---|---|
| `--dry-run` | Validate and write `deploy_out.json`, change nothing, take no backup. |
| `--publish` | Also write the published half, so the live app updates. |
| `--interactive` | Ask about data sources that are not mapped yet. |
| `--no-resources` | Skip copying images and icons. |
| `--drop-child-datasources` | Delete `childDataSourceJsons` instead of re-pointing them. |
| `--strict` | Also block on structural quirks inherited from the dev config. |
| `--yes` | Skip the confirmation. |

What it does, in order:

1. **Backs up prod** into `backups/` — the resources as a zip, the published data as JSON.
   If the backup fails it refuses to continue.
2. Reads the dev draft, `config/config.json`.
3. Collects every `itemId` under `dataSources`, including nested `childDataSourceJsons`, and
   resolves each against `deploy_map.json`.
4. **Re-points**: `attributes.portalUrl`, each data source's `portalUrl` and `url`, then one
   whole-document text replace of every dev id and service URL, so ids buried in widget
   configs are caught too.
5. **Validates** (see below). Nothing is written if a check fails.
6. Copies resources — images and their manifests — **before** the config, so the config never
   references a file that is not there yet.
7. Writes the draft, and with `--publish` the published data, the item url and the
   `status:` typeKeyword.

### What blocks and what warns

Blocking, because these produce a silently broken app:

- a dev item id or the dev org URL survived the rewrite
- a data source resolves to no prod item, or to one of a different type
- the prod web map has no layer for a `dataSource_N-<layerid>` binding the app uses

Warning only:

- structural quirks inside the config — a controller listing a widget that no longer exists,
  a layout pointing at a missing widget

Those warnings describe the **dev config**, which `deploy-app` reads fresh each run and copies
faithfully; the tooling never edits the dev side. They are identical in dev, where the release
was verified by hand, so blocking on them would mean prod can never catch up with dev. They
stop when you fix them in the dev Builder. `--strict` turns them back into blocking errors.

### The resource list

`N to copy` is an **inventory**, not a change report. Resources are compared by path only, and
every dev resource except `config/config.json` is rewritten on each run. The path decides only
the verb: `update` if prod already has it, `add` if not. This is deliberate — "always write"
is always correct, whereas any skip rule can be wrong.

## sync-schema

Diffs the mapped feature services and applies the additive delta.

| Flag | Effect |
|---|---|
| `--apply` | Perform the additive changes. Default is report only. |
| `--update-props` | Also apply alias / domain / editable changes. |
| `--item <id>` | Limit to one dev feature service. |
| `--layer <name>` | Limit to one layer. |
| `--yes` | Skip the confirmation. |

Layers are matched **by name**, because layer ids are not comparable across orgs. System and
editor-tracking fields are ignored.

| Symbol | Meaning |
|---|---|
| `+ field` / `+ index` / `+ layer` | Additive, applied by `--apply` |
| `~ alias / domain / editable` | Applied only with `--update-props` |
| `- field` | In prod but not dev. **Manual** — deleting destroys the column |
| `! type / length / rename` | **Manual** — ArcGIS Online cannot do it at all |

After applying it warns about two things that are easy to miss: hosted feature layer views do
not inherit new fields automatically, and an added field is `NULL` on every existing row
unless its default carried the `WITH VALUES` suffix.

## restore

```bash
python exb_deploy.py restore --from backups/backup_prod_20260924-093231.zip
python exb_deploy.py restore --from backups/backup_prod_20260924-093231.zip --publish
```

Pushes the config and image resources from a backup back onto the prod item. Without
`--publish` only the draft is restored and the live app keeps serving whatever it serves now.
This is the only rollback that exists.

---

## From a notebook

```python
import exb_notebook as exb

exb.status(dev, prod)
exb.sync_schema(dev, prod)                    # report
exb.sync_schema(dev, prod, apply=True, confirm=False)
exb.deploy_app(dev, prod, dry_run=True)
exb.deploy_app(dev, prod, confirm=False)      # draft
exb.deploy_app(dev, prod, publish=True, confirm=False)
exb.restore(prod, "backups/backup_prod_….zip", publish=True, confirm=False)
```

Set `confirm=False` for a scheduled notebook, where nobody is there to answer a prompt.
Failures raise `exb.DeployError`, which subclasses `SystemExit` so the CLI still exits 1.

`notebooks/exb_deploy_notebook.ipynb` walks the whole release in 20 cells, with every destructive step
behind a flag that defaults to off — *Run All* cannot publish to production.
