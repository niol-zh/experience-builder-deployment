# Example: Stadt Zürich app builder

These scripts are **not part of the release tooling**. They build the Experience
Builder app's configuration in the *developer* org from a corporate design spec,
which is a separate concern from releasing it to production.

| File | Role |
|---|---|
| `build_app.py` | Writes the whole ExB config: layouts, widgets, theme, data bindings |
| `upload_logos.py` | Uploads the wordmark into the app's image resources |
| `_gis.py` | Single-org sign-in helper these two share |
| `ci_spec.json` | Corporate design tokens scraped from stadt-zuerich.ch |
| `stzh_palette.json` | Fuller palette dump |
| `app_item_id.txt` | The dev item these scripts write to |

They are kept here because they are a worked example of driving an ExB config
through the ArcGIS API for Python, and because `exbdeploy/appconfig.py` borrowed
its integrity checks from `build_app.py`.

Run them from this folder, not from the repository root — they resolve their
files relative to themselves.
