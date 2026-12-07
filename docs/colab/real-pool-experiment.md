# Real-model role-assignment experiment on Google Colab

This runs the A–D experiment of [ADR 0001 §9.1](../decisions/0001-task-scoped-role-assignment.md#91-the-experiment) on a pool of five open-weight models from different families, served by Ollama on one Colab T4. Config: [`configs/colab-pool.example.toml`](../../configs/colab-pool.example.toml).

It runs in two phases:

1. **Record (needs the GPU, once).** `dgi record` asks every model for everything a draw could need: its answer to each task, and its review of every other model's answer. With 5 models and hard-60's 40 maths tasks that is **1,080 calls**:
   - 200 answers, one per model per task;
   - 80 extra baseline samples from node A;
   - 800 reviews, each model reviewing the 4 other answers to each task.

   Answers go to Google Drive after every call, so a session that disconnects resumes where it stopped.
2. **Replay (CPU is enough).** `dgi experiment --replay` serves the recorded answers, so 20 or more seeds per configuration run in minutes. Every draw sees the same answer from the same model, so configurations differ only in who was given which role. That is the question the experiment asks.

**What to expect from the GPU phase.** Speed depends on answer length. Measure it from the first few dozen calls: the progress line shows `[done/total]`. If one call takes 5–20 s, the whole recording takes about 1.5–6 hours, which may be several sessions on the free tier. Calls are grouped by model, so each model is loaded about twice, not once per call.

**Limits the reports state.** One person runs every "operator", so operator independence is simulated (declared, not real). The answers are recorded once and replayed, so the run repeats exactly. A new live recording could differ slightly, because sampling at temperature 0 on a GPU is not perfectly deterministic.

## Cells

Set the runtime first: **Runtime → Change runtime type → T4 GPU**.

### 1. Check that a GPU is attached

```python
!nvidia-smi
```

If this fails, stop here. Without a GPU the models run on the CPU and one task can take more than ten minutes.

### 2. Mount Google Drive (where the answers are kept)

```python
from google.colab import drive
drive.mount('/content/drive')
import os
CACHE = '/content/drive/MyDrive/dgi/pool-cache'
OUT = '/content/drive/MyDrive/dgi/pool-results'
os.makedirs(CACHE, exist_ok=True); os.makedirs(OUT, exist_ok=True)
```

### 3. Install and start Ollama

```python
!sudo apt-get -qq update > /dev/null && sudo apt-get -qq install -y zstd pciutils > /dev/null
!curl -fsSL https://ollama.com/install.sh | sh
```

```python
import subprocess, time, urllib.request
server = subprocess.Popen(['ollama', 'serve'], stdout=open('/content/ollama.log', 'w'), stderr=subprocess.STDOUT)
for _ in range(60):
    try:
        urllib.request.urlopen('http://localhost:11434/api/version', timeout=2); print('ollama is up'); break
    except Exception:
        time.sleep(1)
else:
    print(open('/content/ollama.log').read()[-2000:])
```

### 4. Download the five models (about 17 GB in total)

```python
for m in ['qwen2.5:7b', 'llama3.1:8b', 'gemma3:4b', 'phi4-mini', 'granite3.3:2b']:
    !ollama pull {m}
!ollama list
```

If a tag no longer exists, choose another model from the same family and change `model_id` in the config.

### 5. Get the code

```python
%cd /content
!rm -rf dgi-federation && git clone -q https://github.com/bowo-prasetyo/dgi-federation.git
%cd /content/dgi-federation
!pip install -q -e .
```

Optional: copy each model's ID from `ollama list` into `weights_hash` in the config, as described in its comments. A model re-pulled with new weights then shows up as a provenance change.

### 6. Record (resumable)

```python
!dgi record --config configs/colab-pool.example.toml --tasks benchmarks/hard-60.jsonl --cache "{CACHE}"
```

If the session disconnects, run cells 2, 3, 5 and 6 again. Cell 4 is needed too, because the downloaded models are lost with the VM. Answers already on Drive are skipped.

Do not change the config between sessions. Answers recorded under other prompts or settings are refused rather than mixed in. If you do change it, record into a new `CACHE` directory.

### 7. Run the experiment from the recorded answers

This needs no GPU. Once recording is complete you can switch the runtime to CPU, which saves GPU quota, and run cells 2, 5 and 7.

```python
!dgi experiment --config configs/colab-pool.example.toml --tasks benchmarks/hard-60.jsonl --replay "{CACHE}" --seeds 20 --out "{OUT}/experiment"
```

### 8. The four-arm evaluation, from the same answers

The four arms are single model, self-consistency, verified best-of-3 and the federation, with roles drawn per task:

```python
!dgi eval --config configs/colab-pool.example.toml --tasks benchmarks/hard-60.jsonl --replay "{CACHE}" --out "{OUT}/eval"
```

### 9. Share the results

The reports are on Drive: `dgi/pool-results/experiment/experiment.md` and `dgi/pool-results/eval/report.md`, with the JSON beside them. The recorded answers in `dgi/pool-cache/` let anyone rerun the analysis exactly, without a GPU.
