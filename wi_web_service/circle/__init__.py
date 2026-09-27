"""Circle Intelligence: a read (+ light user-feedback write) surface over
the wi_data_access.models.expertise tables, served at GET /circle and its
/api/circle/* JSON endpoints. A separate concern from wi_super_root's
expertise pipeline (wi_super_root/expertise/), which only WRITES claims/
scores and reads them back solely to phrase a WhatsApp "people you might
ask" addendum - this package is the first thing that reads the network
graph back for a person to browse directly.

wi_web_service cannot import wi_super_root's package (separate services,
separate dependency sets - see wi_web_service/pyproject.toml). Where this
package's logic deliberately mirrors wi_super_root/expertise/steps/ (topic
resolution, structured retrieval, the reranking formula - the technique
from github.com/aibuilder-ramana/Wi-Expertise-Gen's
RAG_INGESTION_AND_PEOPLE_RECOMMENDATIONS.md), it says so in a comment
rather than silently duplicating it, so the two don't drift apart unnoticed.
"""
