# Plug-in isolation

A project's analyser is code the owner's agents wrote, run as the owner's user. The isolation exists so a bug does not
take the analysis down: it is **not a sandbox**, and nothing here defends against a plug-in that means harm.

## The process

`workbench.analysis.plugins.run_plugin` copies the analyser into a scratch directory under the revision being built,
hashes the copy (that is the `sha256` stored, so editing the file mid-run changes nothing) and starts

```
python -I -m workbench.sdk.harness <scratch>/block.py <scratch>/in.json <scratch>/out.json
```

- `-I`: no `PYTHON*` variables, no user site, no current directory on `sys.path`. The analyser sees the workbench's
  Python and nothing beside its own file.
- A new session and process group (so a timeout or a kill reaches children the analyser started; the worker is also
  a child subreaper, so a child that left the group with `setsid` is found by its parentage under the worker and
  killed when the analyser ends or times out), cwd the scratch
  directory, stdin closed, stdout and stderr in `logs/<name>.log`.
- `setrlimit` in the child before it runs, soft equal to hard so it cannot raise them: address space, CPU, open files,
  file size, and core dumps off. `PR_SET_PDEATHSIG` kills it if the worker dies.
- The environment is `PATH`, `HOME` (the scratch directory), `LANG`, `PYTHONHASHSEED=0`, `OMP_NUM_THREADS=1`.
  Variables like action secrets are never in it.
- A wall-clock timeout for the whole job (`timeout_s`): SIGTERM, then SIGKILL after 3 s, then a SIGKILL of the group.

The values and the reasons for them are in the [analyser contract](../../reference/analyser-contract.md#limits-and-isolation).

## What the parent does not trust

The child writes its answers to `out.json.partial` as it goes and to `out.json` at the end. Both are project code's
output: the analyser can write any file, including a forged `out.json` after the harness has finished (a test does).
The parent therefore:

- reads only the key-up numbers it asked for;
- runs the full output check again (limits on values, series points, table shape, verdict, notes, image count and
  size, density size, total size);
- checks each image itself: a plain file name, inside that key-up's own output directory with `inside()` (no `..`, no
  absolute path, no symbolic link on the way or as the file), a regular file, at most 2 MB, the right first bytes, and
  for an SVG no `script` or `foreignObject` element (prefixed or not), event handler, `javascript:` or entity
  reference (defence in depth: the image route and the page are the real guard, see below);
  only then does it copy the file into the revision;
- bounds every error text to 4000 characters, whatever the analyser raised or forged, and refuses a job that left more
  than 2000 files or 64 MB in its output folders;
- turns a crash, a signal, a timeout, a missing `out.json` or a missing key-up into an `error` or `timeout` for that
  key-up with a plain reason and the end of the log.

## How an image is served

The image route serves only `.png` and `.svg` files from inside the revision (`inside()` again), with the type fixed
from the extension and `nosniff`. Its response carries its own `Content-Security-Policy: default-src 'none';
style-src 'unsafe-inline'`, so an SVG opened on its own can run and load nothing, and the page shows it only as an
`<img>` source (never inlined), where no script runs whatever the file holds.

## Files an analyser may name

An analyser asks for project files by name (`analysers.<name>.references`); it gets a path only through
`ctx.reference(name)` after the parent has resolved it with `inside(project_folder, path)`: inside the folder, no
symbolic link on the way, a plain file, at most 64 MB. `validate` runs the same check. Nothing stops the analyser
from opening other paths itself: this is the convention, not a fence.

## Serving what a plug-in made

Images come back through `GET .../plugins/{name}/{part}/{file}` with a token, the plug-in name and part matched against
patterns, the path checked with `inside()`, only `.png` and `.svg`, the media type fixed from the extension, and the
page's own headers (`nosniff`, a content policy without inline script). Nothing a plug-in wrote is ever served as HTML,
and no endpoint accepts code.

## Not covered

- Network access, other processes, anything the owner's user can read or write.
- Many processes at once: there is no `RLIMIT_NPROC` (it is per user, so any value low enough to stop a fork bomb
  would also limit the owner's own session) and `RLIMIT_AS` is per process. Nor is the number or total size of files
  an analyser writes outside its output folders (each file is at most 64 MB); only `ctx.out_dir` is counted.
  A process that escapes by double-forking is killed with the rest at the end of the job, not while it runs.
- A plug-in that sleeps in a thread through the timeout is still stopped by it (the whole group is killed); one that
  burns CPU is stopped by the wall clock first.
- A project naming its own interpreter (a later change).
