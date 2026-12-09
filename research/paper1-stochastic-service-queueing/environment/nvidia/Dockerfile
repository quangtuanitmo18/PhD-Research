# syntax=docker/dockerfile:1.7
FROM vllm/vllm-openai:v0.25.0@sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97

COPY --from=ghcr.io/astral-sh/uv:0.6.6@sha256:031ddbc79275e351a43cbb66f64d8cd314cc78c3878898f4ab4f147b092e8e2d /uv /usr/local/bin/uv

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_OFFLINE=1 \
    PAPER1_RELEASE_ROOT=/opt/paper1 \
    PAPER1_UPSTREAM_PYTHON=/usr/bin/python3 \
    PAPER1_HARNESS_VENV=/opt/paper1-harness-venv \
    PATH="/opt/paper1-harness-venv/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    ca-certificates \
    coreutils \
    curl \
    git \
    iproute2 \
    jq \
    lsof \
    openssh-client \
    openssh-server \
    patch \
    procps \
    python3-venv \
    rsync \
    tmux \
    zstd \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /run/sshd /root/.ssh /workspace "${PAPER1_RELEASE_ROOT}" \
    && chmod 700 /root/.ssh

WORKDIR /opt/paper1

COPY pyproject.toml uv.lock README.md /opt/paper1/
COPY src /opt/paper1/src
COPY analysis /opt/paper1/analysis
COPY configs /opt/paper1/configs
COPY experiments/patches /opt/paper1/experiments/patches
COPY environment/nvidia /opt/paper1/environment/nvidia
COPY inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer /opt/paper1/inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer
COPY inputs/upstream/qwen2.5-3b-instruct-aa8e7253-tokenizer /opt/paper1/inputs/upstream/qwen2.5-3b-instruct-aa8e7253-tokenizer
COPY inputs/upstream/vllm-0.25.0-702f4814-source /opt/paper1/inputs/upstream/vllm-0.25.0-702f4814-source

# The RUN steps below use `set -o pipefail`, which /bin/sh (dash) in this image rejects
# ("Illegal option -o pipefail"); they run under bash.
SHELL ["/bin/bash", "-c"]

# Step 1: Locate and patch vLLM in the upstream system Python BEFORE creating the harness venv.
# Never rely on bare `python3` on PATH when PAPER1_HARNESS_VENV is configured.
RUN set -euo pipefail \
    && test -x "${PAPER1_UPSTREAM_PYTHON}" \
    && vllm_site_dir="$("${PAPER1_UPSTREAM_PYTHON}" -c 'import pathlib, vllm; assert vllm.__version__ == "0.25.0", vllm.__version__; print(pathlib.Path(vllm.__file__).resolve().parent.parent)')" \
    && "${PAPER1_UPSTREAM_PYTHON}" -c 'import hashlib, json, pathlib, sys; from vllm._version import __commit_id__ as commit_id; assert commit_id == "gdd10e03f9", commit_id; site = pathlib.Path(sys.argv[1]); files = [f for f in json.loads(pathlib.Path(sys.argv[2]).read_text())["files"] if f["path"].startswith("vllm/")]; assert len(files) == 24, len(files); bad = [f["path"] for f in files if hashlib.sha256((site / f["path"]).read_bytes()).hexdigest() != f["sha256"]]; assert not bad, bad' "${vllm_site_dir}" "${PAPER1_RELEASE_ROOT}/inputs/upstream/vllm-0.25.0-702f4814-source/manifest.json" \
    && echo "/opt/paper1/src" > "${vllm_site_dir}/paper1_release.pth" \
    && patch -d "${vllm_site_dir}" -p1 --dry-run -f -F 0 < "${PAPER1_RELEASE_ROOT}/experiments/patches/vllm-0.25.0-admission.patch" \
    && patch -d "${vllm_site_dir}" -p1 -f -F 0 < "${PAPER1_RELEASE_ROOT}/experiments/patches/vllm-0.25.0-admission.patch" \
    && "${PAPER1_UPSTREAM_PYTHON}" -c 'import paper1.vllm_admission, vllm; assert vllm.__version__ == "0.25.0"' \
    && "${PAPER1_UPSTREAM_PYTHON}" -c 'import hashlib, pathlib, sys; site = pathlib.Path(sys.argv[1]); spec = {"--scheduling-policy": ("vllm/engine/arg_utils.py", "\"--scheduling-policy\", **scheduler_kwargs["), "--no-async-scheduling": ("vllm/engine/arg_utils.py", "\"--async-scheduling\", **scheduler_kwargs["), "--enable-chunked-prefill": ("vllm/engine/arg_utils.py", "\"--enable-chunked-prefill\","), "--no-enable-prefix-caching": ("vllm/engine/arg_utils.py", "\"--enable-prefix-caching\","), "--enable-per-request-metrics": ("vllm/entrypoints/openai/cli_args.py", "enable_per_request_metrics: bool = False")}; pinned = {"vllm/engine/arg_utils.py": "3b3ffa6b403d34188c6d2fe7a2dc36debcee7402a17fc6a6145e885130f3dacd", "vllm/entrypoints/openai/cli_args.py": "c0deeb051627e1eb54d0b4bb00cf0f751d55729c3ff41377cef58d9c48d9d129"}; texts = {}; [texts.__setitem__(rel, (site / rel).read_bytes()) for rel in pinned]; wrong = [rel for rel, digest in pinned.items() if hashlib.sha256(texts[rel]).hexdigest() != digest]; assert not wrong, wrong; missing = [flag for flag, (rel, token) in spec.items() if token.encode() not in texts[rel]]; assert not missing, missing; assert b"argparse.BooleanOptionalAction" in texts["vllm/engine/arg_utils.py"]' "${vllm_site_dir}"
