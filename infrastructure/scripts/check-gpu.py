"""Fail-fast CUDA runtime check used by Docker and Kubernetes workloads."""
import sys

try:
    import torch
except Exception as exc:  # pragma: no cover - runtime diagnostic
    print(f"Unable to import PyTorch: {exc}", file=sys.stderr)
    raise SystemExit(2)

print(f"PyTorch: {torch.__version__}")
print(f"PyTorch CUDA build: {torch.version.cuda}")
print(f"CUDA available: {torch.cuda.is_available()}")
if not torch.cuda.is_available():
    print("No CUDA device is visible. Check host driver, NVIDIA Container Toolkit, and GPU allocation.", file=sys.stderr)
    raise SystemExit(3)

for index in range(torch.cuda.device_count()):
    props = torch.cuda.get_device_properties(index)
    print(f"GPU {index}: {props.name}; VRAM={props.total_memory / 1024**3:.2f} GiB; compute={props.major}.{props.minor}")

# Exercise an actual CUDA kernel, then synchronize so asynchronous errors surface here.
a = torch.randn((2048, 2048), device="cuda")
b = torch.randn((2048, 2048), device="cuda")
c = a @ b
torch.cuda.synchronize()
print(f"CUDA matrix multiply passed; output shape={tuple(c.shape)}; allocated={torch.cuda.memory_allocated() / 1024**2:.1f} MiB")
