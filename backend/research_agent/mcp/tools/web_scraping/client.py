"""Reusable MCP client and command-line example for the scraping tool."""
import argparse
import asyncio
from pathlib import Path
import sys

from mcp import Client, StdioServerParameters

from backend.research_agent.mcp.tools.web_scraping import TOOL_NAME
from backend.research_agent.mcp.tools.web_scraping.schemas import ScrapedPage, ScrapeRequest

ROOT = Path(__file__).resolve().parents[5]


def local_server_parameters() -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable, args=["-m", "backend.research_agent.mcp.tools.web_scraping.server"], cwd=ROOT,
    )


async def scrape_webpage(url: str, max_chars: int = 12000, *, server_url: str | None = None) -> ScrapedPage:
    request = ScrapeRequest(url=url, max_chars=max_chars)
    # SDK handles initialization, discovery, tools/call and transport cleanup.
    async with Client(server_url or local_server_parameters(), read_timeout_seconds=30) as client:
        result = await client.call_tool(TOOL_NAME, request.model_dump())
    return ScrapedPage.model_validate(result.structured_content)


def main():
    parser = argparse.ArgumentParser(description="Fetch a webpage through the Aurum MCP tool")
    parser.add_argument("url")
    parser.add_argument("--max-chars", type=int, default=12000)
    parser.add_argument("--server-url", help="Existing Streamable HTTP MCP endpoint; otherwise launches stdio locally")
    args = parser.parse_args()
    result = asyncio.run(scrape_webpage(args.url, args.max_chars, server_url=args.server_url))
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
