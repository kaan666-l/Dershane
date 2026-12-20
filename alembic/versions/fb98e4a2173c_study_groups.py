"""Add group rosters and enforce tenant policies for study data."""
from alembic import op

revision = "fb98e4a2173c"
down_revision = "8ac2fb431be9"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE study_sessions
          ALTER COLUMN student_id DROP NOT NULL,
          ADD COLUMN group_member_id uuid,
          ADD CONSTRAINT ck_study_target CHECK (num_nonnulls(student_id, group_member_id) = 1),
          ADD CONSTRAINT uq_session_tenant_id UNIQUE (tenant_id, id)
    """)
    op.execute("""
        CREATE TABLE study_session_students (
            tenant_id uuid NOT NULL,
            session_id uuid NOT NULL,
            student_id uuid NOT NULL,
            attendance_status varchar(7) CHECK (attendance_status IN ('present','late','absent','excused')),
            attendance_note varchar(500),
            PRIMARY KEY (tenant_id, session_id, student_id),
            FOREIGN KEY (tenant_id, session_id) REFERENCES study_sessions(tenant_id,id) ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, student_id) REFERENCES users(tenant_id,id) ON DELETE RESTRICT
        )
    """)
    op.create_index("ix_study_member_student", "study_session_students", ["tenant_id", "student_id"])
    # A group must reference one of its own members by transaction end.
    op.execute("""
        ALTER TABLE study_sessions ADD CONSTRAINT fk_required_study_member
        FOREIGN KEY (tenant_id, id, group_member_id)
        REFERENCES study_session_students(tenant_id, session_id, student_id)
        DEFERRABLE INITIALLY DEFERRED
    """)
    for table in ("study_sessions", "study_session_students"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY study_tenant ON {table}
            USING (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
        """)


def downgrade():
    # Abort before dropping data if group sessions cannot be represented.
    op.execute("ALTER TABLE study_sessions ALTER COLUMN student_id SET NOT NULL")
    op.execute("DROP POLICY study_tenant ON study_sessions")
    op.execute("ALTER TABLE study_sessions NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE study_sessions DISABLE ROW LEVEL SECURITY")
    op.drop_constraint("fk_required_study_member", "study_sessions")
    op.drop_table("study_session_students")
    op.drop_constraint("uq_session_tenant_id", "study_sessions")
    op.drop_constraint("ck_study_target", "study_sessions")
    op.drop_column("study_sessions", "group_member_id")
