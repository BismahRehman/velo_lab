"""
Pytest configuration and shared fixtures for the test suite.
"""
# import pytest
import sys
import os
from pathlib import Path

# Add the project root to Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# You can add shared fixtures here, for example:
# @pytest.fixture
# async def db_session():
#     # Database session fixture
#     pass

