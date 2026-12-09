# Bundled Linggan Workbench

The native application-extension loader starts this component with the Linggan edition. It contributes account and audit views to the host. It is not an installable system-plugin package and has no entry in My Extensions or a separate enable/uninstall page.

- `extension.yaml` and `extension.py`: native loading and application declarations, enabled only for the personal Linggan edition. `render_mode=none` adds no navigation page.
- `frontend/`: account display, audit cards and styles, mounted only after Gateway declares the component.
- `web.py`: desktop Web HTTP adapter preserving desktop credentials, same-origin checks and conversation parameters.

Frontend code is compiled with the application and requires a frontend rebuild after changes. This component has no standalone ZIP installation or online hot update. The native `extensions.enabled` deployment configuration can still filter it.

This first migration does not move Electron sign-in and credential caching, model/tool transport, tracing, equipment history, Linggan Square or release builds. Loading a Gateway extension does not initialize those other processes.
