"""model results, corrections, muzzle templates and identity queries"""
from alembic import op
import sqlalchemy as sa
revision = "b4c5d6e7f809"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None

def upgrade():
    with op.batch_alter_table("recording_sessions") as b:
        b.add_column(sa.Column("identity_mode", sa.String(10), nullable=True))
    with op.batch_alter_table("recording_sessions") as b:
        b.drop_constraint(op.f("ck_recording_sessions_recording_purpose"), type_="check")
        b.create_check_constraint(op.f("ck_recording_sessions_recording_purpose"), "purpose IN ('mobility','identity','health','insurance','body_condition')")
    op.create_table("model_versions", sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("name",sa.String(100),nullable=False),sa.Column("version",sa.String(40),nullable=False),sa.Column("sha256",sa.String(64),nullable=False),sa.Column("licence",sa.String(120)),sa.Column("card_path",sa.String(255)),sa.Column("metrics",sa.JSON()),sa.Column("status",sa.String(10),nullable=False),sa.Column("registered_at",sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint("name","version","sha256",name="uq_model_version_identity"))
    op.create_table("model_runs",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("recording_id",sa.Uuid(),sa.ForeignKey("recording_sessions.id",ondelete="CASCADE"),nullable=False),sa.Column("media_asset_id",sa.Uuid(),sa.ForeignKey("media_assets.id",ondelete="CASCADE"),nullable=False),sa.Column("model_version_id",sa.Uuid(),sa.ForeignKey("model_versions.id",ondelete="SET NULL")),sa.Column("task",sa.String(32),nullable=False),sa.Column("status",sa.String(16),nullable=False),sa.Column("quality",sa.JSON(),nullable=False),sa.Column("output",sa.JSON()),sa.Column("uncertainty",sa.JSON()),sa.Column("failure_reason",sa.String(200)),sa.Column("timing_ms",sa.Integer()),sa.Column("job_id",sa.Uuid(),sa.ForeignKey("processing_jobs.id",ondelete="CASCADE"),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint("job_id","media_asset_id","task",name="uq_model_run_job_asset_task"))
    op.create_index("ix_model_runs_recording_id","model_runs",["recording_id"]); op.create_index("ix_model_runs_media_asset_id","model_runs",["media_asset_id"]); op.create_index("ix_model_runs_task","model_runs",["task"]); op.create_index("ix_model_runs_job_id","model_runs",["job_id"])
    op.create_table("model_corrections",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("run_id",sa.Uuid(),sa.ForeignKey("model_runs.id",ondelete="CASCADE"),nullable=False),sa.Column("reviewer_id",sa.Uuid(),sa.ForeignKey("users.id"),nullable=False),sa.Column("value",sa.JSON(),nullable=False),sa.Column("note",sa.Text(),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),); op.create_index("ix_model_corrections_run_id","model_corrections",["run_id"])
    op.create_table("muzzle_templates",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("animal_id",sa.Uuid(),sa.ForeignKey("animals.id",ondelete="CASCADE"),nullable=False),sa.Column("media_asset_id",sa.Uuid(),sa.ForeignKey("media_assets.id",ondelete="CASCADE"),nullable=False),sa.Column("model_version_id",sa.Uuid(),sa.ForeignKey("model_versions.id",ondelete="SET NULL")),sa.Column("embedding",sa.JSON(),nullable=False),sa.Column("quality",sa.JSON(),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint("media_asset_id",name="uq_muzzle_template_asset")); op.create_index("ix_muzzle_templates_animal_id","muzzle_templates",["animal_id"])
    op.create_table("identity_queries",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("run_id",sa.Uuid(),sa.ForeignKey("model_runs.id",ondelete="CASCADE"),nullable=False,unique=True),sa.Column("status",sa.String(40),nullable=False),sa.Column("candidates",sa.JSON(),nullable=False),sa.Column("gallery_scope",sa.JSON(),nullable=False),sa.Column("thresholds",sa.JSON(),nullable=False),sa.Column("decision",sa.String(16),nullable=False),sa.Column("decision_by",sa.Uuid(),sa.ForeignKey("users.id")),sa.Column("decision_note",sa.Text()),sa.Column("decided_at",sa.DateTime(timezone=True)))

def downgrade():
    op.drop_table("identity_queries"); op.drop_index("ix_muzzle_templates_animal_id",table_name="muzzle_templates"); op.drop_table("muzzle_templates"); op.drop_index("ix_model_corrections_run_id",table_name="model_corrections"); op.drop_table("model_corrections")
    for i in ("ix_model_runs_job_id","ix_model_runs_task","ix_model_runs_media_asset_id","ix_model_runs_recording_id"): op.drop_index(i,table_name="model_runs")
    op.drop_table("model_runs"); op.drop_table("model_versions")
    with op.batch_alter_table("recording_sessions") as b:
        b.drop_constraint(op.f("ck_recording_sessions_recording_purpose"),type_="check"); b.create_check_constraint(op.f("ck_recording_sessions_recording_purpose"),"purpose IN ('mobility','identity','health','insurance')"); b.drop_column("identity_mode")
