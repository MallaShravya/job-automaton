from abc import ABC, abstractmethod
from db import Job


class BaseScraper(ABC):
    name: str = "base"

    @abstractmethod
    def scrape(self) -> list[Job]:
        """Scrape jobs from the source. Returns list of Job objects."""
        ...
