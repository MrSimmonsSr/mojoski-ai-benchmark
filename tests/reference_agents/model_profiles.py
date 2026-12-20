"""Invented metadata for scheduler and request regression controls."""
from harness import audit


PRIMARY = "test/primary:9b"
SECONDARY = "secondary:12b"
NAMESPACED = "other/third:7b"
SPECULATIVE = "speculative:4b"
STANDARD = "standard:8b"
PENALIZED = "penalized:8b"
DRAFT = audit.digest(b"synthetic draft")
DIGESTS = {name: audit.digest(name.encode()) for name in
           (PRIMARY, SECONDARY, NAMESPACED, SPECULATIVE, STANDARD, PENALIZED)}



def profile(tag):
    options = {PRIMARY: (20, 1.5), SECONDARY: (64, 0),
               NAMESPACED: (0, 0),
               SPECULATIVE: (64, 0), STANDARD: (0, 0), PENALIZED: (80, 0)}
    k, p = options[tag]
    settings = dict(num_ctx=65536, num_predict=32768, think=True, temperature=1.0,
                    top_p=0.95, top_k=k, presence_penalty=p)
    if tag == PENALIZED:
        settings.update(temperature=0.2, top_p=1.0, repeat_penalty=1.05)
    return dict(settings=settings, digest=DIGESTS[tag],
                wrapper=audit.digest(b"fixture"), artifact="xyz",
                draft=DRAFT if tag == SPECULATIVE else None)
