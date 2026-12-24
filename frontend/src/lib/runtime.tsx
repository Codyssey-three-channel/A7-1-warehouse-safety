// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/lib/runtime.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';

export interface RuntimeMode {
  mode: 'demo' | 'production';
  demo_features_enabled: boolean;
  detector_backend: string;
  segmenter_backend: string;
  llm_backend: string;
  storage_backend: string;
  is_mock_ai: boolean;
  loaded: boolean;
}

// Fail-closed 기본값: 로드 전/오류 시 데모 UI/비밀번호 힌트를 절대 노출하지 않음
const DEFAULT_RUNTIME: RuntimeMode = {
  mode: 'production',
  demo_features_enabled: false,
  detector_backend: 'unknown',
  segmenter_backend: 'unknown',
  llm_backend: 'unknown',
  storage_backend: 'unknown',
  is_mock_ai: false,
  loaded: false,
};

const RuntimeContext = createContext<RuntimeMode>(DEFAULT_RUNTIME);

export function RuntimeProvider({ children }: { children: ReactNode }) {
  const [runtime, setRuntime] = useState<RuntimeMode>(DEFAULT_RUNTIME);

  useEffect(() => {
    let active = true;
    fetch('/api/v1/system/mode')
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!active || !data) return;
        setRuntime({
          mode: data.mode === 'demo' ? 'demo' : 'production',
          demo_features_enabled: Boolean(data.demo_features_enabled),
          detector_backend: String(data.detector_backend || 'unknown'),
          segmenter_backend: String(data.segmenter_backend || 'unknown'),
          llm_backend: String(data.llm_backend || 'unknown'),
          storage_backend: String(data.storage_backend || 'unknown'),
          is_mock_ai: Boolean(data.is_mock_ai),
          loaded: true,
        });
      })
      .catch(() => {
        if (active) setRuntime((prev) => ({ ...prev, loaded: true }));
      });
    return () => {
      active = false;
    };
  }, []);

  return <RuntimeContext.Provider value={runtime}>{children}</RuntimeContext.Provider>;
}

export function useRuntime(): RuntimeMode {
  return useContext(RuntimeContext);
}
