"""First-run setup: downloads Stockfish 19 and verifies its checksum."""
import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

URL = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip"
SHA256 = "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"
TARGET = Path(__file__).parent / "engine" / "stockfish.exe"

if not TARGET.exists():
    print("Downloading Stockfish 19...")
    data = urllib.request.urlopen(URL).read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("The Stockfish download does not match its checksum. Nothing was installed.")
    archive = zipfile.ZipFile(io.BytesIO(data))
    exe = next(n for n in archive.namelist() if n.endswith(".exe"))
    TARGET.parent.mkdir(exist_ok=True)
    part = TARGET.with_suffix(".part")
    part.write_bytes(archive.read(exe))
    part.rename(TARGET)
