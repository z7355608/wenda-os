from backend.app.tools.tool_spec import phase1_tool_specs


def memory_tool_names() -> list:
    return [name for name in phase1_tool_specs() if "record" in name]
