#!/usr/bin/env python3
"""저장소의 문서로 GitHub 위키 페이지를 만든다.

위키는 저장소와 따로 관리되는 Git이라 문서를 두 번 고치지 않도록 여기서 만들어 낸다.
문서끼리의 링크는 위키 페이지로, 나머지 링크와 사진은 저장소 주소로 바꾼다.

  build_wiki.py --repo <소유자/저장소> --output <위키를 받은 폴더>
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import argparse
import posixpath
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GROUPS = {  # 위키의 옆 메뉴 순서. 문서 -> 위키 제목
    "명세": {
        "docs/wiki/functional_spec.md": "기능-명세",
        "docs/wiki/screen_spec.md": "화면-명세",
        "docs/team_spec_2026-12-22.md": "통합-명세",
        "docs/open_questions_2026-12-22.md": "결정-목록",
        "docs/meeting_next_pack.md": "다음-회의-자료",
        "docs/decisions_2026-12-20.md": "처음-결정-Q1-Q42",
    },
    "역할과 규칙": {
        "docs/roles.md": "역할",
        "docs/role_tasks.md": "역할별-할-일",
        "docs/conventions.md": "컨벤션",
        "docs/branch_strategy.md": "브랜치-전략",
        "docs/code_origins.md": "코드-출처",
    },
    "학습": {
        "docs/wiki/training.md": "학습-과정과-결과",
        "docs/training_results_2026-12-23.md": "학습-결과-자세히",
        "docs/training_evidence_2026-12-23/training_report.md": "학습-보고서",
        "docs/training_handoff.md": "자료-선별",
        "docs/rfdetr_comparison.md": "RF-DETR-비교",
        "docs/fine_tuning_and_continual_learning_plan.md": "다음-학습-계획",
        "docs/kaggle_training_guide.md": "Kaggle-학습",
        "docs/colab_training_guide.md": "코랩과-외장-SSD",
        "docs/qwen_finetuning_plan.md": "Qwen-파인튜닝-계획",
        "docs/llm_selection_and_training_plan.md": "LLM-선정",
        "docs/change_gate_and_zone_accuracy.md": "변화-감지와-판정-정확도",
        "docs/q40_test_capture_guide.md": "평가-사진-촬영",
        "docs/synthetic_data_guide.md": "합성-사진-기준",
    },
    "설계": {
        "docs/design/README.md": "설계-문서-안내",
        "docs/design/01_functional_spec.md": "처음-기능-명세서",
        "docs/design/02_screen_spec.md": "처음-화면-명세서",
        "docs/design/03_system_architecture.md": "전체-구조",
        "docs/design/04_sub_architectures.md": "부분별-구조",
        "docs/design/05_network_architecture.md": "네트워크",
        "docs/design/06_database_architecture.md": "DB",
        "docs/design/07_pipelines.md": "파이프라인",
        "docs/design/08_workflows.md": "업무-흐름",
    },
    "실행": {
        "docs/demo_runbook.md": "데모-실행",
        "docs/virtual_cctv.md": "가상-CCTV",
        "docs/phone_camera.md": "핸드폰-카메라",
        "docs/live_cameras.md": "실제-카메라-시험",
        "docs/notify_test.md": "메일과-메신저-시험",
        "docs/eval_videos_3d.md": "3D-평가-영상",
        "docs/external_execution_runbook.md": "현장-설치",
        "docs/llm_connection.md": "LLM-연결",
        "docs/recovery.md": "복구",
        "docs/wiki_publish.md": "위키-올리기",
        "docs/test_plan_tdd.md": "시험-계획",
    },
}
HOME = "docs/wiki/Home.md"
LINK = re.compile(r"(!?)\[((?:[^\[\]]|\[[^\]]*\]\([^)]*\))*)\]\(([^)\s]+)\)")


def pages() -> dict[str, str]:
    return {HOME: "Home"} | {src: title for group in GROUPS.values() for src, title in group.items()}


def convert(text: str, src: str, repo: str, titles: dict[str, str]) -> str:
    base = f"https://github.com/{repo}"

    def swap(m: re.Match[str]) -> str:
        bang, label, target = m.groups()
        label = LINK.sub(swap, label)  # 사진에 건 링크
        if re.match(r"[a-z]+:|#", target):
            return f"{bang}[{label}]({target})"
        path, _, anchor = target.partition("#")
        full = posixpath.normpath(posixpath.join(posixpath.dirname(src), path))
        anchor = f"#{anchor}" if anchor else ""
        if not bang and full in titles:
            return f"[{label}]({base}/wiki/{titles[full]}{anchor})"
        kind = "tree" if (ROOT / full).is_dir() else "blob"
        return f"{bang}[{label}]({base}/{kind}/main/{full}{'?raw=true' if bang else ''}{anchor})"

    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        out.append(line if fenced else LINK.sub(swap, line))
    return "\n".join(out)


def build(repo: str, output: Path) -> list[str]:
    titles = pages()
    output.mkdir(parents=True, exist_ok=True)
    for src, title in titles.items():
        body = convert((ROOT / src).read_text(encoding="utf-8"), src, repo, titles)
        if title != "Home":
            body = f"> 이 페이지는 [`{src}`](https://github.com/{repo}/blob/main/{src})에서 만들었다. 고칠 때는 그 파일을 고친다.\n\n{body}"
        (output / f"{title}.md").write_text(body, encoding="utf-8")
    menu = ["[시작](Home)"]
    for group, items in GROUPS.items():
        menu += ["", f"**{group}**", ""] + [f"- [{t.replace('-', ' ')}]({t})" for t in items.values()]
    (output / "_Sidebar.md").write_text("\n".join(menu) + "\n", encoding="utf-8")
    return sorted(titles.values())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="예: Codyssey-three-channel/A7-1-warehouse-safety")
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args()
    print(f"위키 페이지 {len(build(args.repo, args.output))}개를 만들었다: {args.output}")


if __name__ == "__main__":
    main()
