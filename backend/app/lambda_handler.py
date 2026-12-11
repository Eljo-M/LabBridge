"""AWS Lambda ASGI entrypoint for LabBridge (used by deploy/aws/template.yaml)."""

from __future__ import annotations

from app.main import app

try:
    from mangum import Mangum

    handler = Mangum(app, lifespan="off")
except ImportError:
    def handler(event, context):  # type: ignore[no-untyped-def]
        raise RuntimeError(
            "Install 'mangum' in the Lambda deployment bundle to invoke via AWS API Gateway."
        )
