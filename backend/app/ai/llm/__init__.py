"""The gateway to the language model: providers, reliability, redaction and prompts (AD-26 … AD-28).

Infrastructure without tables or endpoints. The other sub-packages use ``gateway.LLMGateway`` and never
talk to a provider themselves.
"""
