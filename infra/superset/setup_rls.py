"""Row-level security in Superset: a "Manhattan Analyst" role that only sees Manhattan pickups.

Idempotent. Run from the repo root:
    docker compose exec -T superset python - < infra/superset/setup_rls.py
Creates the role, gives it read access to the certified analytics datasets, attaches an RLS
filter (pickup_borough = 'Manhattan') to analytics.trips, and creates a demo user with the
role plus Gamma (view-only). The demo password is printed once, or set RLS_DEMO_PASSWORD.
"""
import os
import secrets

from superset.app import create_app

app = create_app()
with app.app_context():
    from superset import db, security_manager as sm
    from superset.connectors.sqla.models import RowLevelSecurityFilter, SqlaTable
    from superset.utils.core import RowLevelSecurityFilterType

    ROLE, USER, RLS = "Manhattan Analyst", "manhattan_analyst", "Manhattan pickups only"

    role = sm.find_role(ROLE) or sm.add_role(ROLE)
    tables = db.session.query(SqlaTable).filter(SqlaTable.schema == "analytics").all()
    for t in tables:
        sm.add_permission_role(role, sm.add_permission_view_menu("datasource_access", t.get_perm()))
    trips = next(t for t in tables if t.table_name == "trips")

    f = db.session.query(RowLevelSecurityFilter).filter_by(name=RLS).one_or_none() or RowLevelSecurityFilter(name=RLS)
    f.filter_type = RowLevelSecurityFilterType.REGULAR
    f.clause = "pickup_borough = 'Manhattan'"
    f.group_key = "borough"
    f.description = "Borough-scoped access: users with the Manhattan Analyst role only see trips picked up in Manhattan."
    f.roles = [role]
    f.tables = [trips]
    db.session.add(f)

    gamma = sm.find_role("Gamma")
    user = sm.find_user(username=USER)
    pw = os.environ.get("RLS_DEMO_PASSWORD")
    if not user:
        pw = pw or secrets.token_hex(8)
        sm.add_user(USER, "Manhattan", "Analyst", "manhattan.analyst@example.local", [gamma, role], password=pw)
        print(f"created user {USER} with password: {pw}")
    else:
        user.roles = [gamma, role]
        if pw:
            sm.reset_password(user.id, pw)
            print(f"reset password for {USER}")
        else:
            print(f"user {USER} already exists (set RLS_DEMO_PASSWORD to reset its password)")
    db.session.commit()
    print(f"RLS OK: role '{ROLE}' on {len(tables)} analytics datasets; filter on analytics.trips: {f.clause}")
