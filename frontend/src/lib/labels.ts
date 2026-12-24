// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
export const OBJECT_CLASSES: [string, string][] = [
  ['cardboard_box', '종이 상자'],
  ['wood_crate', '나무 상자'],
  ['fire_extinguisher', '소화기'],
  ['jerrycan', '약품통'],
  ['hand_cart', '대차'],
  ['person', '사람'],
];
export const className = (c: string) => OBJECT_CLASSES.find(([k]) => k === c)?.[1] || c;

export const RULE_TYPES: Record<string, string> = {
  KEEP_IN: '물건이 있어야 하는 자리',
  KEEP_OUT: '비워 둘 자리',
  ABSENCE_WATCH: '수량 확인',
};

export const PLANNED: Record<string, string> = { IN_USE: '사용 중', UNDER_REPAIR: '고장 수리 중' };

export const DAYS = ['월', '화', '수', '목', '금', '토', '일'];
export const ROLES = { PRIMARY: '주 담당자', BACKUP: '부 담당자', CC: '참조' } as const;
