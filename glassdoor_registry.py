"""Curated employer review links. No requests, search fallback or slug generation at runtime."""

import re

# Confirmed against the official company profile title and employer ID on 2026-12-10.
VERIFIED_GLASSDOOR_URLS: dict[str, str] = {
    "atlassian": "https://glassdoor.com/Overview/Working-at-Atlassian-EI_IE115699.11,20.htm",
    "datadog": "https://glassdoor.com/Overview/Working-at-Datadog-EI_IE762009.11,18.htm",
    "gitlab": "https://glassdoor.com/Overview/Working-at-GitLab-EI_IE1296544.11,17.htm",
    "crowdstrike": "https://glassdoor.com/Overview/Working-at-CrowdStrike-EI_IE795976.11,22.htm",
    "cloudflare": "https://glassdoor.com/Overview/Working-at-Cloudflare-EI_IE430862.11,21.htm",
    "stripe": "https://glassdoor.com/Overview/Working-at-Stripe-EI_IE671932.11,17.htm",
    "elastic": "https://glassdoor.com/Overview/Working-at-Elastic-EI_IE751551.11,18.htm",
    "okta": "https://glassdoor.com/Overview/Working-at-Okta-EI_IE444756.11,15.htm",
    "splunk": "https://glassdoor.com/Overview/Working-at-Splunk-EI_IE117313.11,17.htm",
    "palo alto networks": "https://glassdoor.com/Overview/Working-at-Palo-Alto-Networks-EI_IE115142.11,29.htm",
}
_OVERVIEW = re.compile(
    r"https://glassdoor\.(?:com|com\.br)/(?:Overview/Working-at|Vis%C3%A3o-geral/Trabalhar-na)"
    r"-[A-Za-z0-9-]+-EI_IE[1-9][0-9]*\.[0-9]+,[0-9]+\.htm"
)
_SUFFIX = re.compile(r"[,]? (?:inc\.?|llc|ltd\.?|corp\.?|s\.?a\.?|ltda\.?)$", re.ASCII)


def safe_glassdoor_url(value: object) -> str | None:
    """Accept only the canonical HTTPS employer-overview URL shape on official hosts."""
    return value if isinstance(value, str) and len(value) <= 512 and _OVERVIEW.fullmatch(value) else None


def resolve_glassdoor_url(company: str) -> str | None:
    """Look up an exact curated company name, allowing a trailing legal suffix."""
    name = " ".join(company.lower().split())
    url = VERIFIED_GLASSDOOR_URLS.get(name) or VERIFIED_GLASSDOOR_URLS.get(_SUFFIX.sub("", name))
    return safe_glassdoor_url(url)
