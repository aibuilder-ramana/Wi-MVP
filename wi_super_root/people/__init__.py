"""People-recommendation pipelines: circle/ (your real contacts, see
circle/__init__.py) and social/ (new people outside your network, see
social/__init__.py) - two independent pipelines grouped under one
folder because both only ever run after answer_pipeline.py's shared
_should_recommend_people gate says a recommendation is warranted at
all. Neither imports the other or shares steps/state; this package has
no code of its own.
"""
