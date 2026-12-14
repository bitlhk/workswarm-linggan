# Desktop security observations

The desktop app runs observation-only analysis in a local child process by default. Tool execution continues once the event enters the local queue. Alerts may arrive later. This applies only to `ssas.mode: inprocess` when every action in `observe_only` allows execution. External HTTP services and `active_protection` retain their existing decision paths. A rejection must arrive before execution to stop a tool. Background alerts cannot undo completed actions.

To restore in-process analysis, add `managed_observation: false` to the existing `ssas` section and restart. Other environments can opt in with `true`.

The queue file `pending_observations.db` sits next to `ssas_core.db` and can contain tool inputs and model context. Protect the directory as you would security logs. Pending payloads are limited to 256 MiB. If the queue fills or a write fails, the SDK logs a warning and allows execution. New events may be lost. Unacknowledged deliveries resume when managed observation is enabled again and may be duplicated. Let the queue drain before switching modes.
