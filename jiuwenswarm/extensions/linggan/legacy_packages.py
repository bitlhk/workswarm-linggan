"""Retire packages superseded by the bundled Linggan workbench."""

from pathlib import Path
import tempfile


def retire_desktop_audit_viewer() -> None:
    """Move the previous bundled viewer out of the active plugin catalog."""
    from jiuwenswarm.server.runtime import extension_package_manager as catalog

    package_id = "uag-audit-viewer"
    legacy = Path(catalog.extended_path(catalog._built_in_root("plugin_packages") / package_id))
    if not legacy.is_dir():
        return
    backup = Path(tempfile.mkdtemp(prefix=f".{package_id}-retired-", dir=legacy.parent)) / package_id
    legacy.rename(backup)
    try:
        if catalog._package_dir_if_present(catalog.get_local_root("plugin_packages"), package_id):
            catalog.upsert_plugin_marketplace_entry(package_id, installed=catalog.is_plugin_allowed(package_id), source="local")
        else:
            catalog.remove_plugin_marketplace_entry(package_id)
    except Exception:
        backup.rename(legacy)
        backup.parent.rmdir()
        raise
