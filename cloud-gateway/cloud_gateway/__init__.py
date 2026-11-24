"""Medverse cloud gateway (step S3d): the only place that holds the Gemini, Resend and WhatsApp credentials.

The desktop product authenticates with its signed licence token (Ed25519, same key list as the licence client) and never sees a vendor key.
"""
__version__ = "0.1.0"
