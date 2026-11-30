"""One native AQ policy; login still accepts existing credentials unchanged."""

from typing import Annotated
from pydantic import StringConstraints

Password = Annotated[
    str, StringConstraints(min_length=8, max_length=128, pattern=r"^[^\x00]*$")
]


def validate_password(value):
    if not 8 <= len(value) <= 128 or "\x00" in value:
        raise ValueError("Use a password of 8–128 characters.")
    return value
