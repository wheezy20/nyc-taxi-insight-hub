import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]
SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://{os.environ['SUPERSET_DB_USER']}:{os.environ['SUPERSET_DB_PASSWORD']}"
    "@postgres:5432/superset"
)

# No Redis on a 16GB laptop: simple in-process cache
CACHE_CONFIG = {"CACHE_TYPE": "SimpleCache", "CACHE_DEFAULT_TIMEOUT": 300}
DATA_CACHE_CONFIG = CACHE_CONFIG

FEATURE_FLAGS = {
    "DASHBOARD_CROSS_FILTERS": True,
    "DASHBOARD_NATIVE_FILTERS": True,
    "ENABLE_TEMPLATE_PROCESSING": True,
    "DRILL_TO_DETAIL": True,      # right-click a chart -> see the underlying trips
    "DRILL_BY": True,             # right-click -> drill by zone / hour / payment type
    "TAGGING_SYSTEM": True,
}

# Allow the AI app to call the REST API with a JWT (Q8)
WTF_CSRF_ENABLED = True
WTF_CSRF_EXEMPT_LIST = ["superset.views.core.log", "superset.charts.api.*", "superset.dashboards.api.*"]
ROW_LIMIT = 50000
