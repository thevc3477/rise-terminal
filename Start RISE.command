#!/bin/bash
# Double-click this file to start RISE. Close this window (or press Control + C) to stop it.
cd "$(dirname "$0")" || exit 1
if ! python3 -c "import streamlit, pandas, altair, fpdf, requests" 2>/dev/null; then
  echo "First run: installing what RISE needs (takes a minute or two)..."
  python3 -m pip install -r requirements.txt || { echo "Install failed. Send Claude a screenshot of this window."; read -r; exit 1; }
fi
echo "Starting RISE. Your browser will open in a moment."
python3 -m streamlit run app.py --browser.gatherUsageStats false
