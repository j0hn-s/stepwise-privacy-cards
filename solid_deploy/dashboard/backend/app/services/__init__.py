"""Services — adapters from the FastAPI route layer into flta_eval.

Each service exposes a small, dependency-injection-friendly class.
Routes consume services via FastAPI's Depends(); tests inject mock
services through the same Depends mechanism. This keeps the route
classes thin and testable.
"""
