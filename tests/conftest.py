# tests/conftest.py
import os
import sys
from pathlib import Path

# racine du dépôt dans sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("AZURE_OPENAI_API_KEY", "test")
os.environ.setdefault("AZURE_OPENAI_ENDPOINT", "https://example.invalid/")
os.environ.setdefault("AZURE_OPENAI_DEPLOYMENT", "gpt-4o")
os.environ.setdefault("AZURE_OPENAI_EMBEDDING_ENDPOINT", "https://example.invalid/")
os.environ.setdefault("STORAGE_BACKEND", "local")
