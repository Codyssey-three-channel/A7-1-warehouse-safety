"""학습용 생성 이미지의 지시문을 찍어 낸다.

평가용 묶음(docs/generation.md)과 달리 학습용은 전후 쌍이 필요 없다. 배경을 많이 바꿔
탐지 모델이 배경을 외우지 않게 하는 것이 목적이다. 배경마다 기준 사진 지시문(T01–T25) 하나와
배경에 상관없이 쓰는 편집 지시문(TE1–TE3) 셋을 쓴다. ref: D-08

모든 배경에 탐지 종류 넷(상자, 통, 대차, 팔레트)을 하나 이상 넣고, 정답을 달지 않을 헷갈리는
물건(쓰레기통, 소화기, 양동이 등)을 섞는다. 홀수 번호 배경(T01, T03, ...)에는 작업자 한두 명, 상자의
인쇄, 화면 구석의 시각 표시를 넣고 짝수 번호 배경에는 넣지 않는다. 생성된 사람은 실존 인물이 아니고,
네모를 치지 않으면 탐지 모델이 '사람은 상자가 아니다'를 배운다. 생성기의 표식·로고는 어느 쪽에도 넣지
않는다(D-08 결정 4번, 저장소 주인이 고름, 2026-12-21).

    uv run python tools/gen/train_prompts.py            # runs/gen-train/에 prompts.md, prompts.jsonl
    uv run python tools/gen/train_prompts.py --out <폴더>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

FIRST_SCENE_NUMBER = 10  # gen-01–gen-09는 묶음 1과 배치 2가 쓴다

# (장소, 카메라, 바닥, 테이프, 구역, 탐지할 물건, 헷갈리는 물건, 뒤쪽 배경, 조명)
ROWS: list[dict[str, str]] = [
    dict(
        site="a small parts warehouse",
        camera="high in a corner, about 4 meters above the floor, looking diagonally down at roughly 40 degrees",
        floor="smooth gray polished concrete with faint scuff marks",
        tape="solid yellow floor tape about 5 cm wide",
        zones="a straight walkway along the left side between two parallel tape lines, and a row of four rectangular parking boxes on the right",
        objects="two blue platform hand trucks (flat carts with a push handle), one parked in a box and one standing on the open floor; three blue 200-liter plastic drums; one empty wooden pallet; five closed brown cardboard boxes of different sizes, two of them stacked",
        distractors="a round gray metal trash can with a lid, and a red fire extinguisher on a small floor stand",
        background="a plain painted wall with a closed roller door",
        lighting="even overhead LED lighting, soft shadows",
    ),
    dict(
        site="a factory floor next to an assembly area",
        camera="on a ceiling beam about 6 meters above the floor, looking steeply down at roughly 60 degrees",
        floor="green epoxy coating with a slight gloss and a few worn patches",
        tape="solid white floor tape about 7 cm wide",
        zones="a wide walkway crossing the image horizontally in the middle, and two square storage zones below it",
        objects="one green platform hand truck loaded with two cardboard boxes; four black steel 200-liter drums standing together in a square zone; two wooden pallets stacked flat; three loose brown cardboard boxes on the floor",
        distractors="two orange traffic cones and a yellow plastic bucket",
        background="the edge of a machine with gray metal guards",
        lighting="bright cool fluorescent tube lighting",
    ),
    dict(
        site="a distribution center loading area",
        camera="on a side wall about 5 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="dusty light gray concrete with tire marks",
        tape="yellow and black striped hazard tape about 7 cm wide",
        zones="a long rectangular staging zone in the center and a narrow walkway along the bottom edge",
        objects="three wooden pallets, two of them loaded with stacked cardboard boxes; one gray platform hand truck; two white 200-liter plastic drums; four loose cardboard boxes",
        distractors="a folded step ladder leaning against the wall",
        background="two closed dock doors with rubber seals",
        lighting="daylight from open skylights mixed with LED lighting, some bright patches on the floor",
    ),
    dict(
        site="a cold storage room",
        camera="high in a corner, about 3.5 meters above the floor, looking diagonally down at roughly 35 degrees",
        floor="white epoxy floor with light frost streaks",
        tape="solid blue floor tape about 5 cm wide",
        zones="three rectangular zones side by side in a row",
        objects="two blue plastic pallets; six closed cardboard boxes stacked in two piles; one white platform hand truck; two blue 200-liter plastic drums",
        distractors="a gray plastic storage bin with a lid and a small white bucket",
        background="insulated white wall panels and a heavy cold room door",
        lighting="cold bluish LED lighting, low contrast",
    ),
    dict(
        site="a dim back-of-store stockroom",
        camera="low on a wall, about 2.5 meters above the floor, looking diagonally down at roughly 30 degrees, with strong wide-angle distortion",
        floor="dark gray sealed concrete",
        tape="solid yellow floor tape about 5 cm wide",
        zones="an L-shaped walkway and one square zone in the corner",
        objects="one orange platform hand truck; three red 200-liter plastic drums; one wooden pallet leaning on its side against the wall; seven cardboard boxes of mixed sizes, some open",
        distractors="a round black trash can and a mop bucket",
        background="a doorway to a corridor and a metal shelf with a few boxes",
        lighting="dim, with only a few ceiling lights on and deep shadows in the corners",
    ),
    dict(
        site="a chemical storage area of a plant",
        camera="on a pole about 4.5 meters high, looking diagonally down at roughly 50 degrees",
        floor="painted blue-gray concrete with small stains",
        tape="solid yellow floor tape about 10 cm wide",
        zones="a grid of six square drum spots in two rows, and a walkway beside it",
        objects="five 200-liter steel drums, two blue and three gray, each in its own square; one empty square; two wooden pallets; one blue platform hand truck; three cardboard boxes on a pallet",
        distractors="a spill kit box on wheels and a red fire extinguisher hanging on the wall",
        background="a concrete wall with pipes",
        lighting="even LED lighting with sharp short shadows",
    ),
    dict(
        site="a small e-commerce fulfillment warehouse",
        camera="high in a corner, about 5 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="smooth light gray concrete",
        tape="solid green floor tape about 5 cm wide",
        zones="a walkway running from the foreground to the back, and two large rectangles on its right",
        objects="many closed brown cardboard boxes of different sizes, about ten in total, some stacked three high on a wooden pallet and some loose on the floor; two gray platform hand trucks; one white 200-liter plastic drum; a second empty wooden pallet",
        distractors="a roll of plastic stretch film on the floor and a yellow cone",
        background="tall pallet racks holding closed cardboard boxes",
        lighting="even overhead LED lighting",
    ),
    dict(
        site="a workshop with a sodium-lit high ceiling",
        camera="high on a side wall, about 6 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="old gray concrete with oil stains",
        tape="solid white floor tape about 5 cm wide, partly worn",
        zones="a rectangular zone in the center and a walkway along the right edge",
        objects="one red platform hand truck carrying one drum; two more yellow 200-liter plastic drums on the floor; two wooden pallets stacked; four cardboard boxes",
        distractors="a tall gas cylinder cart and a blue plastic bucket",
        background="a brick wall with a workbench",
        lighting="orange sodium lamps, warm and strongly tinted",
    ),
    dict(
        site="a beverage warehouse",
        camera="on a ceiling corner about 4 meters above the floor, looking diagonally down at roughly 40 degrees",
        floor="smooth dark green epoxy",
        tape="solid yellow floor tape about 5 cm wide",
        zones="two parallel walkways and a square zone between them",
        objects="three blue plastic pallets, two loaded with cardboard cases of bottles; two green platform hand trucks side by side; two blue 200-liter drums; three loose cardboard boxes",
        distractors="a stack of empty plastic bottle crates and a gray trash can",
        background="a cooler wall with glass doors",
        lighting="cool LED panels and some reflections on the glossy floor",
    ),
    dict(
        site="an automotive parts storage hall",
        camera="high in a corner, about 5 meters above the floor, looking diagonally down at roughly 50 degrees, with slight fisheye distortion",
        floor="medium gray concrete with expansion joints",
        tape="solid red floor tape about 5 cm wide",
        zones="three rectangular bays in a row along the bottom and a walkway above them",
        objects="one black platform hand truck; three green 200-liter steel drums; one wooden pallet with two large cardboard boxes; four smaller cardboard boxes on the floor",
        distractors="a tire on the floor and a red fire extinguisher on a stand",
        background="long metal shelving with plastic parts bins",
        lighting="mixed LED lighting, one side brighter than the other",
    ),
    dict(
        site="a food distribution center",
        camera="on a side wall about 5 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="painted light blue-gray concrete",
        tape="solid white floor tape about 5 cm wide",
        zones="a walkway crossing the image diagonally and two rectangles on the far side",
        objects="four wooden pallets, three of them loaded with stacked cardboard boxes; one red platform hand truck; two white 200-liter plastic drums; two cardboard boxes on the floor",
        distractors="a pallet jack parked near the wall and a yellow mop bucket",
        background="tall pallet racks",
        lighting="daylight from high windows with long soft shadows",
    ),
    dict(
        site="a textile factory storeroom",
        camera="high in a corner, about 3.5 meters above the floor, looking diagonally down at roughly 35 degrees",
        floor="beige painted concrete",
        tape="solid yellow floor tape about 5 cm wide",
        zones="a single large rectangle in the center and a walkway along the left edge",
        objects="eight cardboard boxes stacked in three piles; one blue platform hand truck with two boxes on it; one wooden pallet; two blue 200-liter plastic drums",
        distractors="rolls of fabric lying on a table and a gray trash can",
        background="a plain wall with a window",
        lighting="warm white fluorescent lighting",
    ),
    dict(
        site="a recycling sorting hall",
        camera="on a ceiling beam about 6 meters above the floor, looking steeply down at roughly 65 degrees",
        floor="rough concrete with dust",
        tape="yellow and black striped hazard tape about 10 cm wide",
        zones="a wide walkway and four square zones along it",
        objects="two black 200-liter steel drums and two blue plastic drums; two wooden pallets; one gray platform hand truck; five flattened and closed cardboard boxes in a pile",
        distractors="a large wheeled plastic waste bin and two traffic cones",
        background="a metal wall with a sliding door",
        lighting="overcast daylight from skylights, flat and slightly gray",
    ),
    dict(
        site="a pharmacy logistics warehouse",
        camera="high in a corner, about 4 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="clean white epoxy floor",
        tape="solid blue floor tape about 5 cm wide",
        zones="a walkway along the right edge and a grid of four rectangles",
        objects="six small closed cardboard boxes; two white plastic pallets, one with four boxes on it; two gray platform hand trucks; one white 200-liter plastic drum",
        distractors="a blue plastic storage bin and a small step stool",
        background="white shelving with closed cabinets",
        lighting="bright even LED lighting with almost no shadows",
    ),
    dict(
        site="an old warehouse",
        camera="low on a pillar, about 2.5 meters above the floor, looking diagonally down at roughly 25 degrees",
        floor="worn dark concrete with patches",
        tape="solid yellow floor tape about 5 cm wide, faded and partly peeled",
        zones="a walkway running from the foreground to the back and one rectangle on its left",
        objects="two wooden pallets; one rusty orange platform hand truck; three black 200-liter steel drums; four cardboard boxes, one of them crushed",
        distractors="a metal bucket and a broom leaning on a pillar",
        background="brick pillars and a dark wooden door",
        lighting="dim, a single bright lamp creating a pool of light in the center",
    ),
    dict(
        site="an electronics assembly plant storage zone",
        camera="on a ceiling beam about 5 meters above the floor, looking diagonally down at roughly 55 degrees",
        floor="gray anti-static vinyl floor",
        tape="solid yellow floor tape about 5 cm wide",
        zones="three rectangles in an L shape and a walkway",
        objects="one blue platform hand truck stacked with cardboard boxes; four closed cardboard boxes on the floor; one blue plastic pallet; two white 200-liter plastic drums",
        distractors="a gray metal cabinet on wheels and a yellow bucket",
        background="a glass partition wall",
        lighting="cool LED panels",
    ),
    dict(
        site="a hardware store back warehouse",
        camera="high in a corner, about 4 meters above the floor, looking diagonally down at roughly 40 degrees",
        floor="smooth gray concrete",
        tape="solid white floor tape about 5 cm wide",
        zones="a wide walkway and two square zones in the foreground",
        objects="two green platform hand trucks; three red 200-liter plastic drums; two wooden pallets, one loaded with paint cans in boxes; five cardboard boxes",
        distractors="a coil of hose on the floor and a red fire extinguisher on a stand",
        background="pallet racks with boxed goods",
        lighting="even LED lighting",
    ),
    dict(
        site="a laboratory supply storeroom",
        camera="on a side wall about 3 meters above the floor, looking diagonally down at roughly 40 degrees",
        floor="light gray speckled epoxy",
        tape="solid red floor tape about 5 cm wide",
        zones="one rectangle along the back wall and a walkway in front",
        objects="two blue 200-liter plastic drums and one yellow drum; one gray platform hand truck; one blue plastic pallet; six cardboard boxes, three on the pallet",
        distractors="a gray trash can with a pedal and a white bucket",
        background="metal cabinets with glass doors",
        lighting="bright cool lighting",
    ),
    dict(
        site="a furniture warehouse",
        camera="high in a corner, about 6 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="medium gray polished concrete with reflections",
        tape="solid yellow floor tape about 7 cm wide",
        zones="a walkway along the bottom and two large rectangles above it",
        objects="three large flat cardboard boxes leaning in a stack; two wooden pallets loaded with boxes; one blue platform hand truck with a large box on it; two white 200-liter drums",
        distractors="a wrapped sofa on the floor and an orange cone",
        background="tall racks with large boxes",
        lighting="warm LED lighting",
    ),
    dict(
        site="a small brewery storage area",
        camera="on a ceiling corner about 4 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="red-brown painted concrete with a drain channel",
        tape="solid yellow floor tape about 5 cm wide",
        zones="a walkway and three square spots in a row",
        objects="three steel 200-liter drums, two silver and one black; two wooden pallets; one black platform hand truck; four cardboard boxes of bottles",
        distractors="a stainless steel keg and a red bucket",
        background="large stainless steel tanks",
        lighting="mixed warm and cool lighting",
    ),
    dict(
        site="a print shop paper store",
        camera="high in a corner, about 3.5 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="light gray concrete",
        tape="yellow and black striped hazard tape about 5 cm wide",
        zones="one large rectangle and a walkway curving around it",
        objects="three wooden pallets loaded with wrapped paper reams in cardboard boxes; one gray platform hand truck; two blue 200-liter drums; three loose cardboard boxes",
        distractors="a gray waste bin and a roll cart with paper rolls",
        background="a plain wall with a fire door",
        lighting="even fluorescent lighting",
    ),
    dict(
        site="a shipping container yard warehouse",
        camera="on a side wall about 6 meters above the floor, looking diagonally down at roughly 50 degrees",
        floor="dark asphalt-like concrete with puddle stains",
        tape="solid white floor tape about 10 cm wide",
        zones="two wide parking lanes and a walkway",
        objects="four wooden pallets in two stacks; two orange platform hand trucks; three blue 200-liter plastic drums; four cardboard boxes",
        distractors="a yellow traffic barrier and a tire",
        background="an open rolling door showing gray daylight outside",
        lighting="cloudy daylight from the open door, darker inside",
    ),
    dict(
        site="a cosmetics warehouse",
        camera="high in a corner, about 4 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="white glossy epoxy with reflections",
        tape="solid green floor tape about 5 cm wide",
        zones="three rectangles in a row and a walkway behind them",
        objects="nine small cardboard boxes on a white plastic pallet and on the floor; one white platform hand truck; two white 200-liter plastic drums; one empty wooden pallet",
        distractors="a pink plastic bin and a fire extinguisher on a stand",
        background="white racks with boxes",
        lighting="very bright even LED lighting",
    ),
    dict(
        site="a metal fabrication shop",
        camera="on a ceiling beam about 6 meters above the floor, looking diagonally down at roughly 50 degrees",
        floor="steel-gray concrete with grinding marks",
        tape="solid yellow floor tape about 7 cm wide",
        zones="a walkway along the left edge and two rectangles",
        objects="two black 200-liter steel drums and one blue drum; two wooden pallets with metal parts in cardboard boxes; one red platform hand truck; two cardboard boxes",
        distractors="a welding cart and a metal scrap bin",
        background="a large machine and a gray wall",
        lighting="harsh overhead lighting with strong shadows",
    ),
    dict(
        site="a toy distribution warehouse at night",
        camera="high in a corner, about 5 meters above the floor, looking diagonally down at roughly 45 degrees",
        floor="smooth gray concrete",
        tape="solid yellow floor tape about 5 cm wide",
        zones="a walkway along the right side and a row of three rectangles",
        objects="eight colorful printed cardboard boxes, some stacked; two wooden pallets; one blue platform hand truck; two red 200-liter plastic drums",
        distractors="a gray trash can and a yellow cone",
        background="pallet racks fading into darkness",
        lighting="night shift lighting, only every other ceiling light on, uneven brightness",
    ),
]

BASE = """A photorealistic still frame from a fixed CCTV camera inside {site}. The camera is mounted {camera}. Wide-angle lens. 16:9 aspect ratio.

