"""Lean Owner & Action Recommendation Engine (read-only POC).

Five capabilities only: M1 ownership, M2 playbooks, M3 prioritized recommendations,
M4 optional log, M5 outcome measurement. No ticketing.
"""
from .recommend import build_brand_recommendations, render_recommendation_cards

__all__ = [
    "build_brand_recommendations",
    "render_recommendation_cards",
]
