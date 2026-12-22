"""What an AI agent asks of the open dataset: describe it, draw a plot, compare groups, show a field.

A feature with no page. Each question is one module here and one ``agent.*`` service in ``features/registry.py``, taking
``ctx`` and a params object from ``agent.protocol`` and returning plain data; ``allwell_agent.py`` reaches them through
``ctx.features.query``, so a build without this feature answers a sentence rather than an ``ImportError``.
"""
