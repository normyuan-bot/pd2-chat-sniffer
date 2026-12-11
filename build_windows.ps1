$ErrorActionPreference = "Stop"

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "PD2 Chat Sniffer" app.py

Write-Host "Build complete: dist\PD2 Chat Sniffer.exe"
