"""Usado só pelo pytest: dispensa CHAVE_SECRETA no ambiente."""

import os

os.environ.setdefault("CHAVE_SECRETA", "so-para-teste")

from config.settings import *  # noqa: E402,F403
