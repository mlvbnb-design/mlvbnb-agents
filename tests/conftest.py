import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@pytest.fixture(autouse=True)
def dossiers_temporaires(tmp_path, monkeypatch):
    """Aucun test n'écrit dans les vrais logs/ ou state/, ni ne lit le vrai .env."""
    monkeypatch.setenv("MLVBNB_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("MLVBNB_STATE_DIR", str(tmp_path / "state"))
    for cle in ("BEDS24_REFRESH_TOKEN", "MENAGE_DESTINATAIRE_PRENOM", "SIGNATURE"):
        monkeypatch.delenv(cle, raising=False)
