import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from api.seguranca import criar_hash  # noqa: E402

os.environ.update(USUARIO="teste", SENHA_HASH=criar_hash("senha-de-teste"), CHAVE_TOKEN="chave-de-teste-com-mais-de-32-caracteres", API_URL="")
os.environ["DATABASE_URL"] = os.environ.get("TESTE_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/teste.db"
