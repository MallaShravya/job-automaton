from scrapers.hn import HNScraper
from scrapers.linkedin import LinkedInScraper

# Wellfound and ATS take config, so main.py constructs them directly.
ALL_SCRAPERS = [HNScraper, LinkedInScraper]
