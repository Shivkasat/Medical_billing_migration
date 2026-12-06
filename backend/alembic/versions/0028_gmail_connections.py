"""Gmail OAuth connections and submission reservations."""

from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("notification_logs", sa.Column("next_attempt_at", sa.DateTime(timezone=True)))
    op.add_column("notification_logs", sa.Column("gmail_source", sa.String(12)))
    op.create_table("gmail_policies",
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("settings_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "gmail_connections",
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("address", sa.String(254), nullable=False),
        sa.Column("refresh_ciphertext", sa.Text()),
        sa.Column("auto_invoice", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "gmail_authorizations",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("tenant_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("verifier_ciphertext", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_gmail_authorizations_client_id", "gmail_authorizations", ["client_id"])
    op.create_table(
        "gmail_submissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("request_id", sa.String(160), nullable=False),
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("provider_id", sa.String(120)),
        sa.UniqueConstraint("client_id", "request_id", name="uq_gmail_submission_client_request"),
    )
    op.create_index("ix_gmail_submission_account_time", "gmail_submissions", ["subject", "reserved_at"])


def downgrade():
    op.drop_table("gmail_submissions")
    op.drop_table("gmail_authorizations")
    op.drop_table("gmail_connections")
    op.drop_table("gmail_policies")
    op.drop_column("notification_logs", "next_attempt_at")
    op.drop_column("notification_logs", "gmail_source")
