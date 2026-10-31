"""Normalized inference backend interfaces."""

from .base import BackendResult, InferenceBackend
from .openai_stream import OpenAIStreamingBackend

__all__ = ["BackendResult", "InferenceBackend", "OpenAIStreamingBackend"]
