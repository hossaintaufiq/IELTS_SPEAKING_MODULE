#!/usr/bin/env bash
# Set up a rented GPU box (run once, inside tmux).
set -euo pipefail

export PATH=/venv/main/bin:$PATH
WORK=/root/work
APP=$WORK/speaking-service
LLM="${LLM:-Qwen/Qwen2.5-7B-Instruct-AWQ}"
PORT="${PORT:-8000}"

cd "$APP"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
python --version
VRAM_MB=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1)
# leave about 10 GB for speech and voice
UTIL=$(python -c "print(round(min(0.6, max(0.25, ($VRAM_MB-10000)/$VRAM_MB)), 2))")
echo "vLLM GPU memory fraction: $UTIL (of ${VRAM_MB} MiB)"

echo "== [1/5] vLLM env (background install)"
( python -m venv /root/vllm-env && /root/vllm-env/bin/pip install -q vllm==0.34.0 ) > "$WORK/vllm_install.log" 2>&1 &
VLLM_PID=$!

echo "== [2/5] app deps"
python -m pip install -q "pipecat-ai[silero,websocket]==0.0.108" faster-whisper kokoro-onnx soundfile numpy httpx openai \
  requests nltk fastapi "uvicorn[standard]" websockets
# Install the GPU onnxruntime last, or the voice runs on the CPU.
python -m pip uninstall -y -q onnxruntime onnxruntime-gpu
python -m pip install -q "onnxruntime-gpu==1.22.0"
SPK=/venv/main/lib/python3.12/site-packages
LD_LIBRARY_PATH=$(ls -d $SPK/nvidia/*/lib | tr "\n" ":") python -c "
import onnxruntime as o
p = o.get_available_providers(); print('onnxruntime providers:', p)
assert 'CUDAExecutionProvider' in p, 'GPU onnxruntime is not active'"
python -c "import nltk; nltk.download('punkt_tab', quiet=True)"

echo "== [3/5] models"
mkdir -p models/cache && cd models/cache
BASE=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
[ -f kokoro-v1.0.onnx ] || wget -q $BASE/kokoro-v1.0.onnx
[ -f voices-v1.0.bin ]  || wget -q $BASE/voices-v1.0.bin
cd "$APP"
python - <<'PY'
from faster_whisper import WhisperModel
for name in ("large-v3-turbo", "small.en"):
    WhisperModel(name, device="cuda", compute_type="float16")
    print("cached whisper", name)
PY

echo "== [4/5] waiting for the vLLM install, then serving $LLM"
wait $VLLM_PID
tmux new-session -d -s vllm "/root/vllm-env/bin/python -m vllm.entrypoints.openai.api_server \
  --model $LLM --port $PORT --gpu-memory-utilization $UTIL --max-model-len 4096 2>&1 | tee $WORK/vllm.log"

echo "== [5/5] test-bench server (own tmux session)"
cat > "$WORK/start_web.sh" <<'EOF'
#!/usr/bin/env bash
export PATH=/venv/main/bin:$PATH
SP=/venv/main/lib/python3.12/site-packages
export LD_LIBRARY_PATH=$(ls -d $SP/nvidia/*/lib | tr "\n" ":")
export ONNX_PROVIDER=CUDAExecutionProvider
cd /root/work/speaking-service
# keys: created once, never share
touch /root/work/keys.env && chmod 600 /root/work/keys.env
for name in SERVICE_API_KEYS MONITOR_KEY TOKEN_SECRET; do
  grep -q "^export $name=" /root/work/keys.env || echo "export $name=$(python -c 'import secrets;print(secrets.token_urlsafe(32))')" >> /root/work/keys.env
done
. /root/work/keys.env
# allowed websites: edit, then restart the web session
[ -f /root/work/origins.env ] || echo '# export ALLOWED_ORIGINS=https://ieltsup.org,https://www.ieltsup.org' > /root/work/origins.env
. /root/work/origins.env
export HOST=0.0.0.0 PORT=8080 INTERNAL_PORT=8081
# tests at once, as in the container
export MAX_SESSIONS="${MAX_SESSIONS:-10}"
# restart if GPU memory is not freed
export RECYCLE_ON_LEAK=1
while true; do
  python -m worker.server 2>&1 | tee -a /root/work/web.log
  code=${PIPESTATUS[0]}
  [ "$code" = "75" ] || exit "$code"
  echo "== restarting to free GPU memory ==" | tee -a /root/work/web.log
  sleep 2
done
EOF
chmod +x "$WORK/start_web.sh"
tmux new-session -d -s web "$WORK/start_web.sh"
echo "SETUP DONE. vLLM is still compiling; wait for 'Application startup complete' in $WORK/vllm.log, then test."
