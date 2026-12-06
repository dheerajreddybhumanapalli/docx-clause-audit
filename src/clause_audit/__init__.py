"""Clause-level audit of Japanese healthcare-outsourcing agreements.

The package is deliberately staged, mirroring the production job:

    extract  -> checksheet document becomes 75 items
    docmodel -> TPA .docx becomes articles, keeping run anchors
    review   -> bidirectional review (checksheet -> contract, contract -> checksheet)
    classify -> missing / altered / contradictory, with evidence
    inject   -> findings become inline Word comments
    score    -> measured accuracy against hand-authored ground truth
"""

__version__ = "0.1.0"
