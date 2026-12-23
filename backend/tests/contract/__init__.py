"""What any outside assistant can rely on, tested from the outside.

    uv run pytest tests/contract                        against a local server, also in CI
    uv run pytest tests/contract --api https://HOST     against a deployment
    ... --wait-for-expiry                               also waits ten minutes for one case

The tests know the address, the MCP protocol and the dataset files. They use nothing from
`app`, so a mistake in our own rules cannot hide itself here.
"""
