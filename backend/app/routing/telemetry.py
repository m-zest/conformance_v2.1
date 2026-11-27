"""conformance.route.* attributes for the interaction span."""
from __future__ import annotations

from typing import Any


def span_attributes(row: Any) -> dict[str, Any]:
    """Attributes from the route_* columns of a recorded request. Empty when it was not routed."""
    if not getattr(row, "route_mode", None):
        return {}
    attrs: dict[str, Any] = {"conformance.route.mode": row.route_mode, "conformance.route.reason": row.route_reason,
                             "conformance.route.alias": row.route_alias,
                             "conformance.route.tier": row.route_tier or "pinned",
                             "conformance.route.tau": float(row.route_tau),
                             "conformance.route.escalations": int(row.route_escalations or 0),
                             "conformance.route.ms": float(row.route_ms or 0.0)}
    if row.route_requested_model:
        attrs["conformance.route.requested_model"] = row.route_requested_model
    if row.route_answered_tier:
        attrs["conformance.route.answered_tier"] = row.route_answered_tier
    for column, name in (("route_p_success", "p_success"), ("route_cost_usd", "cost_usd"),
                         ("route_baseline_cost_usd", "baseline_cost_usd"), ("route_saved_usd", "saved_usd")):
        value = getattr(row, column, None)
        if value is not None:
            attrs[f"conformance.route.{name}"] = float(value)
    return attrs
