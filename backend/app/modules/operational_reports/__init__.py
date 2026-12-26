"""Operational reports module public exports (B07)."""

from app.modules.operational_reports.service import (
    instructor_pay_report,
    operational_metrics,
)

__all__ = ["instructor_pay_report", "operational_metrics"]
