"""ASGI entry point: `uvicorn dga_demo.main:app`."""

from dga_demo.app import create_app

app = create_app()
