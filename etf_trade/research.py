"""Web research with Claude's server-side web search tool.

`web_research` is generic: give it a question and it returns a short brief with
numbered, cited sources. `build_etf_research_prompt` is the ETF-specific
question used before each recommendation run.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

RESEARCH_SYSTEM = """You are a market research assistant for an individual investor. \
Use web search to find recent, dated, factual news. Prefer primary and reputable \
sources (central banks, government agencies, exchanges, major financial press). \
Report only what the search results support, give the date of each item, and say \
plainly when you found nothing material. Do not make trade recommendations."""


@dataclass
class Source:
    n: int
    title: str
    url: str
    page_age: str | None = None


@dataclass
class ResearchBrief:
    text: str                                   # brief with [n] source markers
    sources: list[Source] = field(default_factory=list)
    searches: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def sources_block(self) -> str:
        return "\n".join(f"[{s.n}] {s.title} ({s.url})" for s in self.sources)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def web_research(question: str, cfg: dict[str, Any], client=None,
                 system: str = RESEARCH_SYSTEM) -> ResearchBrief:
    """Ask Claude to research `question` with web search; return a cited brief.

    cfg keys: model, effort, max_tokens, max_searches, server_side_fallback.
    """
    import anthropic

    client = client or anthropic.Anthropic()
    tools = [{"type": "web_search_20260318", "name": "web_search",
              "max_uses": int(cfg.get("max_searches", 8))}]
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    base: dict[str, Any] = dict(
        model=cfg.get("model", "claude-opus-5-5"),
        max_tokens=int(cfg.get("max_tokens", 16000)),
        system=system,
        tools=tools,
        thinking={"type": "adaptive"},
        output_config={"effort": cfg.get("effort", "medium")},
    )
    if cfg.get("server_side_fallback", True):
        base["betas"] = ["server-side-fallback-2026-07-01"]
        base["fallbacks"] = "default"

    responses = []
    container_id = None
    for _ in range(6):  # first call plus at most 5 resumes of a paused turn
        kwargs = dict(base, messages=messages)
        if container_id:
            kwargs["container"] = container_id
        response = client.beta.messages.create(**kwargs)
        responses.append(response)
        container = getattr(response, "container", None)
        if container is not None and getattr(container, "id", None):
            container_id = container.id
        if response.stop_reason != "pause_turn":
            break
        # Resume: send the paused turn back unchanged; the server continues it.
        messages = messages + [{"role": "assistant", "content": response.content}]
    else:
        raise RuntimeError("web research still paused after 5 resumes")

    last = responses[-1]
    if last.stop_reason == "refusal":
        raise RuntimeError(f"Claude declined the research request: "
                           f"{getattr(last, 'stop_details', None)}")

    sources: dict[str, Source] = {}
    searches: list[str] = []
    parts: list[str] = []

    def number(url: str, title: str, page_age: str | None = None) -> int:
        if url not in sources:
            sources[url] = Source(len(sources) + 1, title or url, url, page_age)
        return sources[url].n

    page_ages: dict[str, str | None] = {}
    for resp in responses:
        for block in resp.content:
            btype = getattr(block, "type", None)
            if btype == "server_tool_use" and getattr(block, "name", "") == "web_search":
                q = (getattr(block, "input", None) or {}).get("query")
                if q:
                    searches.append(q)
            elif btype == "web_search_tool_result":
                content = getattr(block, "content", None)
                if isinstance(content, list):  # an error comes back as one object
                    for r in content:
                        page_ages[r.url] = getattr(r, "page_age", None)
            elif btype == "text":
                text = block.text
                cites = getattr(block, "citations", None) or []
                nums = sorted({number(c.url, c.title, page_ages.get(c.url))
                               for c in cites if getattr(c, "url", None)})
                if nums:
                    text = text.rstrip() + " " + "".join(f"[{n}]" for n in nums)
                parts.append(text)

    meta = {
        "ids": [r.id for r in responses],
        "model": last.model,
        "stop_reason": last.stop_reason,
        "usage": [r.usage.model_dump() if r.usage else None for r in responses],
    }
    return ResearchBrief("".join(parts).strip(), list(sources.values()), searches, meta)


def build_etf_research_prompt(
    signals: pd.DataFrame,
    universe: dict[str, dict[str, str]],
    holdings: dict[str, float],
    as_of: str,
    lookback_days: int = 14,
    focus_top_n: int = 6,
) -> str:
    focus = list(dict.fromkeys(list(signals.index[:focus_top_n]) + list(holdings)))
    def label(t: str) -> str:
        info = universe.get(t, {})
        return f"{t} ({info.get('name', '')}, {info.get('group', '')})"
    all_etfs = ", ".join(label(t) for t in signals.index)
    return f"""Today is {as_of}. Research news from the last {lookback_days} days that \
matters for these US-listed ETFs: {all_etfs}.

Cover:
1. Macro and policy: Federal Reserve decisions, speeches and rate expectations; \
inflation, jobs and GDP data; tariffs and trade policy; fiscal policy and budget \
deadlines; major regulation.
2. Sector news for the funds that rank highest or that the investor holds: \
{", ".join(label(t) for t in focus)}. Include sector regulation, earnings trends of \
the largest holdings, and commodity supply news where relevant.
3. Scheduled events in the next two weeks that could move these funds (FOMC \
meetings, CPI or jobs releases, tariff deadlines, major earnings).

Write a brief of at most about 300 words, as bullet points under the headings \
"Macro and policy", "Sectors" and "Coming up". Start each bullet with its date, then \
the fact, then which of the ETFs above it affects and whether it is a tailwind or a \
headwind. Skip anything you cannot date or source."""
