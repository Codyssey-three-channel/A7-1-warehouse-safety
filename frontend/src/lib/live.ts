// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { useEffect, useRef } from 'react';

const SITE_UPDATE = 'site-update';
const SETTLE_MS = 700; // 서버는 저장을 마치기 직전에 알린다. 조금 기다렸다가 다시 읽는다

export type SiteUpdate = { type: string; data?: any };

/** 실시간 연결(Layout)이 받은 소식을 지금 열린 화면에 전한다. */
export function announce(update: SiteUpdate): void {
  window.dispatchEvent(new CustomEvent(SITE_UPDATE, { detail: update }));
}

/** 관계있는 소식이 오면 화면을 다시 읽는다. 잇달아 오면 한 번으로 묶는다. */
export function useLiveReload(reload: () => void, concerns: (update: SiteUpdate) => boolean): void {
  const latest = useRef({ reload, concerns });
  latest.current = { reload, concerns };
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const onUpdate = (ev: Event) => {
      if (timer || !latest.current.concerns((ev as CustomEvent<SiteUpdate>).detail)) return;
      timer = setTimeout(() => {
        timer = undefined;
        latest.current.reload();
      }, SETTLE_MS);
    };
    window.addEventListener(SITE_UPDATE, onUpdate);
    return () => {
      clearTimeout(timer);
      window.removeEventListener(SITE_UPDATE, onUpdate);
    };
  }, []);
}
