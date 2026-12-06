"""LinkedIn profile lookup from a shared URL.

In-process package, not a separately deployed service. Callers outside
this package should only ever import from here: lookup_linkedin_profile,
LinkedInProfile and LinkedInLookupUnavailable are the stable contract (see
schemas.py and service.py's own docstrings) - everything else in this
package is an internal implementation detail that's free to change between
versions.
"""
from .schemas import LinkedInLookupUnavailable, LinkedInProfile
from .service import lookup_linkedin_profile

__all__ = ["LinkedInLookupUnavailable", "LinkedInProfile", "lookup_linkedin_profile"]
