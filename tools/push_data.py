#!/usr/bin/env python3
"""Commit and push the code AND the pipeline data, so nobody has to rerun the slow stage-B jobs.

What it does (safe to run again after every batch; it only adds what changed):
  1. .gitignore: stop ignoring auto/, sites/ and cache/, but keep ignoring the raw downloads that
     hydro_common.py fetches again by itself (HydroRIVERS zip and shapefile, the SWORD Europe nodes file),
     half-finished downloads (*.part), the venv and any .env file.
  2. Every other file larger than --max-file-mb (default 95; GitHub refuses files over 100 MB) is added to
     .gitignore under a marker line and listed, so the push is never refused for file size.
  3. If the new data is more than --max-push-mb (default 1500; GitHub refuses pushes over 2 GB), it commits
     and pushes in several parts automatically.
  4. Stops (and unstages) if a staged file looks like a secret (.env, *.pem, *.key, an Anthropic key).
  5. Commits, pushes to origin/<current branch>, fetches, checks that the remote has this commit, and
     prints how many files under auto/, sites/ and cache/ the remote now holds.
Usage:
  python tools/push_data.py --message "SE stage B: widths, control, DEM"
  python tools/push_data.py --dry-run                             (count only; commits and pushes nothing)
  python tools/push_data.py --paths auto sites --message "..."    (stage only these paths)
  python tools/push_data.py --skip-cache --message "..."          (everything except cache/, when the repo gets big)
"""
import argparse, os, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIRS = ("auto", "sites", "cache")
KEEP_IGNORED = [".venv/", ".env", ".env.*", "__pycache__/", "*.pyc", ".DS_Store", "*.part",
                "cache/hydrorivers/*.zip", "cache/hydrorivers/shp/",
                "cache/sword/sword_EU_v17c_nodes.parquet", "cache/sword/*.zip"]
UNIGNORE = {"auto", "cache", "sites"}
HEADER = "# Data in auto/, sites/ and cache/ IS committed (tools/push_data.py). Only raw downloads that the scripts fetch again are ignored."
MARK = "# Files over the GitHub size limit, added by tools/push_data.py (the scripts recreate or re-download them):"
SECRET_NAME = re.compile(r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|id_rsa.*|.*secret.*|.*credential.*)$", re.I)
SECRET_TEXT = re.compile(rb"sk-ant-[A-Za-z0-9_\-]{20,}")


def git(*args, check=True):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    if check and r.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed:\n{r.stdout.decode(errors='replace')}{r.stderr.decode(errors='replace')}")
    return r


def out(*args):
    return git(*args).stdout.decode(errors="replace").strip()


def mb(n):
    return f"{n / 1e6:,.0f} MB" if n >= 1e6 else f"{n / 1e3:,.0f} kB"


def rewrite_gitignore(big):
    """Rebuild .gitignore: header, KEEP_IGNORED, the user's other rules, then the big-file list under MARK."""
    p = ROOT / ".gitignore"
    old = p.read_text().splitlines() if p.exists() else []
    normal, prev_big, after = [], [], False
    for l in old:
        s = l.strip()
        if s == MARK:
            after = True
        elif s and not s.startswith("#"):
            (prev_big if after else normal).append(s)
    lines, seen = [HEADER], set()
    for s in KEEP_IGNORED + normal:
        if s.strip("/") not in UNIGNORE and s not in seen:
            seen.add(s); lines.append(s)
    bigs = []
    for s in prev_big + list(big):
        if s not in seen:
            seen.add(s); bigs.append(s)
    if bigs:
        lines += [MARK] + bigs
    p.write_text("\n".join(lines) + "\n")


def big_files(limit):
    found = []
    for d, dirs, files in os.walk(ROOT):
        rel_d = pathlib.Path(d).relative_to(ROOT)
        dirs[:] = [x for x in dirs if not (rel_d == pathlib.Path(".") and x in (".git", ".venv"))]
        for f in files:
            p = pathlib.Path(d) / f
            try:
                size = p.stat().st_size
            except OSError:
                continue
            if size > limit:
                rel = p.relative_to(ROOT).as_posix()
                if git("check-ignore", "-q", rel, check=False).returncode != 0:
                    found.append((rel, size))
    return found


def staged():
    raw = git("diff", "--cached", "--name-only", "-z", "--diff-filter=AM").stdout.split(b"\0")
    names = [n.decode() for n in raw if n]
    sizes = {n: (ROOT / n).stat().st_size for n in names if (ROOT / n).exists()}
    return names, sizes


def secrets(names):
    bad = [n for n in names if SECRET_NAME.search(n)]
    for n in names:
        p = ROOT / n
        if n not in bad and p.exists() and p.stat().st_size < 5e6 and SECRET_TEXT.search(p.read_bytes()):
            bad.append(n)
    return bad


def push_once(branch):
    push = git("push", "-u", "origin", branch, check=False)
    if push.returncode != 0:
        print(push.stderr.decode(errors="replace"))
        print("Push refused; trying once to rebase onto GitHub's newer commits ...")
        git("pull", "--rebase", "-q", "origin", branch)
        push = git("push", "-u", "origin", branch, check=False)
        if push.returncode != 0:
            sys.exit("PUSH FAILED:\n" + push.stderr.decode(errors="replace"))


