import hashlib

# Text shorter than this (e.g. a scanned PDF with no text layer) is too thin to compare.
MIN_TEXT_LENGTH_FOR_HASH = 200


def hash_uploaded_file(uploaded_file) -> str:
    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    uploaded_file.seek(0)
    return digest.hexdigest()


def hash_resume_text(text: str | None) -> str | None:
    normalized = " ".join((text or "").lower().split())
    if len(normalized) < MIN_TEXT_LENGTH_FOR_HASH:
        return None
    return hashlib.sha256(normalized.encode()).hexdigest()
