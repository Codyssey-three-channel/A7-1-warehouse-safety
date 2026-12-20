"""판정 부품의 임계값을 한곳에 모은다. 값마다 어디서 온 값인지 적는다. ref: D-08, D-09

'시제품'은 이전 시제품에서 조정된 값(eval/params.json의 aligned)이나 코드에 있던 값을 그대로 옮긴 것이다.
'초기값'은 이 부품을 만들면서 합성 장면(조정용 시드)만 보고 정한 값이고 진짜 사진으로 확인한 적이 없다.
길이와 화소 수는 모두 계산 너비(work_width)로 줄인 사진에서의 화소다.
"""
from __future__ import annotations

from dataclasses import dataclass

# 큰 사진은 이 너비로 줄여 계산한다. 거름망과 판정 자리가 같은 값을 쓴다. 시제품
WORK_WIDTH = 640


@dataclass(frozen=True)
class AlignedParams:
    """정렬·조명 보정 거름망. ref: D-08의 결정 2번"""

    work_width: int = WORK_WIDTH
    # 특징별로 '달라졌다'고 보는 크기. 기준 사진들의 정상 범위를 벗어난 만큼에 건다. 시제품(조정값)
    texture: float = 0.5  # 로그 밝기에서 주변 평균을 뺀 무늬
    edge: float = 0.06  # 좁은 범위의 밝기 차이
    chroma: float = 0.03  # 색의 비율
    light: float = 0.9  # 그림자나 햇빛으로 보기 어려운 큰 밝기 변화
    # 구역 넓이에서 달라진 화소가 이 비율 이상이면 구역이 달라진 것이다. 시제품(조정값)
    area: float = 0.005
    # 정렬. 모두 시제품의 코드에 있던 값
    orb_features: int = 1500
    min_matches: int = 12  # 특징점 짝과 그중 변환에 들어맞는 짝의 최소 수
    ransac_threshold: float = 2.0  # 화소
    ecc_iterations: int = 40
    max_linear: float = 0.06  # 회전·확대가 이보다 크면 흔들림이 아니라 잘못 맞춘 것으로 본다
    max_shift: float = 0.12  # 이동이 사진 너비의 이 비율보다 크면 위와 같다
    min_gain: float = 0.002  # 맞춘 결과가 이만큼 더 비슷해야 맞춘 것을 쓴다
    # 맞춘 뒤에도 기준 사진과 윤곽이 이만큼 닮지 않으면 '화면 어긋남'이다(밝기 기울기의 상관). 초기값
    # 조정용 합성 장면에서 맞추지 못한 사진은 0.26 이하, 큰 물건이나 밝은 조명이 있는 사진은 0.60 이상이었다
    min_similarity: float = 0.4
    # 맞추느라 사진을 너비의 이 비율보다 많이 옮겼으면(네 귀퉁이 기준) 흔들림이 아니라 카메라가 움직인 것으로 보고
    # '화면 어긋남'이다. 이동과 회전만으로 맞추므로 크게 움직인 사진은 맞춘 뒤에도 가장자리가 어긋난다. 초기값
    # 조정용 합성 장면에서 0.03까지는 헛변화가 없었고 0.034부터 가장자리 구역에 헛변화가 나왔다
    max_move: float = 0.03
    # 맞춘 뒤 구역의 이 비율 이상이 사진 안에 남아 있어야 비교한다. 초기값
    min_zone_valid: float = 0.9
    # 밝기의 중앙값이 이보다 낮으면 '어두움'이다(0–255). 초기값
    dark_level: float = 25.0


@dataclass(frozen=True)
class FloorParams:
    """아래 경계로 바닥 위치를 가르는 판정 자리. ref: D-08의 결정 3·6번, D-09의 결정 1·2·3번"""

    work_width: int = WORK_WIDTH
    # 구역과 겹친 넓이가 구역의 이 비율 이상인 덩어리만 본다. 거름망의 area와 같게 둔 초기값
    # (물건 윤곽 곁의 부스러기 몇 화소가 '안에 있다'는 답을 만들지 않게 한다)
    min_blob_ratio: float = 0.005
    # 구역 선에서 이 거리 안의 화소는 안도 밖도 아닌 '선 위'로 센다. D-09 결정 3번의 마진
    # (판정이 구분할 수 있는 최소 거리). 거름망의 다듬기(7화소 닫기)의 절반쯤으로 둔 초기값
    margin_px: float = 2.5
    # 아래 경계의 기울기(세로/가로)가 이보다 가파른 열은 바닥에 닿은 곳이 아니라 물건의 옆 윤곽으로 보고 뺀다. 초기값
    max_slope: float = 1.5
    slope_window: int = 2  # 기울기를 재는 열의 반 폭. 초기값
    # 안(또는 밖)이라고 말하려면 그쪽의 접지 화소가 이 수 이상이고 접지 화소의 이 비율 이상이어야 한다. 초기값
    # D-09 결정 2번('조금이라도 들어오면')에 맞춰 낮게 두되 잡음 몇 화소에는 걸리지 않게 했다
    min_contact_px: int = 4
    min_inside_ratio: float = 0.15
    min_outside_ratio: float = 0.15  # 지정석의 '선 걸침'
    # 사진 아래 가장자리에 닿은 열이 아래 경계의 이 비율 이상이면 잘린 덩어리다. 초기값
    min_cut_ratio: float = 0.1
    # 구역 밖에 선 물건이 구역의 이 비율보다 많이 가리면 '정상' 대신 '볼 수 없음(가려짐)'이다. 초기값
    max_occluded_ratio: float = 0.5


@dataclass(frozen=True)
class ScreenParams:
    """화면 기준 판정(비교용). ref: D-09의 버린 안"""

    work_width: int = WORK_WIDTH
    # 구역에 걸친 덩어리의 이 비율 이상이 구역 밖에 있으면 '선 걸침'이다. 초기값
    spill_ratio: float = 0.2
