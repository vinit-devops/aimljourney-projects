"""Every permission decision in one module, so it can be read, tested and changed in one place."""

from .contracts import Refund
from .ports import Order, Ruling, StoredRun, User

PERMISSIONS = {
    "support": {"answers.ask", "actions.request"},
    "approver": {"answers.ask", "actions.decide"},
    "auditor": {"audit.read"},
}
APPROVAL_ABOVE = 50_00
NEVER_ABOVE = 500_00


class RolePolicy:
    def can(self, user: User, permission: str) -> Ruling:
        if any(permission in PERMISSIONS.get(role, set()) for role in user.roles):
            return Ruling("allow", permission)
        return Ruling("deny", f"{permission} is not allowed for this user")

    def refund(self, user: User, order: Order | None, refund: Refund) -> Ruling:
        # Another tenant's order gets the same answer as a missing one, so nothing leaks.
        if order is None or order.tenant != user.tenant:
            return Ruling("deny", "order not found")
        if refund.amount_cents > order.paid_cents:
            return Ruling("deny", "the refund is larger than the payment")
        if refund.amount_cents > NEVER_ABOVE:
            return Ruling("deny", "refunds this large are handled by the finance team")
        if refund.amount_cents > APPROVAL_ABOVE:
            return Ruling("needs_approval", "refunds above 50.00 need a second person")
        return Ruling("allow", "small refund")

    def approval(self, approver: User, stored: StoredRun) -> Ruling:
        if approver.id == stored.requested_by:
            return Ruling("deny", "the requester cannot approve their own action")
        return self.can(approver, "actions.decide")
