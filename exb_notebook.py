# -*- coding: utf-8 -*-
"""Notebook front end for exb_deploy -- ArcGIS Pro, Jupyter or hosted AGOL.

The CLI signs in from named ArcGIS profiles. Hosted ArcGIS Online Notebooks have
no persistent profile store, so here you hand in live GIS objects instead and
everything else behaves the same.

    import sys; sys.path.insert(0, "/arcgis/home")
    import exb_notebook as exb
    from arcgis.gis import GIS

    dev  = GIS("home")                                   # the org this runs in
    prod = exb.sign_in("https://prodorg.maps.arcgis.com") # prompts for password

    exb.status(dev, prod)
    exb.sync_schema(dev, prod)                 # report only
    exb.deploy_app(dev, prod, dry_run=True)    # writes nothing

Set confirm=False for a scheduled notebook, where nobody is there to answer.
"""
from types import SimpleNamespace

import exb_deploy
from exbdeploy.orgs import DeployError  # re-exported so callers can catch it

__all__ = ["sign_in", "status", "init_map", "deploy_app", "sync_schema",
           "restore", "DeployError"]


def sign_in(url, username=None, password=None):
    """Sign in to an org, prompting for whatever is missing.

    Use this for the org the notebook is NOT running in. Prefer GIS("home") for
    the hosting org -- it needs no credentials at all. Never paste a password
    into a saved notebook cell; let this prompt for it.
    """
    from getpass import getpass

    from arcgis.gis import GIS

    if not username:
        username = input(f"username for {url}: ").strip()
    if not password:
        password = getpass(f"password for {username}: ")
    gis = GIS(url, username, password)
    print(f"signed in to {gis.url} as {gis.users.me.username}")
    return gis


def _args(**kwargs):
    return SimpleNamespace(**kwargs)


def status(dev_gis, prod_gis, map_path=None):
    """Read-only health check of both orgs. Writes nothing."""
    return exb_deploy.cmd_status(
        _args(map=map_path, dev_gis=dev_gis, prod_gis=prod_gis))


def init_map(dev_gis=None, prod_gis=None, map_path=None):
    """Create deploy_map.json, or fill in its unmapped items by prompting."""
    return exb_deploy.cmd_init_map(
        _args(map=map_path, dev_gis=dev_gis, prod_gis=prod_gis))


def deploy_app(dev_gis, prod_gis, map_path=None, publish=False, dry_run=False,
               interactive=True, resources=True, drop_child_datasources=False,
               strict=False, confirm=True):
    """Push the dev release into the existing prod experience item.

    publish=False writes the draft only, so the live URL keeps serving the
    previous release until you have checked the draft in the Builder.
    """
    return exb_deploy.cmd_deploy_app(_args(
        map=map_path, dev_gis=dev_gis, prod_gis=prod_gis,
        publish=publish, dry_run=dry_run, interactive=interactive,
        no_resources=not resources,
        drop_child_datasources=drop_child_datasources, strict=strict,
        yes=not confirm))


def sync_schema(dev_gis, prod_gis, map_path=None, apply=False,
                update_props=False, item=None, layer=None, confirm=True):
    """Diff the mapped feature services; with apply=True add the additive delta."""
    return exb_deploy.cmd_sync_schema(_args(
        map=map_path, dev_gis=dev_gis, prod_gis=prod_gis,
        apply=apply, update_props=update_props, item=item, layer=layer,
        yes=not confirm))


def restore(prod_gis, backup, map_path=None, publish=False, confirm=True):
    """Roll the prod experience back to a backup zip taken by deploy_app."""
    return exb_deploy.cmd_restore(_args(
        map=map_path, prod_gis=prod_gis, src=str(backup),
        publish=publish, yes=not confirm))
