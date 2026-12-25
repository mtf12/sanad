# Load the embedding model from its folder and turn texts into vectors.

from pathlib import Path

# The longest input, in tokens, that the model reads before cutting.
MAX_SEQUENCE_LENGTH = 1024


# Load the local model; torch is imported here so the CI can run the tests without it.
def load_embedding_model(model_path: Path, half_precision: bool = False):
    if not model_path.is_dir():
        raise FileNotFoundError(f"Embedding model folder not found: {model_path}")
    import torch
    from sentence_transformers import SentenceTransformer

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model = SentenceTransformer(str(model_path), device=device, local_files_only=True)
    model.max_seq_length = MAX_SEQUENCE_LENGTH
    return model.half() if half_precision else model.float()


# Turn texts into normalized vectors as plain lists of numbers.
def embed_texts(model, texts: list[str], batch_size: int) -> list[list[float]]:
    vectors = model.encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)
    return vectors.tolist()


# Find the token length of the longest text, with special tokens and without cutting.
def find_longest_input(model, texts: list[str]) -> int:
    token_ids = model.tokenizer(texts, add_special_tokens=True, truncation=False)["input_ids"]
    return max(len(ids) for ids in token_ids)
