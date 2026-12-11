"""Azure Functions v2 ASGI parity wrapper for LabBridge FastAPI backend.

Deploy with:
    func azure functionapp publish <your-labbridge-app>
Requires `azure-functions` in Azure runtime requirements.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Ensure backend/ is importable when deployed from repository root
BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("LABBRIDGE_PROVIDER_MODE", "sovereign")
os.environ.setdefault("LABBRIDGE_DATABASE_URL", "sqlite:////tmp/labbridge.db")

from app.main import create_app  # noqa: E402

fastapi_app = create_app()

try:
    import azure.functions as func

    app = func.AsgiFunctionApp(
        app=fastapi_app,
        http_auth_level=func.AuthLevel.ANONYMOUS,
    )
except ImportError:
    # Allows local syntax/unit verification without azure-functions installed.
    app = fastapi_app