Floor: {floor}. The floor fills most of the frame.

Floor zones are marked with {tape}: {zones}. The zones are fully visible.

Objects on the floor, all clearly visible and not cut off by the image edge: {objects}.

Also in the scene: {distractors}.

Background: {background}.

Lighting: {lighting}.

{people_text}

Natural colors, slight CCTV softness, mild sensor noise."""

WITH_PEOPLE = (
    "One or two warehouse workers in plain work clothes and safety vests are standing or walking on the open floor, "
    "fully inside the frame, not hiding most of the objects. The cardboard boxes carry ordinary printed markings "
    "such as arrows, barcodes and small unreadable shipping labels, with no real brand names. A small CCTV date and "
    "time overlay in white text sits in the top-left corner. No forklifts, no vehicles. No watermark, no logos."
)
WITHOUT_PEOPLE = (
    "No people, no forklifts, no vehicles. No text, no readable labels, no timestamp overlay, no watermark, no logos."
)

KEEP = (
    "Keep the same camera position and angle, the same framing and resolution, the same floor, "
    "the same tape lines and the same background."
)

EDITS: dict[str, str] = {
    "TE1": (
        "Edit this image. Add three more closed brown cardboard boxes of different sizes on the open floor, "
        "two of them stacked on each other, and add one more drum of the same kind as an existing drum, "
        "standing apart from the other objects. Give every added object a soft shadow that matches the lighting. "
        + KEEP
    ),
    "TE2": (
        "Edit this image. Remove one platform hand truck and two of the cardboard boxes. In the empty spot where "
        "the hand truck stood, put a round gray metal trash can with a lid. Move one pallet to a different place "
        "on the open floor. Give every changed object a matching soft shadow. " + KEEP
    ),
    "TE3": (
        "Edit this image. Gather the objects closer together into a cluttered group near the center: push a "
        "platform hand truck right next to the drums, put two cardboard boxes on a pallet, and place one drum "
        "partly in front of another so that it hides part of it. Also make the whole scene noticeably dimmer and "
        "warmer. " + KEEP
    ),
}


def build() -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for i, row in enumerate(ROWS, start=1):
        scene = f"gen-{FIRST_SCENE_NUMBER + i - 1:02d}"
        people_text = WITH_PEOPLE if i % 2 == 1 else WITHOUT_PEOPLE
        text = BASE.format(**row, people_text=people_text)
        items.append({"scene": scene, "file": "before", "prompt_id": f"T{i:02d}", "text": text})
        for code, text in EDITS.items():
            items.append({"scene": scene, "file": f"after-{code.lower()}", "prompt_id": code, "text": text})
    return items


def to_markdown(items: list[dict[str, str]]) -> str:
    lines = [
        "# 학습용 생성 지시문",
        "",
        "`tools/gen/train_prompts.py`가 찍어 낸 것이다. 고치려면 스크립트를 고치고 다시 찍는다.",
        "장면 폴더 이름은 `<scene>-<서비스>`다(예: `gen-10-ais`). 파일 이름은 `<file>.<받은 확장자>`다.",
        "",
    ]
    for it in items:
        lines += [f"## {it['scene']} · {it['file']} · {it['prompt_id']}", "", "```text", it["text"], "```", ""]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("runs/gen-train"))
    args = ap.parse_args()
    items = build()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "prompts.md").write_bytes(to_markdown(items).encode("utf-8"))
    with (args.out / "prompts.jsonl").open("wb") as f:
        for it in items:
            f.write((json.dumps(it, ensure_ascii=False) + "\n").encode("utf-8"))
    print(f"{len(ROWS)}개 배경, 지시문 {len(items)}개 -> {args.out}")


if __name__ == "__main__":
    main()
