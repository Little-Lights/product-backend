"""How long one-time codes last. The single place for this number: the sign-in
code route, the PIN reset route and the emails that say "works for N minutes"
all read it from here. (Invite expiry lives in utils/invites.py as INVITE_TTL.)
"""
from datetime import timedelta

CODE_TTL = timedelta(minutes=10)
