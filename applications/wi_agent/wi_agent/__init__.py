"""Wi's on-device application layer — embedded into the Android app via Chaquopy.

See ~/Documents/Wi-MVP/CRITERIA.md for the architecture this package must respect:
everything here runs in-process on the device, never as a network service, and
never sends imported personal data (messages/contacts/embeddings) off the phone.
"""

__version__ = "0.1.0"
