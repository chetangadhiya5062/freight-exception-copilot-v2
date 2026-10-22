"""Freight Exception Starter - first vertical slice of the
Autonomous Freight Exception & Customs Settlement Platform.

Design rule: AI may interpret and propose; code computes, validates and commits.
Everything in this package is deterministic and runs offline with the Python
standard library only. LLM-based components plug in behind small interfaces
(see tariff_tree.LLMNavigator, which calls models only through modelio).
"""

__version__ = "0.1.0"
