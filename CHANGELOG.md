# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/).

## [0.1.0] — 2026-10-21

First tagged release. The tooling has been used for real releases from the
developer org into production since 2026-09-24.

### Added

- `exb_deploy.py` — command line interface with six subcommands:
  - `status` — read-only health check of both orgs, including whether the draft
    and the published config of each experience agree
  - `init-map` — create or extend `deploy_map.json`, resolving prod counterparts
    by title
  - `clone-once` — the one-time first transfer; records `experience.prod` and
    every item pair afterwards, and refuses a second run
  - `deploy-app` — push a dev release into the existing prod experience, item id
    and URL untouched
  - `sync-schema` — diff feature service schemas and apply the additive delta
  - `restore` — roll the prod experience back to a backup
- `exb_notebook.py` — notebook front end taking live `GIS` objects, for hosted
  ArcGIS Online notebooks which have no profile store
- `notebooks/exb_deploy_notebook.ipynb` — the whole release in 20 cells, every
  destructive step behind a flag that defaults to off
- `exbdeploy/` package: `orgs`, `itemmap`, `appconfig`, `schema`
- `tests/test_offline.py` — 28 assertions over the re-pointing, validation and
  schema-diff logic, fully stubbed, no credentials needed
- Documentation: `README.md`, `docs/SETUP.md`, `docs/WORKFLOW.md`,
  `docs/LIMITATIONS.md`
- `examples/stadt-zuerich/` — the scripts that build the app config in the dev
  org, kept as a worked example and separate from the release tooling

### Safety properties

- Every command that writes takes a backup into `backups/` first and refuses to
  continue if the backup fails; ArcGIS Online has no revert
- `deploy-app` writes the draft only unless `--publish` is given, so the live
  app keeps serving the previous release until it has been checked
- Validation refuses to ship a config whose web map layer ids do not resolve,
  which would otherwise break every bound widget silently
- `clone-once` refuses to copy data into an org that already holds it unless
  `--copy-data` is passed explicitly

[0.1.0]: https://github.com/niol-zh/experience-builder-deployment/releases/tag/v0.1.0
