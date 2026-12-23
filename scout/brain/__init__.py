"""Calls to Claude on the user's own subscription, and the usage guard.

Always goes through the official ``claude`` command, already installed and
signed in. Never reads, copies or stores its credentials. Listing text is
untrusted: every call runs with no tools at all.
"""
