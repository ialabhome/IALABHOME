"""Las pruebas no tocan nunca los datos de la casa: siempre una carpeta temporal nueva, se ejecuten en el orden que sea."""
import os
import tempfile

os.environ["IALABHOME_DATOS"] = tempfile.mkdtemp(prefix="ialabhome_test_")
