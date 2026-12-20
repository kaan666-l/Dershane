"""
Pytest Global Konfigürasyon ve Path Ayarı (`conftest.py`)
================================================================
Python'un test çalıştırırken 'app' modülünü doğrudan tanımasını sağlar.
"""

import sys
import os

# Projenin kök dizinini Python path'ine ekler, böylece 'from app....' importları asla patlamaz
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))