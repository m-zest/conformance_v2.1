"""Sustainability: energy use and location-based CO2e of the AI traffic Conformance records.

Every figure carries its method: measured (hardware power readings), estimated (EcoLogits, a published
method, as a low-high range), company-provided (an installation's own figures) or not estimable.
Nothing is filled in by guessing. See docs/SUSTAINABILITY.md.
"""

METHODS = ("measured", "estimated", "company_provided", "not_estimable")
