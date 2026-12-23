"""One small client for all language models. See DESIGN.md section 9.5.

`models.py` lists the models with their limits and prices, `limits.py` counts what was used,
`wire.py` knows the HTTP format, and `client.py` picks a model and falls back to the next.
"""
