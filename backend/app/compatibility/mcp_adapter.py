from backend.app.schemas.compatibility import CompatibilityAdapter


def mcp_adapter_placeholder() -> CompatibilityAdapter:
    return CompatibilityAdapter(
        name="mcp", kind="tool_protocol", protocol="mcp", status="placeholder",
        can_execute=False, notes="Phase 1 does not perform real MCP network calls",
    )


def mcp_adapter_card() -> CompatibilityAdapter:
    return CompatibilityAdapter(
        name="MCP Local Adapter",
        kind="tool_protocol",
        protocol="mcp",
        status="implemented",
        can_execute=True,
        notes="Local HTTP MCP-compatible resources and safe tool calls.",
    )