# The five serving flags are checked statically above: the two files that define them are
# pinned by SHA-256 and must contain the definitions. `vllm serve --help` cannot run in a build
# (the CUDA platform needs libcuda.so.1, which only a GPU driver provides at run time); the CLI
# itself is checked by `preflight` on the GPU host, where a missing flag refuses the campaign.

# Step 2: Populate PAPER1_HARNESS_VENV strictly from locked uv.lock (--frozen --no-dev --no-editable).
# The installed package then runs the preflight check of the installed vLLM source itself, in
# the image layout (package in the venv, release tree under PAPER1_RELEASE_ROOT).
RUN set -euo pipefail \
    && test -x /usr/local/bin/uv \
    && UV_PROJECT_ENVIRONMENT="${PAPER1_HARNESS_VENV}" /usr/local/bin/uv sync --frozen --no-dev --no-editable --python "${PAPER1_UPSTREAM_PYTHON}" \
    && "${PAPER1_HARNESS_VENV}/bin/python" -c 'import paper1, paper1.nvidia_release, paper1.nvidia_commands, paper1.vllm_admission' \
    && "${PAPER1_HARNESS_VENV}/bin/python" -c 'import os; from paper1.nvidia_qualification import _probe_installed_vllm_source, check_installed_vllm_source; errors = check_installed_vllm_source(_probe_installed_vllm_source(os.environ["PAPER1_UPSTREAM_PYTHON"])); assert not errors, errors' \
    && "${PAPER1_HARNESS_VENV}/bin/paper1ctl" --help >/dev/null \
    && "${PAPER1_HARNESS_VENV}/bin/paper1" --help >/dev/null \
    && chmod 0755 /opt/paper1/environment/nvidia/entrypoint.sh

# Step 3: the harness venv carries its own tokenizer runtime (v4 init-campaign, verify_assets and
# freeze recount prompts in the harness Python). It must be exactly the runtime of the upstream
# Python that runs the tokenizer gate: the three versions are compared, then the pilot campaign
# is initialised and its workload tree verified with the harness Python, in the image layout.
# INTERIM (Q9) - not for any image: the workload root is the I6 tree; `COPY environment/nvidia` above still
# copies release-assets-v2 too (G1: keep one tree in environment/nvidia before any build).
RUN set -euo pipefail \
    && tok_versions='import transformers, tokenizers, jinja2; print("transformers", transformers.__version__, "tokenizers", tokenizers.__version__, "jinja2", jinja2.__version__)' \
    && upstream_tok="$("${PAPER1_UPSTREAM_PYTHON}" -c "${tok_versions}")" \
    && harness_tok="$("${PAPER1_HARNESS_VENV}/bin/python" -c "${tok_versions}")" \
    && echo "upstream: ${upstream_tok}" && echo "harness:  ${harness_tok}" \
    && test "${upstream_tok}" = "${harness_tok}" \
    && smoke_root="$(mktemp -d /tmp/paper1-build-smoke.XXXXXX)" \
    && "${PAPER1_HARNESS_VENV}/bin/python" /opt/paper1/environment/nvidia/prepare-operator-inputs.py init-campaign --campaign nvidia-campaign-v4-pilot --root "${smoke_root}/campaigns" --workload-root /opt/paper1/environment/nvidia/release-assets-v2-i6 --release /opt/paper1/environment/nvidia/release.json >/dev/null \
    && "${PAPER1_HARNESS_VENV}/bin/python" -c 'import pathlib, sys; from paper1.nvidia_workload import _load_manifest, verify_assets; report = verify_assets(_load_manifest(pathlib.Path(sys.argv[1]))); assert report.ok, report.errors; print("pilot workload tree verified in the harness Python")' "${smoke_root}/campaigns/nvidia-campaign-v4-pilot/workload" \
    && rm -rf "${smoke_root}"

EXPOSE 22
ENTRYPOINT ["/opt/paper1/environment/nvidia/entrypoint.sh"]
