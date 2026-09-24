# Setup

## Requirements

- **Python with `arcgis` 2.4.3.** The ArcGIS Pro conda environment
  (`…\ArcGIS\Pro\bin\Python\envs\arcgispro-py3`) works as is; a standalone install of the
  ArcGIS API for Python does too. `arcpy` is **not** needed — `_orgs.py` stubs it out before
  importing `arcgis`, so the tooling runs in a shell without a Pro licence.
- **Two ArcGIS Online subscriptions**, one developer and one production.
- **Rights in both orgs:**
  - dev: read access to the experience item and its data sources
  - prod: ownership of the production experience item (you cannot update an item you do not
    own), plus create rights for the initial `clone-once`
  - prod: ownership of the feature services if you intend to run `sync-schema --apply`

## Sign-in profiles

Credentials never live in this repository. The tooling uses **stored ArcGIS profiles**, which
the ArcGIS API for Python keeps in `~/.arcgisprofile` with the password in the OS keyring.

Seed each profile once, in a Python shell:

```python
from arcgis.gis import GIS
GIS("https://yourdev.maps.arcgis.com",  "<user>", "<password>", profile="dev_profile")
GIS("https://yourprod.maps.arcgis.com", "<user>", "<password>", profile="prod_profile")
```

Check what you already have:

```python
from arcgis.gis import ProfileManager
ProfileManager().list()
```

A profile listed there is not necessarily usable — an entry can exist without a stored URL.
`python exb_deploy.py status` is the real test: it signs in to both orgs and prints the
usernames it reached.

### env.txt fallback

An org may name an `env_file` in `deploy_map.json`. If the profile is missing or stale, the
tooling reads username and password from the first two whitespace-separated tokens of that
file and re-seeds the profile. This exists for headless setups; **the file is gitignored and
must stay out of the repository.** Prefer profiles.

## deploy_map.json

The record of which dev item corresponds to which prod item. It holds item ids and org URLs,
**no secrets**, and belongs in version control.

```json
{
  "dev":  { "profile": "dev_profile",  "url": "https://yourdev.maps.arcgis.com" },
  "prod": { "profile": "prod_profile", "url": "https://yourprod.maps.arcgis.com" },
  "experience": { "dev": "<dev item id>", "prod": "<prod item id>" },
  "items": {
    "<dev item id>": {
      "prod":  "<prod item id>",
      "title": "Kindergärten & Kitas Zürich",
      "type":  "Web Map"
    }
  }
}
```

| Field | Meaning |
|---|---|
| `dev` / `prod` | `profile` is the stored ArcGIS profile name; `url` the org URL. Optional `env_file` for the fallback above. |
| `experience.dev` | The Web Experience item you develop. |
| `experience.prod` | The Web Experience item in production. Written by `clone-once`; never edit it to point at a different item unless you mean to retarget the release. |
| `items` | One entry per referenced item. `title` and `type` are cached for readable output and to catch a mapping that now points at the wrong kind of item. An entry may also be written as a bare id string when editing by hand. |

### Creating it

```bash
python exb_deploy.py init-map
```

The first run writes a template, pre-filling `experience.dev` from `app_item_id.txt` if that
file is present. Fill in the profiles and URLs, then run it again: it signs in, finds the prod
experience by title if `experience.prod` is still empty, and walks the dev config's data
sources — including the feature services behind each web map — proposing a prod counterpart
for each one. It is idempotent; a second run only asks about what is still missing.

If the app has never been transferred, use `clone-once` instead. It performs the one-time
clone and writes `experience.prod` and every `items` pair itself, which is more reliable than
matching by title.

## Notebooks

Hosted ArcGIS Online notebooks have **no persistent profile store** — the container's home
directory is discarded between runs. There you pass live `GIS` objects in instead:

```python
import sys; sys.path.insert(0, "/arcgis/home")
import exb_notebook as exb
from arcgis.gis import GIS

dev  = GIS("home")                                     # the org the notebook runs in
prod = exb.sign_in("https://yourprod.maps.arcgis.com") # prompts, never stores

exb.status(dev, prod)
```

Upload `exb_deploy.py`, `exb_notebook.py`, `_orgs.py`, `_itemmap.py`, `_exbcfg.py`,
`_schema.py` and `deploy_map.json` to `/arcgis/home`. The Standard runtime is enough — the
tooling only imports `arcgis.gis.GIS` and `arcgis.features.FeatureLayerCollection`.

In an ArcGIS Pro notebook nothing needs uploading; point `sys.path` at the project folder and
stored profiles work normally.
