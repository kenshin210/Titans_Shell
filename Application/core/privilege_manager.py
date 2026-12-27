"""Who may use the administrator jobs of Titans, and the log of their use.

This only decides and records. The jobs themselves are started by
Application.core.admin_helper.
"""

import grp
import os
import pwd
import uuid
from typing import Optional, Tuple

from Application.core import admin_helper
from Application.core.privilege_audit import PrivilegeAuditError, PrivilegeAuditLog
from Application.ui.Settings.DebugLogging import log_error


PRIVILEGE_OPERATIONS = {
    "package_check": {
        "minimum_role": "operator",
        "requires_elevation": True,
    },
    "system_update": {
        "minimum_role": "administrator",
        "requires_elevation": True,
    },
    "package_repair": {
        "minimum_role": "administrator",
        "requires_elevation": True,
    },
}


class PrivilegeManager:
    """Role checks and the audit log of administrator jobs."""

    def __init__(self, audit_log=None):
        """Determine the user's role and open an audited session."""
        self.session_id = uuid.uuid4().hex
        self.username = pwd.getpwuid(os.getuid()).pw_name
        self.role = self._current_os_role()
        self.audit_log = audit_log or PrivilegeAuditLog()
        self._session_ended = False
        self._append_audit_event(
            self.session_id, "privilege_session", "started",
        )

    @staticmethod
    def _current_os_role() -> str:
        """Map the current Unix account to the shell's advisory RBAC roles."""
        if os.geteuid() == 0:
            return "administrator"

        group_ids = set(os.getgroups())
        group_ids.add(os.getgid())
        for group_id in group_ids:
            try:
                group_name = grp.getgrgid(group_id).gr_name
            except KeyError:
                continue
            if group_name in {"wheel", "sudo"}:
                return "administrator"
        return "operator"

    @staticmethod
    def _role_allows(role: str, minimum_role: str) -> bool:
        """Return True when the role's rank meets or exceeds the required minimum."""
        role_rank = {"operator": 1, "administrator": 2}
        return role_rank.get(role, 0) >= role_rank[minimum_role]

    def _append_audit_event(self, operation_id, operation, status, **fields):
        """Record a privilege event with session context; return False when it cannot persist."""
        try:
            self.audit_log.append({
                "session_id": self.session_id,
                "operation_id": operation_id,
                "username": self.username,
                "role": self.role,
                "operation": operation,
                "status": status,
                **fields,
            })
        except PrivilegeAuditError as error:
            log_error("Privilege operation audit could not be persisted.", details=str(error))
            return False
        return True

    def check_operation_access(self, operation: str) -> Tuple[bool, str]:
        """Check the operation's role and elevation requirements without auditing."""
        policy = PRIVILEGE_OPERATIONS.get(operation)
        if policy is None:
            return False, "This privileged operation is not registered."
        if not self._role_allows(self.role, policy["minimum_role"]):
            return False, f"Requires the {policy['minimum_role']} role."
        reason = admin_helper.problem() if policy["requires_elevation"] else ""
        return not reason, reason

    def authorize_operation(self, operation: str) -> Tuple[bool, str, Optional[str]]:
        """Authorize a known operation and persist its start before elevation."""
        operation_id = uuid.uuid4().hex
        allowed, reason = self.check_operation_access(operation)
        if not allowed:
            audit_operation = operation if operation in PRIVILEGE_OPERATIONS else "unregistered_operation"
            reason_code = (
                "unregistered_operation" if operation not in PRIVILEGE_OPERATIONS
                else "insufficient_role"
                if not self._role_allows(self.role, PRIVILEGE_OPERATIONS[operation]["minimum_role"])
                else "elevation_unavailable"
            )
            if not self._append_audit_event(
                operation_id, audit_operation, "denied", reason=reason_code,
            ):
                return False, "The operation was denied and its audit event could not be saved.", None
            return False, reason, None

        if not self._append_audit_event(operation_id, operation, "started"):
            return False, "The audit log is unavailable; the operation was not started.", None
        return True, "", operation_id

    def complete_operation(self, operation_id: str, operation: str, status: str, return_code=None):
        """Persist the final outcome for a previously authorized operation."""
        if status not in {"succeeded", "failed", "cancelled"}:
            raise ValueError(f"Unsupported privilege operation status: {status}")
        return self._append_audit_event(
            operation_id,
            operation,
            status,
            return_code=return_code,
        )

    def end_session(self):
        """Record the end of this in-memory privilege session once."""
        if self._session_ended:
            return True
        self._session_ended = True
        return self._append_audit_event(
            self.session_id, "privilege_session", "ended",
        )


# Global singleton instance
_privilege_manager = None


def get_privilege_manager() -> PrivilegeManager:
    """Get or create the global PrivilegeManager instance."""
    global _privilege_manager
    if _privilege_manager is None:
        _privilege_manager = PrivilegeManager()
    return _privilege_manager
