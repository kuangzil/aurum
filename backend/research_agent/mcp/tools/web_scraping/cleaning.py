"""Beautiful Soup cleaning stages for static webpage content."""
from bs4 import BeautifulSoup, Comment, Tag

REMOVE_SELECTOR = (
    "script, style, noscript, template, nav, footer, aside, form, svg, canvas, head, "
    "[hidden], [aria-hidden='true' i], [role='navigation'], [role='banner'], [role='contentinfo']"
)
BLOCK_TAGS = (
    "address", "article", "blockquote", "dd", "div", "dl", "dt", "figcaption",
    "figure", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "main", "ol",
    "p", "pre", "section", "table", "tr", "ul",
)


def clean_html(soup: BeautifulSoup) -> None:
    for comment in soup.find_all(string=lambda node: isinstance(node, Comment)):
        comment.extract()
    for element in soup.select(REMOVE_SELECTOR):
        element.decompose()


def clean_text(root: Tag) -> str:
    """Separate blocks and table cells while keeping inline text together."""
    for element in root.find_all(BLOCK_TAGS):
        element.insert_before("\n")
        element.insert_after("\n")
    for element in root.find_all("br"):
        element.replace_with("\n")
    for element in root.find_all(("td", "th")):
        element.insert_before(" ")
        element.insert_after(" ")
    lines = [" ".join(line.split()) for line in root.get_text().splitlines()]
    return "\n".join(line for line in lines if line)
