"""Expose selected host capabilities to single-Harness solvers at runtime."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool
from openjiuwen.harness.tools import WebFetchWebpageTool, WebPaidSearchTool, is_free_search_enabled
from openjiuwen.rsi.harness_rsi.evaluator.errors import EvaluationInfrastructureError

from jiuwenswarm.agents.harness.common.tools.search_tools import configured_paid_search_providers
from jiuwenswarm.extensions.linggan.bocha import apply_uag_bocha_patch


@dataclass(frozen=True)
class HostTools:
    """Share availability across cases without capturing any credentials."""

    free_search: bool
    paid_providers: tuple[str, ...]

    @classmethod
    def from_runtime(cls) -> HostTools:
        return cls(is_free_search_enabled(), tuple(configured_paid_search_providers()))


class _CasePaidSearch(WebPaidSearchTool):
    """Avoid silently billing another provider when settings change mid-run."""

    def __init__(self, language: str, agent_id: str, providers: tuple[str, ...]) -> None:
        super().__init__(language=language, agent_id=agent_id)
        self._providers = providers

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> str:
        provider = str(inputs.get("provider") or "auto").strip().lower()
        if provider != "auto" and provider not in self._providers:
            return "[ERROR]: Requested paid search provider is unavailable."
        if tuple(configured_paid_search_providers()) != self._providers:
            return "[ERROR]: Paid search settings changed. Restart the evaluation."
        return await super().invoke(inputs, **kwargs)


class _CaseFileTool(Tool):
    """Own a separate card per case and restrict input files to its workspace."""

    def __init__(self, source: Tool, root: Path, fields: tuple[str, ...]) -> None:
        super().__init__(source.card.model_copy(deep=True, update={"stateless": False}))
        self._source = source
        self._root = root
        self._fields = fields

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> Any:
        values = dict(inputs)
        for field in self._fields:
            value = values.get(field)
            if value is None:
                continue
            try:
                path = (self._root / value).resolve(strict=True)
                if not path.is_relative_to(self._root) or not path.is_file():
                    raise ValueError
            except (OSError, RuntimeError, TypeError, ValueError):
                return f"[ERROR]: {field} must be a file in the current case workspace."
            values[field] = str(path)
        return await self._source.invoke(values)

    async def stream(self, inputs: dict[str, Any], **kwargs: Any) -> AsyncIterator[Any]:
        yield await self.invoke(inputs)


def _case_file_tools(root: Path) -> list[Tool]:
    from jiuwenswarm.agents.harness.common.tools.archive_tools import inspect_archive
    from jiuwenswarm.agents.harness.common.tools.diff_tools import diff_files
    from jiuwenswarm.agents.harness.common.tools.docx_tools import read_docx
    from jiuwenswarm.agents.harness.common.tools.pdf_tools import read_pdf
    from jiuwenswarm.agents.harness.common.tools.pptx_tools import read_pptx
    from jiuwenswarm.agents.harness.common.tools.spreadsheet_tools import read_spreadsheet

    return [
        _CaseFileTool(read_pdf, root, ("pdf_path",)),
        _CaseFileTool(read_docx, root, ("docx_path",)),
        _CaseFileTool(read_spreadsheet, root, ("file_path",)),
        _CaseFileTool(read_pptx, root, ("file_path",)),
        _CaseFileTool(inspect_archive, root, ("archive_path",)),
        _CaseFileTool(diff_files, root, ("file_a", "file_b")),
    ]


async def bind_host_tools(agent: Any, policy: HostTools) -> None:
    """Bind after plugin discovery so existing plugin abilities take precedence."""
    from jiuwenswarm.agents.harness.common.tools.trusted_web_search import TrustedWebFreeSearchTool

    try:
        language = agent.deep_config.language or "cn"
        agent_id = agent.card.id
        tools: list[Tool] = [WebFetchWebpageTool(language=language, agent_id=agent_id)]
        if policy.free_search:
            tools.append(TrustedWebFreeSearchTool(language=language, agent_id=agent_id))
        if policy.paid_providers:
            # RSI can run before any chat agent has installed the desktop bridge.
            apply_uag_bocha_patch()
            tools.append(_CasePaidSearch(language, agent_id, policy.paid_providers))
        workspace = agent.deep_config.workspace
        if workspace:
            tools.extend(_case_file_tools(Path(workspace.root_path).resolve()))
        available = [tool for tool in tools if agent.ability_manager.get(tool.card.name) is None]
        if available:
            await agent.load_plugin_ability(tools=available)
    except Exception as exc:
        raise EvaluationInfrastructureError("RSI 宿主工具加载失败") from exc
