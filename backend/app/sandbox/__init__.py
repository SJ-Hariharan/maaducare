"""Media sandbox: every parser of untrusted uploads (ffprobe, ffmpeg, OpenCV decoders, the optional ML
detector) runs here, never in the API process.

Two layers (docs/SECURITY_AND_PRIVACY.md, "Media processing boundary"):

1. ``analyze`` child process (always): started with ``python -I``, an empty environment (no database,
   Redis, storage or signing secrets), a private working directory, and kernel resource limits it applies
   to itself before reading the input (CPU seconds, address space, file size, open files, no core dumps),
   plus a wall-clock timeout enforced by the parent, which kills the whole process group.
2. ``spool`` transport (production): the worker does not run the child itself. It hands the file to the
   separate ``media-sandbox`` container through a shared spool volume. That container has no network,
   no credentials, a read-only root filesystem, no Linux capabilities, ``no-new-privileges`` and
   CPU/memory/PID limits (deploy/compose.prod.yml).

Modules in this package must not import ``app.core.config``: the sandbox container has no configuration.
"""
