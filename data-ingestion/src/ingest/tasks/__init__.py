"""Provider-agnostic Celery task entry points.

Tasks accept ``provider_name`` so the beat schedule can fan out the same
task to multiple providers as more adapters arrive.
"""
