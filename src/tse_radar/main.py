from fastapi import FastAPI

from tse_radar.api.routes.health import router as health_router
from tse_radar.config import get_settings
from tse_radar.logging_config import configure_logging

configure_logging(get_settings().log_level)

app = FastAPI(title="TSE Radar AI", version="0.1.0")
app.include_router(health_router)
