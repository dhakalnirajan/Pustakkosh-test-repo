# GPU runtime image

`Dockerfile.gpu` packages the existing `ml/` Python package on a CUDA-enabled PyTorch runtime. It does not invent or replace model code. The entrypoint fails before starting a workload if CUDA is not visible and executes a small CUDA matrix multiplication as a runtime check.

Build from the repository root:

```bash
docker build -f infrastructure/docker/Dockerfile.gpu -t pustakosh-ml:local .
```

Run the diagnostic (requires a compatible NVIDIA driver and NVIDIA Container Toolkit):

```bash
docker run --rm --gpus all pustakosh-ml:local
```

The Transformer and recent-q attention scripts select CUDA when available. The current TF-IDF and n-gram implementations use scikit-learn/SciPy and remain CPU implementations. A CUDA container cannot convert those algorithms into GPU kernels. Do not describe every model as GPU-accelerated until each implementation has a GPU-native backend and is profiled on the target hardware.
