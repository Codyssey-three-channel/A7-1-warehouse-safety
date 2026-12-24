// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { useEffect, useRef, useState } from 'react';
import { CameraOff } from 'lucide-react';

export type DemoCamera = { key: string; name: string; video: string; until_sec: number };
export type DemoScenario = { camera: string; video: string; start_sec: number; at_sec: number };
export type DemoPlay = DemoScenario & { code: string };

/** 카메라 한 대. 평소 구간을 되풀이하다가, 시나리오를 받으면 사건 직전부터 틀고 판정할 장면에서 멈춘다. */
function CameraTile({ camera, play, lost, onReached }: { camera: DemoCamera; play?: DemoPlay; lost: boolean; onReached: () => void }) {
  const ref = useRef<HTMLVideoElement>(null);
  const reached = useRef(false);
  const [state, setState] = useState<'playing' | 'held' | 'missing'>('playing');
  const src = `/api/v1/demo/videos/${(play ?? camera).video}`;

  function reach(next: 'held' | 'missing') {
    setState(next);
    if (!play || reached.current) return;
    reached.current = true;
    onReached();
  }

  useEffect(() => {
    if (!play) return;
    // 자동 재생이 막히거나 느린 곳에서도 시연이 멈추지 않게 한다
    const timer = setTimeout(() => reach('held'), (play.at_sec - play.start_sec) * 2000);
    return () => clearTimeout(timer);
  }, []);

  function onTimeUpdate() {
    const v = ref.current;
    if (!v) return;
    if (!play && v.currentTime >= camera.until_sec) v.currentTime = 0;
    if (play && v.currentTime >= play.at_sec) {
      v.pause();
      reach('held');
    }
  }

  return (
    <figure className="relative overflow-hidden rounded-lg bg-slate-900">
      {lost ? (
        <div className="flex aspect-video flex-col items-center justify-center gap-1 text-xs text-slate-300">
          <CameraOff className="h-6 w-6" /> 신호 없음
        </div>
      ) : state === 'missing' ? (
        <div className="flex aspect-video items-center justify-center text-xs text-slate-300">영상을 틀 수 없습니다</div>
      ) : (
        <video
          ref={ref}
          src={src}
          aria-label={`${camera.name} 영상`}
          className="aspect-video w-full"
          muted
          autoPlay
          playsInline
          onLoadedMetadata={() => { if (play && ref.current) ref.current.currentTime = play.start_sec; }}
          onTimeUpdate={onTimeUpdate}
          onError={() => reach('missing')}
        />
      )}
      <figcaption className="flex items-center justify-between gap-2 px-2 py-1.5 text-xs text-white">
        <span className="font-semibold">{camera.name}</span>
        {play && !lost && state === 'playing' && (
          <button type="button" className="underline" onClick={() => { if (ref.current) ref.current.currentTime = play.at_sec; }}>
            바로 판정 장면으로
          </button>
        )}
        {play && !lost && state === 'held' && <span className="text-amber-300">판정한 장면</span>}
      </figcaption>
    </figure>
  );
}

export function DemoCameras({ cameras, plays, lost, onReached }: {
  cameras: DemoCamera[];
  plays: Record<string, DemoPlay & { id: number }>;
  lost: string | null;
  onReached: (code: string) => void;
}) {
  return (
    <div className="mb-3">
      <div className="grid gap-2 sm:grid-cols-3">
        {cameras.map((c) => (
          <CameraTile key={`${c.key}-${plays[c.key]?.id ?? 0}`} camera={c} play={plays[c.key]} lost={lost === c.key} onReached={() => onReached(plays[c.key].code)} />
        ))}
      </div>
      <p className="mt-1 text-xs text-slate-500">3D로 만든 영상입니다. 물건의 위치는 영상의 정답을 쓰며, 모델의 정확도를 보여 주는 것이 아닙니다.</p>
    </div>
  );
}
