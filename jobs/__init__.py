"""Background job logic. Each module is importable and unit-testable; the
notebook wrappers in ``notebooks/`` only read parameters and call into here."""

__all__ = [
    "checksheet_generation",
    "notify_periodic",
    "tpa_comparison",
    "word_comments",
]
