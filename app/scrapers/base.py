"""Base scraper module for SoundScout AI.

Defines the interface for all web scrapers that discover
music samples, presets, plugins, and tutorials.
"""

import requests
from datetime import datetime


class BaseScraper:
    """Base class for all SoundScout scrapers."""

    def __init__(self, name, base_url):
        self.name = name
        self.base_url = base_url
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "SoundScoutAI/1.0 (personal research agent)"
        })

    def search(self, query, category="general", **kwargs):
        """Search for items matching the query.

        Must be implemented by subclasses.
        Returns a list of finding dicts.
        """
        raise NotImplementedError("Subclasses must implement this method")

    def _normalize_title(self, title):
        """Normalize a title to help with deduplication."""
        return title.strip().lower()

    def _is_duplicate(self, finding, existing_findings):
        """Check if a finding is a duplicate of existing ones."""
        norm_title = self._normalize_title(finding.get("title", ""))
        for existing in existing_findings:
            existing_title = self._normalize_title(existing.get("title", ""))
            if norm_title == existing_title:
                return True
        return False

    def _build_finding(self, title, source_url, description="", price="",
                       free_status="unknown", relevance_score=0.0,
                       category="general", filename=None):
        """Build a finding dict ready for database insertion."""
        return {
            "source_url": source_url,
            "title": title,
            "description": description,
            "price": price,
            "free_status": free_status,
            "date_discovered": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
            "relevance_score": relevance_score,
            "category": category,
            "filename": filename,
        }

    def fetch_page(self, url, params=None, timeout=30):
        """Fetch a page with error handling."""
        try:
            response = self.session.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response.text
        except requests.RequestException as e:
            print(f"Error fetching {url}: {e}")
            return None