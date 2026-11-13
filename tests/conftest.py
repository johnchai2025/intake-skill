"""Keep operator configuration and real credentials out of offline tests."""
import os
import pytest
from intake_skill import config


@pytest.fixture(autouse=True)
def isolated_operator_config(monkeypatch):
    for name in tuple(os.environ):
        if name.startswith('INTAKE_') or name in ('DASHSCOPE_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY', 'OPENAI_API_KEY'):
            monkeypatch.delenv(name, raising=False)
    # Tests may explicitly replace this fixture seam to exercise a synthetic dotenv.
    monkeypatch.setattr(config, '_load_dotenv', lambda path: None)
