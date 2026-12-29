export const extinguisherModels = ['YOLO26s', 'RF-DETR'] as const;
type Model = (typeof extinguisherModels)[number];

type Detection = {
  box: [number, number, number, number];
  confidence: number;
  falsePositiveSuspected?: boolean;
};

type Comparison = {
  image: string;
  example?: boolean;
  extinguisherAbsent?: boolean;
  models: Record<Model, Detection[]>;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isRatio(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1;
}

function isDetection(value: unknown): value is Detection {
  if (!isRecord(value) || !isRatio(value.confidence)) return false;
  const { box, falsePositiveSuspected } = value;
  return Array.isArray(box) && box.length === 4 && box.every(isRatio)
    && box[0] < box[2] && box[1] < box[3]
    && (falsePositiveSuspected === undefined || typeof falsePositiveSuspected === 'boolean');
}

// 제안 API: POST /extinguishers/compare, multipart image 한 장을 두 모델에 입력한다.
// 응답은 아래 비교 JSON과 동일하며 운영 점검이나 알림을 생성하지 않는다.
// 공통 image는 PNG/JPEG/WebP base64 data URL.
// models에는 두 모델의 소화기 후보만 담는다. 빈 배열은 후보 없음. box는
// 원본 이미지 기준 [xmin, ymin, xmax, ymax] 정규화 좌표, confidence는 0~1.
// 조절 범위 전체를 지원하도록 후보를 UI 임계값으로 미리 자르지 않는다.
// extinguisherAbsent=true는 검토자가 사진 전체에 소화기가 없음을 확인한 경우.
// falsePositiveSuspected는 박스별 검토 결과이며 생략하면 미검토. 예시에는 example=true.
export function parseExtinguisherComparison(source: string): Comparison {
  const value: unknown = JSON.parse(source);
  if (!isRecord(value) || typeof value.image !== 'string'
    || !/^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(value.image)
    || (value.example !== undefined && typeof value.example !== 'boolean')
    || (value.extinguisherAbsent !== undefined && typeof value.extinguisherAbsent !== 'boolean')
    || !isRecord(value.models)) {
    throw new Error('Invalid comparison');
  }
  const { YOLO26s, 'RF-DETR': rfDetr } = value.models;
  if (!Array.isArray(YOLO26s) || !YOLO26s.every(isDetection)
    || !Array.isArray(rfDetr) || !rfDetr.every(isDetection)) {
    throw new Error('Invalid detections');
  }
  return {
    image: value.image,
    example: value.example,
    extinguisherAbsent: value.extinguisherAbsent,
    models: { YOLO26s, 'RF-DETR': rfDetr },
  };
}
