"""initial schema: tenants, widgets, submissions, jobs, runtime_flags

Revision ID: 0001
Revises:
Create Date: 2026-11-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("api_key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", TS, nullable=False),
    )

    op.create_table(
        "widgets",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("tenant_id", sa.String(40), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("fields", sa.JSON, nullable=False),
        sa.Column("button_text", sa.String(40), nullable=False),
        sa.Column("display", sa.JSON, nullable=False),
        sa.Column("allowed_origins", sa.JSON, nullable=False),
        sa.Column("notify_email", sa.String(254), nullable=True),
        sa.Column("webhook_url", sa.String(500), nullable=True),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("config_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("spam_blocked", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_widgets_tenant_id", "widgets", ["tenant_id"])

    op.create_table(
        "submissions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("widget_id", sa.String(40), sa.ForeignKey("widgets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tenant_id", sa.String(40), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("ip_hash", sa.String(64), nullable=False),
        sa.Column("country", sa.String(80), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("city", sa.String(120), nullable=True),
        sa.Column("geo_provider", sa.String(40), nullable=True),
        sa.Column("origin", sa.String(300), nullable=True),
        sa.Column("user_agent", sa.String(300), nullable=True),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("widget_id", "idempotency_key", name="uq_submission_idem"),
    )
    op.create_index("ix_submissions_tenant_created", "submissions", ["tenant_id", "created_at"])
    op.create_index("ix_submissions_widget_created", "submissions", ["widget_id", "created_at"])

    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column(
            "submission_id", sa.String(36), sa.ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("tenant_id", sa.String(40), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="3"),
        sa.Column("next_run_at", TS, nullable=False),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("kind", "submission_id", name="uq_job_kind_submission"),
    )
    op.create_index("ix_jobs_status_next_run", "jobs", ["status", "next_run_at"])
    op.create_index("ix_jobs_tenant_id", "jobs", ["tenant_id"])

    op.create_table(
        "runtime_flags",
        sa.Column("key", sa.String(60), primary_key=True),
        sa.Column("value", sa.String(60), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("runtime_flags")
    op.drop_index("ix_jobs_tenant_id", "jobs")
    op.drop_index("ix_jobs_status_next_run", "jobs")
    op.drop_table("jobs")
    op.drop_index("ix_submissions_widget_created", "submissions")
    op.drop_index("ix_submissions_tenant_created", "submissions")
    op.drop_table("submissions")
    op.drop_index("ix_widgets_tenant_id", "widgets")
    op.drop_table("widgets")
    op.drop_table("tenants")
