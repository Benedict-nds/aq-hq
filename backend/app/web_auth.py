"""Retired AQ web OAuth login. ChatGPT OAuth remains in app.mcp.http."""

from fastapi import HTTPException


def configuration():
    raise HTTPException(410, "AQ sign-in uses personal email and password.")


def start(*args, **kwargs):
    return configuration()


def exchange(*args, **kwargs):
    return configuration()
