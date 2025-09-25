#!/usr/bin/env bash
set -euo pipefail
mkdir -p data/models
echo "Place your GGUF model at: data/models/your-model.gguf"
echo "Example (Ollama is NOT required; this script just shows path):"
echo "  mv ~/Downloads/your-model.gguf data/models/your-model.gguf"
