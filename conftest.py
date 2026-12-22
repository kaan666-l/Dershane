"""
Pytest Global Konfigürasyon ve Path Ayarı (`conftest.py`)
================================================================
Python'un test çalıştırırken 'app' modülünü doğrudan tanımasını sağlar.
"""

import os
import sys
from tempfile import TemporaryDirectory

# The test suite resets counters. Never point it at a running worker's store.
_limit_dir = TemporaryDirectory(prefix="dershane-pytest-")
os.environ["DERSHANE_LIMIT_DIR"] = _limit_dir.name


def pytest_unconfigure(config):
    _limit_dir.cleanup()


# Projenin kök dizinini Python path'ine ekler, böylece 'from app....' importları asla patlamaz
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))