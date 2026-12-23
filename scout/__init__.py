"""Scout: a home-search agent that runs on the user's own machine.

Two independent halves, linked only by the database:

- ``scout.search`` collects, filters and scores listings, in a loop;
- ``scout.dashboard`` shows them and records the user's criteria and choices.

They never import each other. See docs/architecture.md.
"""

__version__ = "0.1.0"
