"""The ranking nudge both delivery paths apply to a stored lesson boost.

A stored boost runs from 0 to 3. The hook turns that into a small factor so
relevance still decides which lesson is injected. Search used to multiply by
the raw boost, so a floor of 0 dropped the lesson from ``rag_search`` while
the hook still showed it, and a boost of 3 could drown the lexical score.
"""

from __future__ import annotations

DEFAULT_BOOST = 1.0
BOOST_INFLUENCE = 0.1
BOOST_FACTOR_RANGE = (0.8, 1.2)


def bounded_boost_factor(boost: float) -> float:
    """Map a stored boost onto the hook's bounded ranking nudge."""
    try:
        value = float(boost)
    except (TypeError, ValueError):
        value = DEFAULT_BOOST
    low, high = BOOST_FACTOR_RANGE
    return min(max(1.0 + BOOST_INFLUENCE * (value - DEFAULT_BOOST), low), high)
