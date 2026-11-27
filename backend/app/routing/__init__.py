"""Routing: send each request to the smallest model tier that can solve it, through LiteLLM.

Optional. Nothing in this package is imported unless ROUTING_ENABLED is true, and a policy routes
only when its routing mode is shadow or enforce. See docs/ROUTING.md.
"""
