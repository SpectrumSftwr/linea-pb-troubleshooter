"""The single place the embedding model is chosen.

Ingestion and search must use the same model, or query vectors and document vectors
live in different spaces. Both import from here.
"""

from functools import cache

from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
from tokenizers import Tokenizer


@cache
def get_embedding_function() -> ONNXMiniLM_L6_V2:
    """Chroma's default model: all-MiniLM-L6-v2, local ONNX, 384 dims, 256-token input limit.

    Downloads the model (~80MB) to ~/.cache/chroma on first use.
    """
    return ONNXMiniLM_L6_V2()


def embed_query(text: str) -> list[float]:
    """Embed one search query with the same model the chunks were embedded with."""
    return [float(x) for x in get_embedding_function()([text])[0]]


@cache
def _tokenizer() -> Tokenizer:
    # Same tokenizer.json the model uses, but without Chroma's truncation/padding to 256,
    # so we see the true length instead of a capped one
    ef = get_embedding_function()
    ef._download_model_if_not_exists()
    tokenizer = Tokenizer.from_file(
        str(ef.DOWNLOAD_PATH / ef.EXTRACTED_FOLDER_NAME / "tokenizer.json")
    )
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return tokenizer


def count_tokens(text: str) -> int:
    """Exact token count with MiniLM's own WordPiece tokenizer, including [CLS]/[SEP].

    The chunker relies on this to guarantee nothing passes the 256-token limit and
    gets silently cut off by the model.
    """
    return len(_tokenizer().encode(text).ids)
