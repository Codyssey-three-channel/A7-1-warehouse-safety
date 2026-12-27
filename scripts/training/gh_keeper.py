"""학습 저장본을 비공개 저장소 A7-1-models의 릴리스에 올리고 되찾는다. GitHub CLI(gh)를 쓴다. gh_train.py가 부른다.

한 번 올리는 묶음은 파일 여러 개와 <번호>_saved.json이다. saved.json을 마지막에 올리므로, 올리다 끊긴 묶음은 쓰지 않는다.
새 묶음이 다 올라간 뒤에 이 도구가 올린 옛 묶음만 지운다. 바로 앞의 것 하나는 남긴다.
채점한 때의 모델(step<단계>_...)은 묶음과 따로 올리고 지우지 않는다. score.json이 마지막에 올라간다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 새로 만들었다. 올리는 순서와 확인은 A7-1-models의 restore_kit.zip에 있는 backup.py(윈도우 PC에서 쓰던 것)를 따랐다.
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

REPO = "Codyssey-three-channel/A7-1-models"
OURS = re.compile(r"(\d{5})_.+")
LIMIT = 2 * 1024**3  # 릴리스 파일 하나의 한도


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def gh(*args: str) -> str:
    done = subprocess.run(["gh", *args], capture_output=True, encoding="utf-8")
    if done.returncode:
        raise RuntimeError((done.stderr or done.stdout).strip()[:300])
    return done.stdout


def check_gh() -> None:
    """로그인과 비공개 여부를 먼저 본다. 공개 저장소에는 올리지 않는다."""
    if not shutil.which("gh"):
        raise SystemExit("GitHub CLI(gh)가 없다. https://cli.github.com 에서 설치한다")
    try:
        repo = json.loads(gh("api", f"repos/{REPO}"))
    except RuntimeError as exc:
        raise SystemExit(f"{REPO}를 읽지 못했다. gh auth login으로 로그인한다\n{exc}") from None
    if repo.get("private") is not True:
        raise SystemExit(f"{REPO}가 비공개가 아니다. 올리지 않는다")
    if not repo.get("permissions", {}).get("push"):
        raise SystemExit(f"{REPO}에 쓸 권한이 없다. 쓸 수 있는 계정이나 토큰으로 로그인한다")


def release(tag: str) -> dict[str, Any] | None:
    try:
        return json.loads(gh("api", f"repos/{REPO}/releases/tags/{tag}"))
    except RuntimeError as exc:
        if "404" in str(exc) or "Not Found" in str(exc):
            return None
        raise


def download(asset: dict[str, Any], target: Path, want: str | None = None) -> None:
    """다 받아서 SHA-256이 맞을 때만 제자리에 둔다."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with part.open("wb") as f:
        code = subprocess.run(["gh", "api", f"repos/{REPO}/releases/assets/{asset['id']}", "-H", "Accept: application/octet-stream"], stdout=f).returncode
    if code or (want and sha256(part) != want):
        part.unlink()
        raise RuntimeError(f"{asset['name']}을 받지 못했거나 내용이 다르다")
    part.replace(target)


