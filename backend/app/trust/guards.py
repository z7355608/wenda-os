from typing import Any, Dict, List, Optional


class CostGuard:
    def check(self, max_cost: Optional[float], estimated_cost: Optional[float]) -> Dict[str, Any]:
        if max_cost is None or estimated_cost is None:
            return {"decision": "allow", "reason": "cost_not_enforced"}
        if estimated_cost > max_cost:
            return {
                "decision": "block",
                "reason": "estimated cost %.6f exceeds max cost %.6f" % (estimated_cost, max_cost),
            }
        return {"decision": "allow", "reason": "within_budget"}


class DataAccessPolicy:
    def check(self, resource: str, workspace_id: str, project_id: str) -> Dict[str, Any]:
        if resource.startswith("data/") or resource.startswith(".git/"):
            return {"decision": "block", "reason": "resource is outside public local sandbox"}
        return {
            "decision": "allow",
            "reason": "local scope",
            "workspace_id": workspace_id,
            "project_id": project_id,
        }


class ApprovalPolicyEngine:
    def check(self, permission_level: Optional[str], caller: str = "public_api") -> Dict[str, Any]:
        if permission_level == "dangerous":
            return {"decision": "block", "reason": "dangerous tool is blocked"}
        if permission_level in {"restricted", "internal"} and caller == "public_api":
            return {"decision": "require_approval", "reason": "restricted/internal tool requires approval"}
        return {"decision": "allow", "reason": "permission level accepted"}


def unique_flags(flags: List[str]) -> List[str]:
    seen = set()
    result = []
    for flag in flags:
        if flag not in seen:
            seen.add(flag)
            result.append(flag)
    return result
