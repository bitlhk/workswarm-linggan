"""Stable error codes for the plugin import RPC."""


class PluginImportError(ValueError):
    """Keep the legacy message for clients that do not read the RPC code."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code
