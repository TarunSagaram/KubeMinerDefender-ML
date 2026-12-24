#!/usr/bin/env bash
# Python environment for training, kept in Ubuntu's home folder. PyTorch is the build with GPU support.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
[ -d "$HOME/ml-venv" ] || uv venv --python 3.13 "$HOME/ml-venv"
uv pip install --python "$HOME/ml-venv/bin/python" -q torch --index-url https://download.pytorch.org/whl/cu128
uv pip install --python "$HOME/ml-venv/bin/python" -q numpy scikit-learn skl2onnx onnxruntime
"$HOME/ml-venv/bin/python" - <<'PY'
import sklearn, skl2onnx, onnxruntime, torch
print("torch", torch.__version__, "sklearn", sklearn.__version__, "skl2onnx", skl2onnx.__version__, "onnxruntime", onnxruntime.__version__)
print("GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "not usable")
x = torch.rand(2000, 2000, device="cuda"); print("GPU test:", float((x @ x).mean()))
PY
