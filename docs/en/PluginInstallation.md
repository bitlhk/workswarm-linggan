# Plugin installation

## Linggan Square

Open **Extensions → Linggan Square** to browse packages identified for WorkSwarm by the platform catalog. Search by name or description, or filter by **Installed** or **Updates available**. Select **Install** to download the version shown on the card. Complete connector authorization if required. Installed plugins are available in **My extensions**.

Plugins imported through Linggan Square or **Install from Linggan npm registry** retain their release origin. Cards show the installed version when you reopen the square. When a newer release is available, the card shows both versions and offers **Update**. If a task is using the plugin, retry after the task ends. Local edits or a failed update leave the current version in place. Earlier imports without a recorded origin remain available in **My extensions**. If the registry is unavailable, select **Refresh** to retry.

## Importing a plugin from npm

In **Extensions → My Extensions → Plugins → Create**, choose **Install from Linggan npm registry**. Enter a package and exact version, such as `@linggan-studio-872/workswarm-wealth-assistant@0.1.0`. This entry always fetches from the Linggan registry. It accepts scoped and unscoped package names and validates the native WorkSwarm plugin archive during installation.

In the plugin marketplace, select **Import plugin**, enter a public npm package name and an exact version such as `@linggan/workswarm-wealth-assistant@0.1.0`, and confirm. WorkSwarm continues through the existing installation flow. Once installed, the plugin can be selected in agent settings.

Publishers include the native WorkSwarm plugin archive as `workswarm.zip` at the npm package root. Users can also import that ZIP directly. WorkSwarm fetches `@linggan/` packages from the Linggan registry and all other packages from the public npm registry. It checks the selected registry's SHA-512 integrity value and extracts only that ZIP from the npm tarball. Existing import conflict rules apply when the plugin ID already exists.

## Using plugins in a new conversation

The Extensions page stays open after installation. New single-agent conversations in the desktop and web apps enable installed plugins with ready dependencies by default, starting with the first message. To disable a plugin for the current conversation, open **+ → Extensions → Plugins** in the composer and turn it off. Complete connector authorization for plugins that require it. Existing conversations keep their own choices.

The switches in the + menu determine the plugins sent with the request. Turning all plugins off sends an explicit empty list; defaults are not added back. If the picker has not been opened, the app loads the available plugins and saves the default selection before sending. A plugin loading failure does not turn its switch off automatically.

## Replacing a local plugin with a marketplace plugin

When a marketplace package has the same plugin ID as an existing local package, installation first asks for confirmation. Cancel preserves the local package. Replace local version overwrites it with the marketplace package, including local edits, regardless of version ordering.

Replacement is rejected while the previous plugin is executing or closing resources. Retry and confirm again when it is idle. Replacement preserves the plugin ID and experience data outside the package; a failed commit restores the previous package, installation records, and the previous plugin selections in live sessions. Matching display names alone do not authorize replacement.

Ordinary local and built-in plugin installs use existing definitions without querying the marketplace, so they remain available when the marketplace is offline. When a streaming consumer task ends or is cancelled, the host closes any abandoned streams and releases their plugin reservations after resource cleanup finishes.

If a confirmation-required error appears without a dialog, ensure the frontend build is up to date and hard-refresh the browser page.