def remote_summary(ref):
    rows = out("ls-tree", "-r", "-l", ref).splitlines()
    tot = {}
    for r in rows:
        meta, path = r.split("\t", 1)
        size = meta.split()[3]
        top = path.split("/", 1)[0] if "/" in path else "(root)"
        n, s = tot.get(top, (0, 0))
        tot[top] = (n + 1, s + (int(size) if size.isdigit() else 0))
    return tot


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--message", "-m", default="Data: stage results and API caches (tools/push_data.py)")
    ap.add_argument("--paths", nargs="*", default=["."], help="paths to stage (default: the whole repo)")
    ap.add_argument("--max-file-mb", type=float, default=95.0)
    ap.add_argument("--max-push-mb", type=float, default=1500.0)
    ap.add_argument("--skip-cache", action="store_true", help="stage everything except cache/")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    branch = out("rev-parse", "--abbrev-ref", "HEAD")
    git("fetch", "-q", "origin", branch, check=False)
    upstream = f"origin/{branch}"
    has_up = git("rev-parse", "--verify", "-q", upstream, check=False).returncode == 0

    # an unpushed local commit that already holds a file over 100 MB would make every push fail
    if has_up:
        objs = out("rev-list", "--objects", f"{upstream}..HEAD")
        if objs:
            r = subprocess.run(["git", "cat-file", "--batch-check=%(objecttype) %(objectsize) %(rest)"],
                               cwd=ROOT, input=objs.encode(), capture_output=True)
            huge = [l for l in r.stdout.decode().splitlines()
                    if l.startswith("blob ") and int(l.split()[1]) > a.max_file_mb * 1e6]
            if huge:
                print("A local commit that is not on GitHub yet contains files over the size limit:")
                print("\n".join("  " + h for h in huge))
                sys.exit(f"Fix: git reset --soft {upstream}   (keeps every file and change, undoes only the local commits),"
                         f" then run this script again.")

    rewrite_gitignore([])                      # un-ignore auto/, sites/, cache/ first, so big files there are seen
    big = big_files(a.max_file_mb * 1e6)
    rewrite_gitignore([b for b, _ in big])
    for b, s in big:
        if git("ls-files", "--error-unmatch", b, check=False).returncode == 0:
            git("rm", "--cached", "-q", "--", b)
    if big:
        print(f"Not pushed, over {a.max_file_mb:g} MB (now in .gitignore):")
        for b, s in big:
            print(f"  {b}  {mb(s)}")
    paths = [p for p in a.paths if (ROOT / p).exists()]
    missing = [p for p in a.paths if p not in paths]
    if missing:
        print("Skipped, does not exist:", " ".join(missing))
    git("add", "-A", "--", *paths, ".gitignore", *([":(exclude)cache"] if a.skip_cache else []))
    names, sizes = staged()
    total = sum(sizes.values())
    per = {}
    for n in names:
        top = n.split("/", 1)[0] if "/" in n else "(root)"
        c, s = per.get(top, (0, 0)); per[top] = (c + 1, s + sizes.get(n, 0))
    print(f"Staged: {len(names)} new or changed files, {mb(total)}")
    for k in sorted(per):
        print(f"  {k + '/':<12} {per[k][0]:>6} files  {mb(per[k][1])}")
    bad = secrets(names)
    if bad:
        git("reset", "-q")
        sys.exit("Stopped: these look like secrets and must never be committed:\n  " + "\n  ".join(bad))
    if a.dry_run:
        git("reset", "-q")
        print("Dry run: nothing committed or pushed (.gitignore was updated).")
        return
    all_staged = [n.decode() for n in git("diff", "--cached", "--name-only", "-z").stdout.split(b"\0") if n]
    batches, cur, cur_size = [], [], 0
    for n in all_staged:                       # deletions and renames included; sizes of new/changed files only
        s_ = sizes.get(n, 0)
        if cur and cur_size + s_ > a.max_push_mb * 1e6:
            batches.append(cur); cur, cur_size = [], 0
        cur.append(n); cur_size += s_
    if cur:
        batches.append(cur)
    if len(batches) > 1:
        print(f"{mb(total)} is more than --max-push-mb {a.max_push_mb:g}: pushing in {len(batches)} parts")
        git("reset", "-q")
    if not batches:
        print("Nothing new to commit.")
    for k, b in enumerate(batches, 1):
        if len(batches) > 1:
            r = subprocess.run(["git", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"], cwd=ROOT,
                               input=b"\0".join(x.encode() for x in b), capture_output=True)
            if r.returncode != 0:
                sys.exit("git add failed: " + r.stderr.decode(errors="replace"))
        msg = a.message + (f" (part {k}/{len(batches)})" if len(batches) > 1 else "")
        git("commit", "-q", "-m", msg)
        print("Committed", out("rev-parse", "--short", "HEAD"), msg)
        push_once(branch)
    if not batches:
        push_once(branch)
    git("fetch", "-q", "origin", branch)
    if out("rev-parse", "HEAD") != out("rev-parse", upstream):
        sys.exit("PUSH NOT CONFIRMED: GitHub does not have the local commit. Run: git status ; git push origin " + branch)
    print(f"PUSHED OK: GitHub {upstream} = {out('rev-parse', '--short', 'HEAD')}. Files on GitHub now:")
    summ = remote_summary(upstream)
    for k in sorted(summ):
        print(f"  {k + ('/' if k != '(root)' else ''):<12} {summ[k][0]:>6} files  {mb(summ[k][1])}")
    repo_total = sum(v[1] for v in summ.values())
    if repo_total > 3e9:
        print(f"  WARNING: {mb(repo_total)} on GitHub. Above ~4 GB use --skip-cache for later pushes (see HANDOVER.md).")
    for d in DATA_DIRS:
        if d not in summ and (ROOT / d).exists() and any(f.is_file() for f in (ROOT / d).rglob("*")):
            print(f"  WARNING: {d}/ exists here but has no files on GitHub")


if __name__ == "__main__":
    main()
