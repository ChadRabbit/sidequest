"""Content-mill domain and URL-path down-rank list.

Keep this as plain lists with comments so anyone can review, trim, or extend it.
Matched URLs are down-ranked (-3) during resource discovery rather than hard-banned,
so an authoritative resource always wins when one exists.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

# Domains known for thin SEO listicles, scraped tutorials, Q&A mills, or coupon/course aggregation.
CONTENT_MILL_DOMAINS: list[str] = [
    # SEO tutorial / listicle farms
    "geeksforgeeks.org",
    "javatpoint.com",
    "tutorialspoint.com",
    "guru99.com",
    "educba.com",
    "simplilearn.com",
    "edureka.co",
    "intellipaat.com",
    "mygreatlearning.com",
    "knowledgehut.com",
    "interviewbit.com",
    "sanfoundry.com",
    "studytonight.com",
    "includehelp.com",
    "techvidvan.com",
    "data-flair.training",
    "besanttechnologies.com",
    "mindmajix.com",
    "gangboard.com",
    "janbasktraining.com",
    "c-sharpcorner.com",
    "w3resource.com",
    # Q&A / answers / scraped-homework sites
    "quora.com",
    "answers.com",
    "ehow.com",
    "wikihow.com",
    "chegg.com",
    "coursehero.com",
    "studocu.com",
    "brainly.com",
    "brainly.in",
    "bartleby.com",
    "numerade.com",
    "justanswer.com",
    "ask.com",
    # Coupon / course-aggregator / affiliate listicle sites
    "classcentral.com",
    "coursebuffet.com",
    "coursemarks.com",
    "discudemy.com",
    "real.discount",
    "couponscorpion.com",
    "udemycoupon.me",
    "coursevania.com",
    "coursetalk.com",
    "findcourses.com",
    "coursereport.com",
    "switchup.org",
    "careerkarma.com",
    "bestcolleges.com",
    "onlinecourses.com",
    "mooc-list.com",
    "hackr.io",
    "udemyfreebies.com",
    "tutorialbar.com",
]

# Specific URL path prefixes on mixed-quality platforms (e.g. tag/topic aggregator pages).
CONTENT_MILL_PATH_PATTERNS: list[tuple[str, str]] = [
    # Medium tag, topic, and search aggregator pages (not individual technical posts)
    ("medium.com", "/tag/"),
    ("medium.com", "/topic/"),
    ("medium.com", "/search"),
    # Dev.to tag aggregator pages
    ("dev.to", "/t/"),
    # LinkedIn collaborative advice listicles
    ("linkedin.com", "/advice/"),
]


def _normalized_host(url: str) -> tuple[str, str]:
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    path = (parsed.path or "").lower()
    return host, path


def _host_matches(host: str, domain: str) -> bool:
    d = domain.lower().lstrip(".")
    return host == d or host.endswith("." + d)


# News, press releases and announcements are not teaching material, on any domain.
_NON_TEACHING_PATH_RE = re.compile(r"/(news|news-events|newsroom|press|press-releases?|announcements?)(/|$)")


def is_content_mill(url: str) -> bool:
    """Return True if `url` belongs to a known content-mill domain, aggregator path or news/press page."""
    host, path = _normalized_host(url)
    if not host:
        return False
    if _NON_TEACHING_PATH_RE.search(path):
        return True

    for domain in CONTENT_MILL_DOMAINS:
        if _host_matches(host, domain):
            return True

    for domain, prefix in CONTENT_MILL_PATH_PATTERNS:
        if _host_matches(host, domain) and path.startswith(prefix.lower()):
            return True

    return False
