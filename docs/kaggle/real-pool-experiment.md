# Real-model role-assignment experiment on Kaggle

The same experiment as [the Colab version](../colab/real-pool-experiment.md): five open-weight models from different families, served by Ollama on one machine, record their answers to `benchmarks/math-60.jsonl` once. The role-assignment configurations A–D of [ADR 0001 §9.1](../decisions/0001-task-scoped-role-assignment.md#91-the-experiment) are then replayed from those answers. The Colab page explains the method, the expected numbers and the limits the reports state. This page covers only what is different on Kaggle.

**Why Kaggle.** Free Colab GPU time runs out, and a Colab session ends when nobody is at the browser. A Kaggle notebook that is *saved as a version* runs on Kaggle's servers by itself, for up to 12 hours, with a free weekly GPU quota. You can close the tab.

**How it differs from Colab.**

- **One cell, run as a saved version** (Save Version → Save & Run All). There is no Google Drive. Everything goes to `/kaggle/working`, which Kaggle keeps as the version's output when the run ends.
- **A time budget instead of reconnecting.** Kaggle ends a run at 12 hours, and a run that is ended keeps nothing. So `dgi record --stop-after` stops cleanly after 10 hours, and the cell then saves what it has. If the recording did not finish, the next version carries on from the saved answers (see [Continuing](#continuing-an-unfinished-recording)).
- **The queue.** A saved version can wait hours for a GPU when Kaggle is busy. It runs by itself once it starts.

## Before you start

- **Phone verification** (Settings → Phone Verification). Kaggle gives GPU and Internet access only to verified accounts.
- **GPU quota** (Settings → Quotas). The recording needs up to about 10 hours of it.
- **Only one run at a time.** Cancel any other queued or running version (**Active Events** at the bottom left → stop). Also stop any interactive draft session (the **⏻** icon), because it uses the same quota.

## Set up the notebook

1. **Create → New Notebook.** Delete every cell Kaggle adds, so the notebook is empty.
2. In the right-hand panel, under **Session options**:
   - **Accelerator:** *GPU P100* or *GPU T4 x2*. Either works; when one has a long queue, try the other.
   - **Internet:** on. It is needed to install Ollama, download the models and clone the code.
3. Add **one** code cell and paste the cell below into it.
4. **Save Version → Save & Run All (Commit) → Save.** You can close the tab. The run carries on by itself.

## The cell

```python
import glob, os, shutil, subprocess, sys, time, urllib.request
assert sys.version_info >= (3, 11), f"Python {sys.version} is too old; dgi needs 3.11+"

SET = "math-60"  # or "math-60b" / "math-confirm" / "math-confirm2" (201 new tasks each): see "Confirming on held-out tasks"
REVIEWS_ONLY = False  # True: re-record only the reviews of an attached recording: see "Re-recording only the reviews"
POOL = 5  # 6 adds OLMo 2 7B (node-f), for new recordings only: see "The six-model pool"
W = "/kaggle/working"
NAME = SET.replace("-", "") + ("-pool6" if POOL == 6 else "")
TAG = NAME + ("-reviews" if REVIEWS_ONLY else "")
CACHE, OUT = f"{W}/pool-cache-{TAG}", f"{W}/pool-results-{TAG}"
CONFIG = "configs/colab-pool6.example.toml" if POOL == 6 else "configs/colab-pool.example.toml"
TASKS = f"benchmarks/{SET}.jsonl"
MODELS = ["qwen2.5:7b", "llama3.1:8b", "gemma3:4b", "phi4-mini", "granite3.3:2b"] + (["olmo2:7b"] if POOL == 6 else [])
RECORD_MINUTES = 600  # Kaggle ends a run at 12 h and then keeps nothing: stop in time to save
CHECK_WEIGHTS = True  # stop if Ollama serves other weights than the config declares: see "Model weights"
CODE_TASKS = False  # True: also record the answers to code tasks, running none of them: see "Code tasks"
LOG = open(f"{W}/run.log", "a")

def say(text):
    print(text, flush=True); LOG.write(text + "\n"); LOG.flush()

def sh(cmd, check=False):
    """Run a command, showing its output here and in run.log as it comes."""
    say("$ " + (cmd if isinstance(cmd, str) else " ".join(cmd)))
    p = subprocess.Popen(cmd, shell=isinstance(cmd, str), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        say(line.rstrip())
    if p.wait() and check:
        raise SystemExit(f"failed: {cmd}")
    return p.returncode

# 1. Answers an earlier version of this notebook recorded, if its output is attached as input
os.makedirs(CACHE, exist_ok=True)
for f in glob.glob(f"/kaggle/input/**/pool-cache-{TAG}/*.jsonl", recursive=True):
    if not os.path.exists(os.path.join(CACHE, os.path.basename(f))):
        shutil.copy(f, CACHE)
say(f"answers carried over: {sorted(os.listdir(CACHE)) or 'none'}")
EARLIER = None  # REVIEWS_ONLY: the full recording whose answers are reviewed again
if REVIEWS_ONLY:
    found = sorted(glob.glob(f"/kaggle/input/**/pool-cache-{NAME}", recursive=True))
    if not found:
        raise SystemExit(f"REVIEWS_ONLY needs an earlier recording attached as input (pool-cache-{NAME})")
    EARLIER = found[0]
    say(f"reviewing again the answers in {EARLIER}")

# 2. Ollama and the models (about 17 GB for the five; POOL = 6 adds one more 7B model)
# A mirror that is mid-sync can fail `apt-get update` for one index: that is ignored, and the install retried.
sh("command -v zstd > /dev/null || for i in 1 2 3; do apt-get -qq update > /dev/null; "
   "apt-get -qq install -y zstd > /dev/null && break; sleep 20; done", check=False)
sh("command -v zstd > /dev/null && curl -fsSL https://ollama.com/install.sh | sh > /dev/null", check=True)
os.environ["OLLAMA_CONTEXT_LENGTH"] = "8192"
subprocess.Popen(["ollama", "serve"], stdout=open(f"{W}/ollama.log", "w"), stderr=subprocess.STDOUT)
for _ in range(60):
    try:
        urllib.request.urlopen("http://localhost:11434/api/version", timeout=2); break
    except Exception:
        time.sleep(1)
for m in MODELS:
    sh(f"ollama pull {m} > /dev/null 2>&1", check=True)
sh(["ollama", "list"])

# 3. The code
sh("rm -rf /kaggle/temp/dgi-federation && git clone -q https://github.com/bowo-prasetyo/dgi-federation.git "
   "/kaggle/temp/dgi-federation && pip install -q -e /kaggle/temp/dgi-federation", check=True)
os.chdir("/kaggle/temp/dgi-federation")
sh(["git", "log", "--oneline", "-1"])
if CHECK_WEIGHTS:
    sh(f"ollama list | dgi check-weights --config {CONFIG}", check=True)

# 4. Record (resumes from the answers carried over; stops cleanly when time is short)
status = sh(["dgi", "record", "--config", CONFIG, "--tasks", TASKS, "--cache", CACHE,
             "--stop-after", str(RECORD_MINUTES)] + (["--answers-from", EARLIER] if EARLIER else [])
            + (["--code-tasks"] if CODE_TASKS else []))

# 5. The experiment and the four-arm evaluation, replayed from the recorded answers
if status == 0:
    sh(["dgi", "experiment", "--config", CONFIG, "--tasks", TASKS, "--replay", CACHE,
        "--seeds", "20", "--out", f"{OUT}/experiment"])
    sh(["dgi", "eval", "--config", CONFIG, "--tasks", TASKS, "--replay", CACHE, "--out", f"{OUT}/eval"])
    if EARLIER:  # every review scored, before and after, on the same answers
        sh(["dgi", "reviews", "--config", CONFIG, "--tasks", TASKS, "--cache", EARLIER, "--out", f"{OUT}/reviews-before"])
    sh(["dgi", "reviews", "--config", CONFIG, "--tasks", TASKS, "--cache", CACHE, "--out", f"{OUT}/reviews"])
elif status == 3:
    say("NOT FINISHED: the time budget ran out. Save a new version with this output attached as input "
        "to continue (docs/kaggle/real-pool-experiment.md, 'Continuing').")
else:
    say(f"RECORDING FAILED (exit code {status}): see the lines above.")

# 6. One file to download
sh(f"cd {W} && zip -qr dgi-{TAG}.zip pool-cache-{TAG} pool-results-{TAG} run.log ollama.log")
for report in (f"{OUT}/experiment/experiment.md", f"{OUT}/eval/report.md", f"{OUT}/reviews-before/reviews.md",
               f"{OUT}/reviews/reviews.md"):
    if os.path.exists(report):
        say(open(report).read())
```

## While it runs

Open the notebook and choose **View Active Events** to see that it is running. The log shows the same lines as Colab: `[done/1620] node-a solves …`. Measure the speed from the first lines. If one call takes 5–20 s, the 1,620 calls take about 2.5–9 hours.

## When it finishes

The version's page lists everything under **Output**:

- **`dgi-math60.zip`**: download this one file. It holds the recorded answers (`pool-cache-math60/`), the reports (`pool-results-math60/experiment/experiment.md` and `pool-results-math60/eval/report.md`), and the logs.
- The end of the log prints both reports, so you can read them without downloading anything.

Send the two reports for analysis. The recorded answers let anyone rerun the analysis exactly, without a GPU (`--replay`).

## Confirming on held-out tasks

A result found on math-60 is tested on the same answers that suggested it, so it is only exploratory. To confirm it, run the same cell on fresh tasks: in a **new** notebook, change the first line to `SET = "math-60b"`. math-60b is the other half of math-120 (20 easy, 20 medium, 20 hard), with no task in common with math-60. Everything else is the same, and the output is named `dgi-math60b.zip`. Decide which comparison is being confirmed before the run, and read only that one as the confirmation; the rest of the report is again exploratory.

**Size the test first.** Only the tasks where exactly one side is right count, and with 5 of them even 5 to 0 gives p = 0.0625. math-60b turned out that way ([the record](../results/a-vs-best-of-3.md)). For a larger test use `SET = "math-confirm"`: 201 newly generated tasks that share no prompt with math-120. It is 5,427 calls, about **4.5 hours** of recording plus about 20 minutes of replay on a T4, so it fits in one run (the 10-hour budget is unchanged), and uses about 5 hours of the weekly GPU quota. The output is named `dgi-mathconfirm.zip`.

`SET = "math-confirm2"` is a second set of 201 new tasks, sharing no prompt with any other set here, made for the [warm-start test of F](../results/contributor-eligibility.md#f-with-records-carried-over-warm-start). Record it with this cell exactly as math-confirm (about 4.5–5 hours on a T4); the output is named `dgi-mathconfirm2.zip`. Record it with the current code: the warm-up replays it together with the math-confirm reviews-only recording, and the two must share the same prompts.

`SET = "math-confirm3"` is a third set of new tasks (159, the most the generator can still make), sharing no prompt with any other set, for the [confirmation of configuration H](../results/rescue-pairs.md#stage-2-confirmation-only-if-stage-1-says-so). Record it the same way (about 3.5 hours on a T4); the output is named `dgi-mathconfirm3.zip`.

## Re-recording only the reviews

A change to the review prompt changes no answer, only the reviews. To measure it on exactly the answers an earlier run recorded, re-record only the reviews:

1. In a **new** notebook, set `SET` to the earlier run's set and `REVIEWS_ONLY = True`.
2. **Add Input** → **Your Work** → choose the earlier run's notebook (for math-confirm, the one whose output is `dgi-mathconfirm.zip`), and add its output.
3. **Save Version → Save & Run All**.

`dgi record --answers-from` copies the earlier answers, after checking that everything that produced them (the inference settings and the solve prompt) is unchanged, and asks the models only for the reviews. At the end, `dgi reviews` scores every review against the objective check twice: the earlier reviews (`reviews-before/reviews.md`) and the new ones (`reviews/reviews.md`), on the same answers. The experiment and evaluation reports are replayed with the new reviews. The output is named `dgi-{set}-reviews.zip`, for example `dgi-mathconfirm-reviews.zip`.

For math-confirm that is 4,020 reviews. The current review prompt asks each reviewer to work the task out first, so a review takes longer than before: allow up to about 7 hours. If it stops with `NOT FINISHED`, continue as below with both the earlier recording and this notebook's output attached.

**Replaying an earlier recording.** A recording replays only with the prompts it was recorded under. Runs 1–3 of [the A against best-of-3 record](../results/a-vs-best-of-3.md) were recorded with review prompt `dgi-prompts/1`; to replay them, check out a commit from before the change, such as `89e57df`. `dgi reviews` reads any recording.

## Replaying a recording (no GPU)

A change to how roles are drawn changes no answer and no review, so it needs no models: replaying an earlier recording is enough. This runs on a CPU in about half an hour and uses no GPU quota.

1. Create a **new** notebook. In the right-hand panel set **Accelerator** to **None** and turn **Internet** on.
2. **Add Input** → **Your Work** → choose the notebook whose recording you want to replay, and add its output. For contributor eligibility (configurations E and F, [ADR 0001 §14](../decisions/0001-task-scoped-role-assignment.md#14-amendment-1-contributor-eligibility)) that is the reviews-only math-confirm run, whose output is `dgi-mathconfirm-reviews.zip`.
3. Paste this cell, then **Save Version → Save & Run All**.

```python
import glob, os, subprocess, sys
assert sys.version_info >= (3, 11), f"Python {sys.version} is too old; dgi needs 3.11+"

SET = "math-confirm"
RECORDING = "pool-cache-mathconfirm-reviews"  # the folder in the attached output
POOL = 5  # 6 for a recording made with POOL = 6 (its folder name ends in -pool6)
BRANCH = "main"  # the code to replay with
CONFIGURATIONS = "A,B,C,D,E,F"  # add G to test configuration G; "" to skip the experiment and only score the reviews
WARM_UP_SET, WARM_UP_RECORDING = "", ""  # e.g. "math-confirm", "pool-cache-mathconfirm-reviews": see below
W = "/kaggle/working"
CONFIG = "configs/colab-pool6.example.toml" if POOL == 6 else "configs/colab-pool.example.toml"
TASKS = f"benchmarks/{SET}.jsonl"
OUT = f"{W}/replay-{RECORDING}"
for r in (RECORDING, WARM_UP_RECORDING):  # a -pool6 recording needs POOL = 6, and only it
    if r and r.endswith("-pool6") != (POOL == 6):
        raise SystemExit(f"{r} was recorded with {'six' if r.endswith('-pool6') else 'five'} models: "
                         f"set POOL = {6 if r.endswith('-pool6') else 5}")

def sh(cmd, check=True):
    print("$ " + (cmd if isinstance(cmd, str) else " ".join(cmd)), flush=True)
    if subprocess.run(cmd, shell=isinstance(cmd, str)).returncode and check:
        raise SystemExit(f"failed: {cmd}")

found = sorted(glob.glob(f"/kaggle/input/**/{RECORDING}", recursive=True))
if not found:
    raise SystemExit(f"attach the output that holds {RECORDING} as input")
print(f"replaying {found[0]}", flush=True)
warm = []  # tasks every run works through first, unmeasured (ADR 0001 §14.7.6)
if WARM_UP_SET:
    w = sorted(glob.glob(f"/kaggle/input/**/{WARM_UP_RECORDING}", recursive=True))
    if not w:
        raise SystemExit(f"attach the output that holds {WARM_UP_RECORDING} as input")
    print(f"warming up on {w[0]}", flush=True)
    warm = ["--warm-up-tasks", f"benchmarks/{WARM_UP_SET}.jsonl", "--warm-up-replay", w[0]]
sh(f"rm -rf /kaggle/temp/dgi-federation && git clone -q -b {BRANCH} https://github.com/bowo-prasetyo/dgi-federation.git "
   "/kaggle/temp/dgi-federation && pip install -q -e /kaggle/temp/dgi-federation")
os.chdir("/kaggle/temp/dgi-federation")
sh(["git", "log", "--oneline", "-1"])
sh(["dgi", "reviews", "--config", CONFIG, "--tasks", TASKS, "--cache", found[0], "--out", f"{OUT}/reviews"])
sh(["dgi", "gating", "--config", CONFIG, "--tasks", TASKS, "--cache", found[0], "--out", f"{OUT}/gating"])
if CONFIGURATIONS:
    sh(["dgi", "experiment", "--config", CONFIG, "--tasks", TASKS, "--replay", found[0], "--seeds", "20",
        "--configurations", CONFIGURATIONS, "--out", f"{OUT}/experiment"] + warm)
for report in (f"{OUT}/reviews/reviews.md", f"{OUT}/gating/gating.md", f"{OUT}/experiment/experiment.md"):
    if os.path.exists(report):
        print(open(report).read(), flush=True)
```

If `POOL` does not match the recording (a folder ending in `-pool6` needs `POOL = 6`), the cell stops before it installs anything, and `dgi` itself refuses a recording that holds answers of a node the config does not have. The reports are printed at the end of the log and saved under **Output** in `replay-…/`: `reviews/reviews.md` scores every recorded review, as the models gave them and with the protocol's self-contradiction rule ([reviewer prompt](../results/reviewer-prompt.md#follow-up-the-self-contradiction-rule)). `gating/gating.md` compares ways of accepting an answer without the objective check ([ADR 0002](../decisions/0002-what-the-review-is-for.md)). `experiment/experiment.md` is the replayed experiment. With `CONFIGURATIONS = ""` only the reviews and the gating comparison run, which takes a few minutes.

**For ADR 0002's test** ([the rule](../results/review-gating.md)), set `CONFIGURATIONS = ""` and run the cell twice, once per recording:

```python
SET, RECORDING = "math-confirm", "pool-cache-mathconfirm-reviews"   # exploratory: attach notebookd3593730b2's output
SET, RECORDING = "math-confirm2", "pool-cache-mathconfirm2"          # the confirmation: attach notebook9f164174c8's output
```

**Records carried over (warm-up).** To let the nodes' records start from an earlier recording instead of empty ([ADR 0001 §14.7.6](../decisions/0001-task-scoped-role-assignment.md#1476-records-carried-over)), attach that recording's output too and set `WARM_UP_SET` and `WARM_UP_RECORDING` to its task set and folder. Every run then works through those tasks first, under the same configuration and seed, and only `SET` is measured. Both recordings must have been made with the same prompts and settings, or the replay stops with an error. A run then takes about twice as long. For the [warm-start test of F](../results/contributor-eligibility.md#f-with-records-carried-over-warm-start), set:

```python
SET = "math-confirm2"
RECORDING = "pool-cache-mathconfirm2"
WARM_UP_SET, WARM_UP_RECORDING = "math-confirm", "pool-cache-mathconfirm-reviews"
```

and attach both outputs: `dgi-mathconfirm2.zip`'s notebook and `dgi-mathconfirm-reviews.zip`'s (`notebookd3593730b2`).

## Replaying on GitHub Actions

The same replay runs on GitHub Actions, with no Kaggle notebook to set up: the repository's **Actions** tab, workflow **Replay a recording**, **Run workflow**. It downloads the recording from the Kaggle notebook's output and writes the evaluation, the review scores, the gating comparison and, if `configurations` is set, the experiment. The reports are in the run's summary and in its artifact `replay-<recording>`.

| Input | What it is |
|---|---|
| `kaggle_notebook` | the notebook whose output holds the recording, as `owner/slug` (from its URL). Needs the repository secrets `KAGGLE_USERNAME` and `KAGGLE_KEY`, from an API token made under Kaggle **Settings → API**. |
| `recording_url` | or an `https` link to the output zip, for example a release asset |
| `recording`, `set`, `pool` | as `RECORDING`, `SET` and `POOL` in the cell above |
| `configurations` | as `CONFIGURATIONS` above; empty runs no experiment |
| `code_execution` | on for code tasks recorded with `--code-tasks` ([Code tasks](#code-tasks)); off otherwise |
| `acceptance_policy` | the acceptance policy the workflows register ([ADR 0003](../decisions/0003-status-and-acceptance.md)): `default`, or `strict`. The report shows what each policy would have accepted either way |
| `pair_ceiling` | also writes the pair ceiling analysis (`dgi pair-ceiling`, ADR 0001 §19.3): how much the choice of derivation partner could gain, learning rescue from the warm-up recording if one is given. Printed in the log as well as the summary |
| `sealed_answers` | also runs the recording as one hidden calibration set with its answers sealed, scores the nodes after the reveal and checks the scores (ADR 0001 §18; the test in [sealed-answers.md](../results/sealed-answers.md)). The run fails if the check does. |
| `warm_up_notebook`, `warm_up` | records carried over: the notebook holding the warm-up recording (empty: the same notebook), and `set:folder`, for example `math-confirm:pool-cache-mathconfirm-reviews` |
| `ref` | the code to replay with |

The secrets are read only by the download step, never by a step that runs model code. The same script runs on any Linux machine: `FETCHED=<download dir> RECORDING=<folder> SET=<set> POOL=5 OUT=out bash .github/scripts/replay.sh`, with `CONFIGURATIONS`, `CODE=true`, `SEALED=true`, `ACCEPTANCE=strict`, `PAIR_CEILING=true`, `WARM_UP_SET` and `WARM_UP_RECORDING` as needed.

## Code tasks

Kaggle cannot run the sandbox that model-written code runs in: `dgi check-sandbox` there says `No permissions to create new namespace`, because Kaggle's container does not allow the user namespaces bubblewrap needs. So code tasks are split across two machines:

1. **Record on Kaggle**, with `CODE_TASKS = True` in the [recording cell](#the-cell) and a task set that has code tasks (for example `SET = "hard-60"`). The models write their answers to the code tasks and nothing runs them: the config keeps `allow_code_execution = false`, and recording never runs code anyway. The reports the cell prints at the end leave the code tasks out, because Kaggle does not check them.
2. **Check on GitHub Actions**, where the sandbox works: the workflow **Replay a recording** ([above](#replaying-on-github-actions)) with **`code_execution` on**. Give the recording's folder (for example `pool-cache-hard60`), the task set and the pool, and where to get it:
   - **`kaggle_notebook`**: the notebook as `owner/slug` (from its URL). This needs two repository secrets, `KAGGLE_USERNAME` and `KAGGLE_KEY`, from an API token made under Kaggle **Settings → API**. They are read only by the download step, never by the step that runs model code.
   - **`recording_url`**: or an `https` link to the output zip, for example a release asset.

   It replays the recording with code execution on, in the sandbox, and runs the evaluation and the review scores (and the experiment, if `configurations` is set). The reports are in the run's summary and in its artifact `replay-<recording>`.

The run on hard-60's code and partial-check tracks, and what it measures, is fixed in [partial-checks.md](../results/partial-checks.md).

With code execution on, the script runs only where `dgi check-sandbox` says `ok`: `CODE=true FETCHED=<download dir> RECORDING=<folder> SET=<set> POOL=5 OUT=out bash .github/scripts/replay.sh`.

## The six-model pool

`POOL = 6` records with `configs/colab-pool6.example.toml`: the same five models with the same settings, and OLMo 2 7B (`olmo2:7b`) as `node-f`. It is for the benchmark of tasks that really have no objective check ([ADR 0002](../decisions/0002-what-the-review-is-for.md) §4). When it was recorded, only 6 of the five-model pool's 10 pairs could be established as independent, because phi4-mini's lineage was declared only as partial; OLMo 2 added 4 more (10 of 15). Since 2026-12-14 every node's lineage is declared, with its model card as the source, so all 15 pairs are; replays made now use that. The rule is written in the configs.

- **The benchmark it is for:** `SET = "nocheck-explore"`, then `SET = "nocheck-confirm"`, each with `POOL = 6`. Their outputs are named `dgi-nocheckexplore-pool6.zip` and `dgi-nocheckconfirm-pool6.zip`. Then `SET = "nocheck-hard"`, the harder set, with output `dgi-nocheckhard-pool6.zip`. Then `SET = "nocheck-targeted"`, made only of the kinds of question the pool got wrong on the harder set, with output `dgi-nochecktargeted-pool6.zip`. (For partial checks, `SET = "partial-explore"` with `POOL = 5`: see [partial-easy.md](../results/partial-easy.md); then `SET = "partial-easier"`, output `dgi-partialeasier.zip`: see [partial-easier.md](../results/partial-easier.md).) Each test is fixed in advance in docs/results before its recording.
- **New recordings only.** The output folder ends in `-pool6` (for example `pool-cache-<set>-pool6`), so a six-model recording is never mixed with a five-model one. Recordings made with five models have no answers from `node-f`: replay them with `POOL = 5`, as before.
- **Recording time:** a sixth model answers every task and reviews every other model's answer. With short factual answers a 200-task recording took about 1h45m on a T4 (2026-12-10).

## Model weights

An Ollama tag such as `qwen2.5:7b` can be re-published with new weights, and a recording made partly before and partly after would mix two models under one name. Each model in `configs/colab-pool.example.toml` and `configs/colab-pool6.example.toml` therefore declares the ID `ollama list` showed on Kaggle on 2026-12-10, as `weights_hash = "ollama:<id>"`.

With `CHECK_WEIGHTS = True` (the default), the cell runs `ollama list | dgi check-weights --config ...` after the install and before recording. Each model prints `ok` or `MISMATCH`, and a mismatch stops the run before anything is recorded:

- **A mismatch** means Ollama now serves other weights under that tag. Do not continue an earlier recording with it. To record with the new weights, start a new recording (a new cache) and update the ID in the config in the same change, so the recording and the config agree.
- **`CHECK_WEIGHTS = False`** skips the check, for example to look at a new model before its ID is written down. A recording made that way is not tied to the declared weights.
- **Replay** needs no GPU and no Ollama, so it does not run the check.

## Continuing an unfinished recording

If the log ends with `NOT FINISHED`, the answers recorded so far are in this version's output. To continue:

1. Open the notebook in the editor (**Edit**).
2. **Add Input** (right-hand panel) → **Your Work** → choose *this notebook*, and add its latest version's output.
3. **Save Version → Save & Run All** again, with the cell unchanged.

The cell copies the attached answers into `/kaggle/working` (step 1 prints `answers carried over: [...]`), and `dgi record` asks only for what is missing. Answers recorded under other prompts or settings are refused rather than mixed in.

If the run *failed* instead, nothing it recorded is lost either: the answers written before the failure are in the output. Read the lines before `RECORDING FAILED` in the log, then continue in the same way once the cause is fixed.
