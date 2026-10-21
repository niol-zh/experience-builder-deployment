# Limitations

Each of these cost time to establish. They are written down so nobody has to establish them
twice.

## Transferring the app

**`clone_items()` cannot be reused for a release.** It always creates a new item with a new
item id, and for a Web Experience the item id is the public URL. `preserve_item_id=True`
exists but is ArcGIS Enterprise only — the API explicitly disables it for ArcGIS Online. Its
`item_mapping` parameter redirects *dependencies* to existing target items; it does not make
the experience itself land in an existing item.

**`WebExperience.upload()` is not a cross-org push.** Despite taking `gis`, `item_mapping` and
`auto_remap`, it is for configs from the Developer Edition (`path=`) and also creates a new
item.

**`Item.remap_data()` is close but blind across orgs.** It does write both halves of the
config. But it validates only within a single org, so a cross-org run needs `force=True`,
which is a regex swap with nothing checked afterwards.

**There is no revert in ArcGIS Online.** Once an item is written, the previous state is gone.
`WebExperience.reload()` only discards in-memory changes in the Python object. The backup
taken before each write is the only rollback.

## The web map constraint

The production web map has to be a **clone** of the dev one. A web map rebuilt by hand gets
different internal `operationalLayers[*].id` values, and the app binds widgets to
`dataSource_N-<layerid>`. Those bindings then fail at runtime with *Data is inaccessible* —
silently, because the config stays structurally valid.

`deploy-app` validates this and refuses rather than shipping a broken app. If that validation
starts failing the fix is not to loosen the check; it is to re-clone the prod web map, or to
build the layer-id remapping parked in [BACKLOG.md](../BACKLOG.md).

## Schema changes

ArcGIS Online cannot do these at all, so they are reported and never attempted:

- rename a field
- change a field's type
- change a field's length
- change `nullable` once the layer holds data
- reorder fields
- change geometry type or spatial reference

The workaround is always the same: add a new field, calculate into it, delete the old one.

**Deleting a field destroys that column permanently.** `sync-schema` reports a field that
exists in prod but not in dev and never removes it.

**Hosted feature layer views do not inherit new fields.** You add the field to the source
layer; each dependent view needs its own update. `sync-schema` lists the views it found so
they are not forgotten.

**An added field is `NULL` on existing rows** unless its `defaultValue` carries the
`WITH VALUES` suffix, as in `"'A' WITH VALUES"`. Without it nothing is back-filled.

**Cross-org creation of a whole new layer is the least-travelled path here.** Esri documents
`addToDefinition` with a database `tableName` that means nothing in another org. The tooling
strips the org-specific keys, but try it on a scratch service before trusting it.

## Schema changes you did not make

Experience Builder creates `exb_*` indexes on the underlying layers by itself when a widget
filters or aggregates on a field. So "I only changed the app" can still mean the schema
moved. Missing indexes break nothing — the queries are just slower in production.

## Dependencies on API internals

The tooling relies on parts of `arcgis` 2.4.3 that are not public API. An upgrade can break
it, so pin the version or re-check these:

- `WebExperience._draft` — a private attribute. There is no public setter in 2.4.3; the
  official guide itself points at it.
- the resource path `config/config.json` as the location of the draft config
- the semantics of the `status: Draft | Changed | Published` typeKeyword
- the `source-<id>` typeKeyword that `clone_items` writes, which `clone-once` reads back to
  work out which prod item came from which dev item
- `{"__not_publish": True}` as the item data of an experience that was never published

Everything else goes through documented API: `Item.update`, `Item.resources`,
`FeatureLayer.manager`, `FeatureLayerCollection.fromitem`, `ContentManager.clone_items`.

## Environment

**Hosted ArcGIS Online notebooks have no persistent profile store**, so `GIS(profile=…)` does
not survive between runs. `exb_notebook` takes live `GIS` objects instead. For a *scheduled*
notebook that also means the second org's credentials have to come from somewhere — ArcGIS
Online has no secret store, so an application login is the usual route. That is unsolved here.

**Structural quirks in the dev config travel to prod.** `deploy-app` copies the config
faithfully and never edits the dev side. A controller listing a widget that no longer exists
warns on every run until it is fixed in the dev Builder. Experience Builder renumbers widget
ids when an experience is saved as a new item but does not update the controllers' `widgets`
arrays, which is the usual source of this.

## Not covered yet

See [BACKLOG.md](../BACKLOG.md):

- item details and a deployment timestamp in the item summary
- cloning data sources added to the app after the first transfer
- syncing the production web map from dev