class GhKeeper:
    def __init__(self, tag: str, title: str, notes: str, base: Path, trigger: str, patterns: list[str], minutes: float = 40, steps: str = "") -> None:
        self.tag, self.title, self.notes, self.base = tag, title, notes, base
        self.trigger, self.patterns, self.every = base / trigger, patterns, minutes * 60
        self.steps, self.kept = base / steps if steps else None, set()  # 채점한 때의 모델이 있는 폴더, 이미 올린 단계
        self.sent = ""  # 마지막으로 올린 trigger의 SHA-256
        self.lock = threading.Lock()

    def sets(self, assets: list[dict[str, Any]]) -> dict[int, dict[str, dict[str, Any]]]:
        """{번호: {파일 이름: 올라간 것}}. saved.json까지 있는 묶음과 없는 묶음을 모두 담는다."""
        out: dict[int, dict[str, dict[str, Any]]] = {}
        for a in assets:
            if found := OURS.fullmatch(a["name"]):
                out.setdefault(int(found.group(1)), {})[a["name"]] = a
        return out

    def snapshot(self, stage: Path) -> dict[str, tuple[Path, str]] | None:
        """쓰는 도중의 파일을 올리지 않게 먼저 옆에 복사한다. 복사하는 동안 하나라도 바뀌었으면 None."""
        files = sorted({f for p in self.patterns for f in self.base.glob(p) if f.is_file()})
        before = {f: (f.stat().st_mtime_ns, f.stat().st_size) for f in files}
        if time.time() - self.trigger.stat().st_mtime < 5:
            return None
        out = {}
        for f in files:
            name = f.relative_to(self.base).as_posix()
            copied = stage / name.replace("/", "__")
            shutil.copyfile(f, copied)
            if copied.stat().st_size >= LIMIT:
                raise RuntimeError(f"{name}이 2GB를 넘어 올릴 수 없다")
            out[name] = (copied, sha256(copied))
        same = all(f.exists() and (f.stat().st_mtime_ns, f.stat().st_size) == v for f, v in before.items())
        return out if same else None

    def save(self) -> int | None:
        """바뀐 것이 있으면 올리고 번호를 돌려준다."""
        with self.lock:
            if not self.trigger.exists():
                return None
            stage = self.base / ".upload"
            shutil.rmtree(stage, ignore_errors=True)
            stage.mkdir(parents=True)
            try:
                for _ in range(5):
                    files = self.snapshot(stage)
                    if files:
                        break
                    time.sleep(6)
                else:
                    raise RuntimeError("저장 파일이 계속 바뀌고 있다")
                mark = hashlib.sha256("".join(f"{n}{d}" for n, (_, d) in sorted(files.items())).encode()).hexdigest()
                if mark == self.sent:
                    return None
                now = self.make_release()
                number = max(self.sets(now["assets"]), default=0) + 1
                note = {"files": {n: d for n, (_, d) in files.items()}, "time": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
                ready = []
                for copied, _ in files.values():
                    ready.append(copied.rename(stage / f"{number:05}_{copied.name}"))
                saved = stage / f"{number:05}_saved.json"
                saved.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
                for f in ready:
                    gh("release", "upload", self.tag, str(f), "--repo", REPO)
                up = self.sets((release(self.tag) or {"assets": []})["assets"]).get(number, {})
                for f, (_, digest) in zip(ready, files.values()):
                    got = up.get(f.name)
                    if not got or got["size"] != f.stat().st_size or got.get("digest") not in (None, "", f"sha256:{digest}"):
                        raise RuntimeError(f"올린 {f.name}이 원본과 다르다")
                gh("release", "upload", self.tag, str(saved), "--repo", REPO)
                self.sent = mark
                self.clean(number)
                return number
            finally:
                shutil.rmtree(stage, ignore_errors=True)

    def make_release(self) -> dict[str, Any]:
        now = release(self.tag)
        if now is None:
            gh("release", "create", self.tag, "--repo", REPO, "--prerelease", "--title", self.title, "--notes", self.notes)
            now = release(self.tag) or {"assets": []}
        return now

    def save_steps(self) -> None:
        """채점한 때의 모델을 올린다. 이 도구는 이것을 지우지 않는다."""
        with self.lock:
            ready = sorted(f.parent for f in self.steps.glob("*/score.json") if f.parent.name not in self.kept) if self.steps else []
            for folder in ready:
                up = {a["name"]: a for a in self.make_release()["assets"]}
                stage = self.base / ".upload_step"
                shutil.rmtree(stage, ignore_errors=True)
                stage.mkdir(parents=True)
                try:
                    for f in sorted((f for f in folder.iterdir() if f.is_file()), key=lambda f: f.name == "score.json"):
                        name = f"step{folder.name}_{f.name}"
                        if name in up and up[name].get("digest") == f"sha256:{sha256(f)}":
                            continue  # 전에 올리다 끊긴 것의 앞부분
                        shutil.copyfile(f, stage / name)
                        gh("release", "upload", self.tag, str(stage / name), "--repo", REPO, "--clobber")
                finally:
                    shutil.rmtree(stage, ignore_errors=True)
                self.kept.add(folder.name)
                print(f"[채점한 모델을 GitHub에 남겼다: step{folder.name} {(folder / 'score.json').read_text(encoding='utf-8').strip()}]", flush=True)

    def clean(self, number: int) -> None:
        """방금 올린 것과, 다 올라간 것 가운데 바로 앞의 것만 남긴다."""
        sets = self.sets((release(self.tag) or {"assets": []})["assets"])
        whole = [n for n in sorted(sets) if n < number and f"{n:05}_saved.json" in sets[n]]
        for n, assets in sets.items():
            if n < number and n not in whole[-1:]:
                for a in sorted(assets.values(), key=lambda a: not a["name"].endswith("_saved.json")):  # 표시부터 지운다
                    gh("api", "-X", "DELETE", f"repos/{REPO}/releases/assets/{a['id']}")

    def github_is_ahead(self, newest: dict[str, dict[str, Any]], number: int) -> bool:
        """이 컴퓨터의 것보다 GitHub의 것이 더 많이 배웠는지 train_log.json의 단계 수로 본다. 모르면 이 컴퓨터의 것을 쓴다."""
        name = next((p for p in self.patterns if p.endswith("train_log.json")), "")
        asset = newest.get(f"{number:05}_{name.replace('/', '__')}")
        if not name or not asset or not (self.base / name).exists():
            return False
        copy = self.base / ".compare.json"
        try:
            download(asset, copy)
            here, there = (len(json.loads(f.read_text(encoding="utf-8"))["losses"]) for f in (self.base / name, copy))
            print(f"이 컴퓨터는 {here}단계, GitHub는 {there}단계까지 했다", flush=True)
            return there > here
        except (RuntimeError, KeyError, ValueError):
            return False
        finally:
            copy.unlink(missing_ok=True)

    def restore(self) -> str | None:
        """가장 새로우면서 온전한 묶음을 되돌린다. 이 컴퓨터에 하던 것이 있으면 더 많이 배운 쪽을 쓴다."""
        here = self.trigger.exists()
        try:
            sets = self.sets((release(self.tag) or {"assets": []})["assets"])
        except RuntimeError:
            if here:  # 인터넷이 안 되어도 하던 것은 이어서 한다
                return "이 컴퓨터"
            raise
        whole = [n for n in sorted(sets, reverse=True) if f"{n:05}_saved.json" in sets[n]]
        if here and not (whole and self.github_is_ahead(sets[whole[0]], whole[0])):
            return "이 컴퓨터"
        for n in whole:
            stage = self.base / ".download"
            shutil.rmtree(stage, ignore_errors=True)
            try:
                download(sets[n][f"{n:05}_saved.json"], stage / "saved.json")
                note = json.loads((stage / "saved.json").read_text(encoding="utf-8"))
                for name, digest in note["files"].items():
                    if name.startswith(("/", "\\")) or ".." in name or ":" in name:
                        raise RuntimeError(f"이상한 이름이 들어 있다: {name}")
                    download(sets[n][f"{n:05}_{name.replace('/', '__')}"], stage / "files" / name, digest)
                # trigger를 마지막에 옮긴다. 옮기다 끊겨도 다음에 처음부터 다시 받는다
                for name in sorted(note["files"], key=lambda x: self.base / x == self.trigger):
                    (self.base / name).parent.mkdir(parents=True, exist_ok=True)
                    (stage / "files" / name).replace(self.base / name)
                return f"GitHub의 {n}번 ({note['time']})"
            except (RuntimeError, KeyError, ValueError) as exc:
                print(f"GitHub의 {n}번 묶음은 쓸 수 없어 건너뛴다: {exc}", flush=True)
            finally:
                shutil.rmtree(stage, ignore_errors=True)
        if here:
            return "이 컴퓨터"
        if whole:
            raise SystemExit(f"올려 둔 저장본이 모두 깨져 있거나 받지 못했다. 인터넷을 본 뒤 다시 한다. 처음부터 하려면 릴리스 {self.tag}의 이름을 바꾼다")
        return None

    def try_save(self) -> bool:
        """올리지 못해도 학습은 멈추지 않는다."""
        began = time.time()
        try:
            self.save_steps()
            if number := self.save():
                print(f"[GitHub에 {number}번으로 올렸다. {time.time() - began:.0f}초]", flush=True)
            return True
        except (RuntimeError, OSError) as exc:
            print(f"[GitHub에 올리지 못했다. 다음에 다시 한다: {exc}]", flush=True)
            return False

    def run(self, command: list[str], cwd: Path) -> int:
        """학습을 돌리면서 정한 시간마다 올린다. 끝나거나 멈추면 한 번 더 올린다."""
        stop = threading.Event()

        def watch() -> None:
            while not stop.wait(self.every):
                self.try_save()

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        child = subprocess.Popen(command, cwd=cwd)
        try:
            code = child.wait()
        except KeyboardInterrupt:
            child.terminate()
            child.wait()
            code = 130
        stop.set()
        print("마지막으로 GitHub에 올린다", flush=True)
        if not any(self.try_save() or time.sleep(20) for _ in range(3)):
            print(f"GitHub에 올리지 못했다. 이 폴더를 지우지 않는다: {self.base}", flush=True)
            return code or 5
        return code
