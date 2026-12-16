class PermissionManager:
    """Minimal phase-1 permission facade."""

    def check_permission(self, actor: str, action: str, resource: str) -> bool:
        if action.startswith("dangerous."):
            return False
        if action == "tool.invoke" or action.startswith("tool.invoke."):
            # The executor supplies the level from its registered card, never
            # from request data. Missing levels and new levels fail closed.
            if action == "tool.invoke.internal":
                return actor in {"loop_engine", "kernel"}
            return action == "tool.invoke.safe"
        return True
