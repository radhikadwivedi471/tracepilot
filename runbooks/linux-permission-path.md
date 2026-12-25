# Runbook: Linux Permission and Path Errors

## Symptoms

- `PermissionError: [Errno 13] Permission denied: '/path/to/file'`
- `bash: ./run.sh: Permission denied`
- `Operation not permitted`, `EACCES`, or `EPERM`
- `Read-only file system` or `EROFS`
- `FileNotFoundError`, `No such file or directory`, or `ENOENT` for a path that exists on another machine.

## Triage

1. Identify the exact path and the user or process that attempted the access.
2. In containers, check whether the process runs as a non-root user and whether mounted host files have compatible ownership and permissions.
3. Distinguish missing paths from inaccessible paths: `ls -ld` on the file and parent directories, and `id` for the current user.
4. Check whether the container filesystem is read-only or the path is inside a read-only bind mount.
5. Verify working-directory assumptions: relative paths differ between local runs, CI, and Docker.

## Common Fixes

- Make directories explicitly with `mkdir -p` before writing and prefer configurable absolute data paths.
- Change file ownership for the runtime user during image build or fix host directory ownership before mounting.
- For scripts copied into an image, use `COPY --chmod=755 script.sh /usr/local/bin/script.sh` or `chmod +x` in the Dockerfile or git index.
- Never solve container permission errors by running the application as root; fix ownership or mount options instead.
- Write caches and outputs to a writable mounted volume such as `/tmp` or `/data`, not a read-only application directory.
- Ensure `.dockerignore` does not exclude required assets and that the path is relative to the repository root.
- In Sandbox verification, patch file modes in the repository fixture rather than relying on host filesystem permissions.

## Verification

Re-run the failing command as the same runtime user. Confirm the file is readable or writable, no `Permission denied` or `No such file or directory` remains, and the process exits successfully.
