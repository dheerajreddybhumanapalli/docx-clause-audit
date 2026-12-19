"""In-app chat for the single-contract review.

One Azure OpenAI deployment answers questions about an uploaded agreement. The
document is split into chunks so a long contract still fits the context window;
each chunk is asked separately and the surviving answers are merged.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from core.config import Settings

logger = logging.getLogger(__name__)

CHUNK_SIZE = 320_000
MAX_ANSWER_TOKENS = 1_600
NOT_RELEVANT = "not relevant"

SUMMARY_PROMPT = (
    "You summarise contracts. In one short sentence, state the document type, "
    "the parties, and the start and end date. Use only facts from the document. "
    "If a fact is missing, omit it. Do not add a heading or preamble."
)

CHUNK_PROMPT = (
    "You are a legal expert answering a question about one part of a contract. "
    "Answer only if the answer is present in this part. If it is not, reply "
    "exactly: Not relevant. Be concise and quote clause numbers when present."
)

MERGE_PROMPT = (
    "You are a legal expert. Combine the partial answers below into one answer. "
    "Remove duplicates, keep the important clauses and clause numbers, and keep "
    "the structure. Do not invent anything that is not in the partial answers."
)

JAPANESE_INSTRUCTION = "Write the final answer in Japanese."


class ChatError(RuntimeError):
    """The language model could not be reached or returned nothing usable."""


def _create_client(settings: Settings):
    from openai import AzureOpenAI

    return AzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        api_key=settings.azure_openai_api_key,
        api_version=settings.azure_openai_api_version,
    )


def _complete(
    client,
    deployment: str,
    messages: Sequence[dict[str, str]],
    *,
    max_tokens: int = MAX_ANSWER_TOKENS,
) -> str:
    try:
        response = client.chat.completions.create(
            model=deployment,
            messages=list(messages),
            max_tokens=max_tokens,
            temperature=0,
        )
    except Exception as exc:  # network/SDK errors
        raise ChatError(f"the language model call failed: {exc}") from exc
    choices = getattr(response, "choices", None) or []
    if not choices:
        raise ChatError("the language model returned no choices")
    content = getattr(choices[0].message, "content", None)
    return (content or "").strip()


def chunk_text(text: str, size: int = CHUNK_SIZE) -> list[str]:
    """Split ``text`` into consecutive chunks of at most ``size`` characters."""
    if size <= 0:
        raise ValueError("size must be positive")
    return [text[start : start + size] for start in range(0, len(text), size)] or [""]


def summary_headline(
    document_text: str,
    settings: Settings,
    lang: str = "ja",
    *,
    client=None,
) -> str:
    """A one-line summary: document type, parties, start and end date."""
    if not document_text.strip():
        return ""
    client = client or _create_client(settings)
    instruction = SUMMARY_PROMPT
    if lang == "ja":
        instruction += " " + JAPANESE_INSTRUCTION
    answer = _complete(
        client,
        settings.azure_openai_deployment,
        [
            {"role": "system", "content": instruction},
            {"role": "user", "content": document_text[:CHUNK_SIZE]},
        ],
        max_tokens=300,
    )
    return " ".join(answer.split())


def query_llm(
    query: str,
    document_text: str,
    settings: Settings,
    lang: str = "ja",
    *,
    client=None,
    chunk_size: int = CHUNK_SIZE,
) -> str:
    """Answer ``query`` from ``document_text``; empty string when irrelevant."""
    if not document_text.strip():
        return ""
    client = client or _create_client(settings)
    deployment = settings.azure_openai_deployment
    answers: list[str] = []
    for index, chunk in enumerate(chunk_text(document_text, chunk_size), start=1):
        try:
            answer = _complete(
                client,
                deployment,
                [
                    {"role": "system", "content": CHUNK_PROMPT},
                    {
                        "role": "user",
                        "content": f"Question: {query}\n\nContract part {index}:\n{chunk}",
                    },
                ],
            )
        except ChatError as exc:
            logger.warning("chunk %s failed and was skipped: %s", index, exc)
            continue
        if answer and NOT_RELEVANT not in answer.casefold():
            answers.append(answer)
    if not answers:
        return ""
    merged = "\n\n".join(answers)
    if len(answers) == 1:
        partial = answers[0]
    else:
        partial = _complete(
            client,
            deployment,
            [
                {"role": "system", "content": MERGE_PROMPT},
                {"role": "user", "content": f"Question: {query}\n\nPartial answers:\n{merged}"},
            ],
        )
    if lang == "ja":
        partial = _complete(
            client,
            deployment,
            [
                {
                    "role": "system",
                    "content": "Translate the answer into natural business Japanese. "
                    "Keep clause numbers and structure. Output only the translation.",
                },
                {"role": "user", "content": partial},
            ],
        )
    return partial.strip()
