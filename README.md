# exb-deploy

Release an ArcGIS Experience Builder app from a developer ArcGIS Online
subscription into a production one — **without ever changing the app's URL**.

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

## Install

```bash
pip install -r requirements.txt
```

Needs Python with the ArcGIS API for Python 2.4.x. The ArcGIS Pro conda environment works as
is. `arcpy` is **not** required — it is stubbed out before `arcgis` is imported, so this runs
in a shell without a Pro licence.

## Quick start

1. Store a sign-in profile for each org, once:

   ```python
   from arcgis.gis import GIS
   GIS("https://devorg.maps.arcgis.com",  "<user>", "<pwd>", profile="my_dev_profile")
   GIS("https://prodorg.maps.arcgis.com", "<user>", "<pwd>", profile="my_prod_profile")
   ```

2. Create the mapping file. `deploy_map.example.json` shows a filled-in one.

   ```bash
   python exb_deploy.py init-map
   ```

3. Check that both orgs answer:

   ```bash
   python exb_deploy.py status
   ```

4. If the app has never been transferred, do the one-time clone:

   ```bash
   python exb_deploy.py clone-once --dry-run
   ```

5. From then on, every release:

   ```bash
   python exb_deploy.py sync-schema            # report schema drift
   python exb_deploy.py deploy-app --dry-run   # validate, write nothing
   python exb_deploy.py deploy-app             # draft only, live URL unchanged
   python exb_deploy.py deploy-app --publish   # go live
   ```

Nothing is written until you drop `--dry-run`, and the live app is untouched until you pass
`--publish`.

## Commands

| Command | Purpose |
|---|---|
| `status` | Read-only health check of both orgs. Writes nothing. |
| `init-map` | Create or extend `deploy_map.json`. |
| `clone-once` | First transfer only. Clones into prod and records the ids. |
| `deploy-app` | Push a dev release into the existing prod experience. |
| `sync-schema` | Diff feature service schemas; apply additive changes. |
| `restore` | Roll the prod experience back to a backup. |

`--help` works on every subcommand. `--version` prints the release.

## Documentation

- **[docs/SETUP.md](docs/SETUP.md)** — requirements, sign-in profiles, `deploy_map.json`
- **[docs/WORKFLOW.md](docs/WORKFLOW.md)** — every command and flag, the release loop, rollback
- **[docs/LIMITATIONS.md](docs/LIMITATIONS.md)** — what this cannot do, and why
- **[CHANGELOG.md](CHANGELOG.md)** — what changed per release
- **[BACKLOG.md](BACKLOG.md)** — requirements not built yet

## Repository layout

```
exb_deploy.py                  CLI entry point
exb_notebook.py                notebook API — takes GIS objects, not profiles
deploy_map.json                which dev item maps to which prod item
deploy_map.example.json        template for a new setup

exbdeploy/                     the package internals
  orgs.py                      arcpy stub, environment detection, sign-in
  itemmap.py                   deploy_map.json and the prompts that fill it
  appconfig.py                 read, re-point, validate, write an app config
  schema.py                    feature service schema diff and additive apply

docs/                          setup, workflow, limitations
notebooks/                     ready-to-run release notebook
tests/                         offline test suite, no credentials needed
examples/stadt-zuerich/        worked example: building an app config in dev
```

Run the tests any time — they stub both orgs and touch nothing:

```bash
python tests/test_offline.py
```

## Safety

ArcGIS Online has **no revert** for an item. Every command that writes takes a backup into
`backups/` first, and refuses to proceed if the backup fails. `restore --from <zip>` is the
only way back.
