"""Certificate preview workflow prototype (Assessment AUTO-036).

Layers (each one only calls the layer below it):
    entry points (run.py, approve.py, server.py)
        -> pipeline.py (orchestrator)
            -> services/ (pure business logic) + infra/ (logging, state)
                -> mocks/ (fake external connectors)
    models.py holds the typed data objects shared by every layer.
"""
