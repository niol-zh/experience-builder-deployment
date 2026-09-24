# Backlog

Ideas parked for later, newest first.

## Maintain item details, with a deployment timestamp in the summary

**Requirement.** Besides the app itself, the item details of all items should be kept up to
date. In particular the item **summary** has to carry a timestamp of the deployment /
update.

**Field naming.** What the ArcGIS Online UI calls *Summary* is `snippet` in the API, not
`description`. So the timestamp belongs in
`item.update(item_properties={"snippet": ...})`. ArcGIS Online caps `snippet` at **250
characters**, which the stamping has to respect.

**Scope -- decided (user, 2026-09-24).** Every command that writes an item stamps it, and no
command stamps an item it did not touch:

| Command | Stamps |
|---|---|
| `clone-once` | every prod item it creates on the first transfer |
| `clone-data` | the items it creates (case A) and the prod web map it rewrites (case B) |
| `deploy-app` | the experience |
| `sync-schema` | the feature services it changed |
| `sync-webmap` | the web maps it changed |

So the timestamp always answers the same question: when did the tooling last write *this*
item. Two consequences to accept:

- A web map is stamped by `clone-data` case B or by `sync-webmap`, nothing else. While
  `sync-webmap` is unbuilt and optional, a web map that only ever got layers appended shows
  the time of that append, not of the latest release.
- No stamp does not mean "never updated" -- it means "not written by this tooling". Items
  edited by hand in the ArcGIS Online UI carry no stamp.

Since the stamping logic is shared by five commands, it belongs in one helper (alongside
`backup()` in `_exbcfg.py`) rather than being repeated per command.

**One timestamp only -- no release history.** The summary carries the time of the *last*
update and nothing else. Each run overwrites the previous stamp in place, so the summary
never grows and cannot drift into the 250-character cap. A stable trailing marker that a
regex can find and replace, e.g. `[aktualisiert 2026-09-24 14:32]`, with the human-written
part of the summary left untouched. Keeping an entry per release is explicitly **not**
wanted (user, 2026-09-24).

**Care points**

- Do not blindly copy dev metadata over prod. Prod items may carry deliberately different
  description, tags, credits or terms of use -- a different owner, contact or licence.
  Decide explicitly which fields are synced from dev and which are prod-owned; the timestamp
  is the only part that is always written.
- Extend the backup first. `backup()` currently captures resources, the published data and a
  few properties (title, type, typeKeywords, url). Item details are not in
  `resources.export()`, so before the tool starts writing snippet/description it has to
  capture them, otherwise `restore` cannot put them back.
- `item.update(item_properties=...)` only changes the keys it is given, so adding `snippet`
  to the call `deploy-app` already makes for typeKeywords and url is safe and needs no
  merging.
- Dry run has to show the old and the new summary per item, so the effect is visible before
  anything is written.

## GitHub repository with documentation

**Requirement.** Put the tooling in a GitHub repository and document it. The
documentation covers the workflow, the set-up including prerequisites, and the
limitations.

**Repository**

The project folder is not a git repository yet. Before the first commit, a
`.gitignore` has to keep credentials and generated artefacts out:
`env.txt` (plain-text user and password), `backups/`, `__pycache__/`,
`deploy_out.json`, `draft_out.json`, `_logo_tmp/`, `backup_resources.zip`.
`deploy_map.json` holds only item ids and org URLs, no secrets, and belongs in
the repository -- it is the record of which dev item maps to which prod item.

**Documentation -- workflow**

- the release loop: `status` -> `sync-schema` -> `deploy-app --dry-run` ->
  `deploy-app` -> check the draft in the Builder -> `deploy-app --publish`
- `clone-once` as the one-time first transfer, and why it refuses a second run
- `restore --from backups/…` as the only way back
- running it from a notebook: `exb_notebook`, `exb_deploy_notebook.ipynb`
- the draft / published split, since every command's behaviour follows from it

**Documentation -- set-up and prerequisites**

- Python with `arcgis` 2.4.3 (ArcGIS Pro conda environment or standalone)
- two stored ArcGIS profiles, and how to seed them once with
  `GIS(url, user, pwd, profile=...)`; credentials never live in the repository
- the shape of `deploy_map.json` and what each field means
- the rights needed in both orgs: ownership of the prod experience item to write
  it, and create rights for the initial clone
- hosted ArcGIS Online notebooks have no profile store, so GIS objects are passed
  in instead

**Documentation -- limitations**

Worth writing down explicitly, because each one cost time to establish:

- `clone_items` cannot be reused for a release: always a new item id and URL.
  `preserve_item_id` is Enterprise-only and disabled for ArcGIS Online.
