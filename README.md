# exb-deploy

Release an ArcGIS Experience Builder app from a developer ArcGIS Online subscription
into a production one — **without ever changing the app's URL**.

## The problem

`clone_items()` is the right tool for the *first* transfer. It cannot be used for the
second: it always creates a new item with a new item id, and for a Web Experience the item
id *is* the public URL. Every bookmark and every embed breaks.

This tooling updates the production experience **in place**. Its item id, and therefore
`https://experience.arcgis.com/experience/<id>`, never changes again after the first clone.

## The one fact everything follows from

A Web Experience stores its configuration in **two** places, and they have to move together:

| | Where | Read by |
|---|---|---|
| **Draft** | item **resource** `config/config.json` | the Builder |
| **Published** | item **data** (`item.get_data()`) | the live app URL |

Writing only one of them produces an app that still runs but refuses to open in the Builder —
the state Esri documents as KB 000033170. Every command here writes both, or neither.

## Quick start

```bash
python exb_deploy.py status                 # read-only health check, run this first
python exb_deploy.py sync-schema            # report schema drift, writes nothing
python exb_deploy.py deploy-app --dry-run   # validate the release, writes nothing
python exb_deploy.py deploy-app             # draft only, live URL unchanged
python exb_deploy.py deploy-app --publish   # go live
```

Nothing is written until you drop `--dry-run`, and the live app is untouched until you pass
`--publish`.

## Documentation

- **[docs/SETUP.md](docs/SETUP.md)** — requirements, sign-in profiles, `deploy_map.json`
- **[docs/WORKFLOW.md](docs/WORKFLOW.md)** — every command, the release loop, rollback, notebooks
- **[docs/LIMITATIONS.md](docs/LIMITATIONS.md)** — what this cannot do, and why

## Commands

| Command | Purpose |
|---|---|
| `status` | Read-only health check of both orgs. Writes nothing. |
| `init-map` | Create or extend `deploy_map.json`. |
| `clone-once` | First transfer only. Clones into prod and records the ids. |
| `deploy-app` | Push a dev release into the existing prod experience. |
| `sync-schema` | Diff feature service schemas; apply additive changes. |
| `restore` | Roll the prod experience back to a backup. |

## Project layout

| File | Role |
|---|---|
| `exb_deploy.py` | CLI entry point, all subcommands and console output |
| `exb_notebook.py` | Notebook front end — pass `GIS` objects instead of profiles |
| `exb_deploy_notebook.ipynb` | Ready-to-run notebook, destructive steps behind flags |
| `_orgs.py` | arcpy stub, environment detection, dual-org sign-in |
| `_itemmap.py` | `deploy_map.json` and the prompts that fill it |
| `_exbcfg.py` | Read, re-point, validate and write an experience config |
| `_schema.py` | Feature service schema diff and additive apply |
| `deploy_map.json` | Which dev item maps to which prod item. Holds no secrets. |
| `BACKLOG.md` | Requirements not built yet |

`build_app.py`, `upload_logos.py`, `_gis.py`, `ci_spec.json` and `stzh_palette.json` are a
separate concern: they *build* the app's config in the dev org from a corporate design spec.
They are unrelated to releasing it and keep working untouched.

## Safety

ArcGIS Online has **no revert** for an item. Every command that writes takes a backup into
`backups/` first, and refuses to proceed if the backup fails. `restore --from <zip>` is the
only way back.
