"""Failure boundary for a single model evidence/governance command.

Commands retain their existing explicit commit points. Never retry a write:
an unavailable commit acknowledgement may already represent committed data.
"""
from functools import wraps

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm.exc import StaleDataError


class ModelGovernanceUnavailableError(RuntimeError):
    pass


def model_governance_command(method):
    @wraps(method)
    def execute(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            # Local import avoids a repository/transaction-helper cycle.
            from backend.repository import ConcurrentUpdateError
            raise ConcurrentUpdateError("模型治理状态发生并发冲突，请刷新后重试") from exc
        except SQLAlchemyError as exc:
            self.session.rollback()
            raise ModelGovernanceUnavailableError(
                "模型治理服务暂不可用，提交结果可能不确定；请先核对当前状态与审计，再决定是否重新操作"
            ) from exc
        except Exception:
            self.session.rollback()
            raise
    return execute
