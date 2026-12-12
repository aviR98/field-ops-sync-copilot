"""Proactive Slack / Teams Block Kit HITL alerting service."""

from typing import Any

import httpx

from app.logging_config import logger
from app.url_guard import validate_safe_webhook_url


def build_slack_hitl_blocks(
    *,
    tenant_id: str,
    site_code: str,
    event_id: int,
    insight_id: int,
    redacted_notes: str,
    structured_data: dict[str, Any],
    confidence_score: float,
    is_test: bool = False,
) -> dict[str, Any]:
    """Build a Slack Block Kit JSON payload containing strictly redacted incident details."""
    urgency = str(structured_data.get("urgency") or "high").upper()
    category = str(structured_data.get("incident_category") or "incident").replace("_", " ").title()
    impact = structured_data.get("estimated_financial_impact_inr")
    impact_str = f"₹{impact:,.0f}" if isinstance(impact, (int, float)) else "N/A"
    prefix = "[TEST ALERT] " if is_test else ""
    headline = f"{prefix}HITL Escalation ({urgency}) — {site_code} [{tenant_id}]"

    return {
        "text": headline,
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": headline[:150]},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Tenant:*\n`{tenant_id}`"},
                    {"type": "mrkdwn", "text": f"*Site Code:*\n`{site_code}`"},
                    {"type": "mrkdwn", "text": f"*Category / Urgency:*\n{category} ({urgency})"},
                    {
                        "type": "mrkdwn",
                        "text": f"*Est. Impact / Conf:*\n{impact_str} ({confidence_score:.0%})",
                    },
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Redacted Notes (Event #{event_id} / Insight #{insight_id}):*\n"
                        f">{redacted_notes[:400]}"
                    ),
                },
            },
        ],
    }


def maybe_send_hitl_alert(
    webhook_url: str | None,
    *,
    tenant_id: str,
    site_code: str,
    event_id: int,
    insight_id: int,
    redacted_notes: str,
    structured_data: dict[str, Any],
    confidence_score: float,
    financial_threshold_inr: float,
    requires_human_review: bool,
    force_test: bool = False,
) -> bool:
    """Fire a non-blocking Slack Block Kit alert when escalation conditions are met."""
    cleaned_url = (webhook_url or "").strip()
    if not cleaned_url:
        return False

    urgency = str(structured_data.get("urgency") or "").lower()
    impact = structured_data.get("estimated_financial_impact_inr")
    exceeds_threshold = isinstance(impact, (int, float)) and impact > financial_threshold_inr

    if not force_test and not (
        requires_human_review and (urgency == "critical" or exceeds_threshold)
    ):
        return False

    payload = build_slack_hitl_blocks(
        tenant_id=tenant_id,
        site_code=site_code,
        event_id=event_id,
        insight_id=insight_id,
        redacted_notes=redacted_notes,
        structured_data=structured_data,
        confidence_score=confidence_score,
        is_test=force_test,
    )

    try:
        safe_url = validate_safe_webhook_url(cleaned_url)
        resp = httpx.post(
            safe_url,
            json=payload,
            follow_redirects=False,
            timeout=5.0,
        )
        resp.raise_for_status()
        logger.info(
            "Proactive Slack HITL alert delivered",
            extra={
                "event_data": {
                    "tenant_id": tenant_id,
                    "event_id": event_id,
                    "insight_id": insight_id,
                    "is_test": force_test,
                }
            },
        )
        return True
    except Exception as exc:
        logger.warning(
            "Slack HITL alert failed (non-blocking)",
            extra={
                "event_data": {
                    "tenant_id": tenant_id,
                    "event_id": event_id,
                    "error_type": type(exc).__name__,
                }
            },
        )
        return False
