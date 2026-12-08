"""FastAPI dependency: the LLM gateway of the running application."""

from fastapi import Request

from app.ai.llm.gateway import LLMGateway


def get_llm(request: Request) -> LLMGateway:
    return request.app.state.llm
