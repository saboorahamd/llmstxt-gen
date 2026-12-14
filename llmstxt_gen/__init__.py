"""llmstxt-gen: generate an llms.txt file for any website."""

from .core import GenerateError, Page, build_llms_txt, generate

__version__ = "0.1.0"
__all__ = ["GenerateError", "Page", "build_llms_txt", "generate", "__version__"]
