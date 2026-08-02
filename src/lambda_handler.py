from src.main import handler  # noqa: F401 — Mangum handler imported from main

# AWS Lambda entry point: handler is already a Mangum(app) instance in main.py.
# SAM / Lambda config: Handler = src.lambda_handler.handler
