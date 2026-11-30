import os

import pytest

APP_URL = os.environ.get("APP_URL", "https://ragcmp-app.yellowpebble-45f3b012.eastus.azurecontainerapps.io").rstrip("/")


@pytest.fixture(scope="session")
def base():
    return APP_URL
