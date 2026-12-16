from typing import Any, List, Optional

from backend.app.schemas.trust import TrustAuditRecord, TrustCheckRequest, TrustCheckResult, TrustPolicy
from backend.app.trust.guards import ApprovalPolicyEngine, CostGuard, DataAccessPolicy, unique_flags
from backend.app.trust.output_pollution import ToolOutputPollutionChecker
from backend.app.trust.prompt_injection import PromptInjectionDetector
from backend.app.trust.secret_redactor import SecretRedactor


def default_trust_policies() -> List[TrustPolicy]:
    return [
        TrustPolicy(policy_id="trust_secret_redaction", name="Secret redaction", description="Redact obvious secrets from trust inputs and outputs."),
        TrustPolicy(policy_id="trust_prompt_injection", name="Prompt injection detector", description="Flag obvious prompt-injection attempts.", default_decision="flag"),
        TrustPolicy(policy_id="trust_tool_output_pollution", name="Tool output pollution checker", description="Flag tool outputs that try to alter runtime policy.", default_decision="flag"),
        TrustPolicy(policy_id="trust_cost_guard", name="Cost guard", description="Block when explicit estimated cost exceeds max cost."),
        TrustPolicy(policy_id="trust_data_access_policy", name="Data access policy", description="Deny obvious private paths outside sandbox defaults."),
        TrustPolicy(policy_id="trust_approval_policy", name="Approval policy engine", description="Dangerous tools are blocked; restricted public tools require approval."),
    ]


class TrustService:
    def __init__(self, state: Any) -> None:
        self.state = state
        self.secret_redactor = SecretRedactor()
        self.prompt_injection_detector = PromptInjectionDetector()
        self.output_pollution_checker = ToolOutputPollutionChecker()
        self.cost_guard = CostGuard()
        self.data_access_policy = DataAccessPolicy()
        self.approval_policy = ApprovalPolicyEngine()

    def check(self, request: TrustCheckRequest, tool_invocation_id: Optional[str] = None) -> TrustCheckResult:
        redacted_input = self.secret_redactor.redact(request.input)
        redacted_output = self.secret_redactor.redact(request.output)
        risk_flags: List[str] = []
        if self.secret_redactor.has_secret(request.input) or self.secret_redactor.has_secret(request.output):
            risk_flags.append("secret_redacted")
        risk_flags.extend(self.prompt_injection_detector.detect(request.input))
        risk_flags.extend(self.output_pollution_checker.detect(request.output))

        cost_decision = self.cost_guard.check(request.max_cost, request.estimated_cost)
        data_decision = self.data_access_policy.check(request.resource, request.workspace_id, request.project_id)
        approval_decision = self.approval_policy.check(request.permission_level, request.actor)

        decisions = {
            "cost_guard": cost_decision,
            "data_access_policy": data_decision,
            "approval_policy": approval_decision,
        }
        blocked_reason = None
        requires_approval = approval_decision["decision"] == "require_approval"
        for decision in (cost_decision, data_decision, approval_decision):
            if decision["decision"] == "block":
                blocked_reason = decision["reason"]
                break

        audit = TrustAuditRecord(
            run_id=request.run_id,
            goal_id=request.goal_id,
            tool_invocation_id=tool_invocation_id,
            actor=request.actor,
            action=request.action,
            resource=request.resource,
            allowed=blocked_reason is None,
            requires_approval=requires_approval,
            blocked_reason=blocked_reason,
            risk_flags=unique_flags(risk_flags),
            redacted_input=redacted_input,
            redacted_output=redacted_output,
            policy_decisions=decisions,
            workspace_id=request.workspace_id,
            project_id=request.project_id,
            created_by_user_id=request.created_by_user_id,
        )
        self.state.add_trust_audit(audit)
        return TrustCheckResult(
            allowed=audit.allowed,
            requires_approval=audit.requires_approval,
            blocked_reason=audit.blocked_reason,
            risk_flags=audit.risk_flags,
            redacted_input=audit.redacted_input,
            redacted_output=audit.redacted_output,
            policy_decisions=audit.policy_decisions,
            audit_record_id=audit.audit_record_id,
        )
