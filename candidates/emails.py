GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}


def normalize_email(email: str) -> str:
    return email.strip().lower()


def canonical_email(email: str) -> str:
    """Collapse common aliases of one inbox to a single form.

    "Jane.Doe+jobs@gmail.com" and "janedoe@googlemail.com" both become
    "janedoe@gmail.com". Only used for duplicate detection, never for sending mail.
    """
    local, _, domain = normalize_email(email).rpartition("@")
    local = local.split("+", 1)[0]
    if domain in GMAIL_DOMAINS:
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"