- `WebExperience.upload()` is for local Developer Edition configs and also
  creates a new item. `Item.remap_data()` needs `force=True` across orgs, which
  skips validation.
- ArcGIS Online has no revert for an item. The backup taken before each write is
  the only rollback.
- The prod web map has to be a clone of the dev one, or its internal layer ids
  differ and every `dataSource_N-<layerid>` binding fails silently. `deploy-app`
  validates this and refuses.
- Schema changes ArcGIS Online cannot make: rename a field, change its type or
  length, change `nullable` once data exists. Deleting a field destroys the
  column, so it is reported and never executed.
- Hosted feature layer views do not inherit new fields automatically.
- An added field is NULL on existing rows unless its default carries the
  `WITH VALUES` suffix.
- Experience Builder creates `exb_*` indexes on the underlying layers by itself,
  so "I only changed the app" can still mean the schema moved.
- The tooling reads `WebExperience._draft`, a private attribute: there is no
  public setter in 2.4.3. It also depends on the `config/config.json` resource
  path and the `status:` typeKeyword semantics, both internal to the API.
- Not covered yet, see the items below: syncing the prod web map, and cloning
  data sources that were added to the app after the first transfer.

## Clone new data sources into prod before the app is updated

**Requirement.** The dev experience has been extended with new feature services /
layers. Those data sources have to exist in prod *before* `deploy-app` can update
the prod experience. There is no path for this today: `deploy-app` aborts on
unmapped data sources, and `clone-once` refuses to run once `experience.prod` is
set.

Two cases, needing different handling:

- **A -- a new standalone data source.** A feature layer, or a **second web map**
  added to the app alongside the existing one. This is the normal case when the
  app grows, and it is clonable on its own: a web map that prod does not have yet
  has no bindings to preserve, so it can simply be cloned and mapped.
- **B -- new layers inside a web map that is already mapped.** The prod web map
  must NOT be re-cloned: a new clone gets a new item id and new internal layer
  ids, and every widget bound to `dataSource_N-<layerid>` breaks. The layers have
  to be added to the existing prod web map in place.

**Planned `clone-data` subcommand**

1. Read the dev draft, walk the data sources including `childDataSourceJsons`,
   and classify each one: already mapped / new standalone / new layer inside a
   mapped web map.
2. Report only by default. `--apply` acts; `--copy-data` stays required before
   any records are copied, exactly as in `clone-once`.
3. Case A: `clone_items` with `item_mapping` covering everything already mapped,
   so nothing existing is duplicated, then write the new pairs into
   `deploy_map.json`.
4. Case B: append the layer to the prod web map's `operationalLayers` by copying
   the dev entry and rewriting only `url` and `itemId` to the prod service --
   **keeping the dev `id` value verbatim**, so the app's existing bindings still
   resolve. Write it back with `item.update(data=...)`, item id untouched.
5. Acceptance test: `deploy-app --dry-run` passes, i.e. the web map layer-id
   validation finds every referenced layer.

**Care points**

- never re-clone an item that is already mapped
- never change the prod web map's item id
- back up the prod web map's data before writing it -- ArcGIS Online has no revert
- idempotent: a second run finds everything mapped and does nothing
- `deploy-app`'s "unmapped data sources" error should name `clone-data`

**Relation to `sync-webmap` below: complementary, not alternatives.** `clone-data`
**adds** what prod is missing -- a second web map as an additional data source (A),
or new layers appended to an already mapped web map (B) -- always keeping the prod
web map's item id and the dev layer ids. `sync-webmap` **updates** a prod web map
whose existing content has drifted from dev: symbology, popups, changed layers.
Implementing either one does not remove the need for the other.

## Sync the production web map from dev

When the data schema changes, the dev web map usually changes too: a new layer,
new popup fields, different symbology. Today `sync-schema` only touches feature
services, and `deploy-app` merely *validates* that the prod web map still has the
layer ids the app binds to -- it never writes the web map.

A `sync-webmap` subcommand could push the dev web map JSON into the prod web map
item in place, keeping its item id and rewriting service URLs and item ids to
prod, the same way `deploy-app` rewrites the experience config.

Deferred because it would overwrite any prod-only cartography and puts a second
production item at risk. A read-only `diff-webmap` (layers, popup fields,
renderers) is the sensible first step.

**Stays optional, by request.** `sync-webmap` is a command the user chooses to
run, never a step `deploy-app` carries out on its own. Whoever maintains the prod
cartography decides when the dev web map may overwrite it. It sits alongside
`clone-data` above rather than being replaced by it: `clone-data` adds what is
missing, `sync-webmap` updates what is already there.
