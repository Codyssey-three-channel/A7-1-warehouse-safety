import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { announce, useLiveReload } from '../lib/live';

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe('실시간 갱신', () => {
  it('관계있는 소식만, 잇달아 오면 한 번만 다시 읽는다', () => {
    const reload = vi.fn();
    function Page() {
      useLiveReload(reload, (u) => u.data?.camera_id === 'c1');
      return null;
    }
    const { unmount } = render(<Page />);
    const send = (camera_id: string) => act(() => { announce({ type: 'inspection.completed', data: { camera_id } }); vi.advanceTimersByTime(100); });
    send('c2');
    act(() => void vi.advanceTimersByTime(1000));
    expect(reload).toHaveBeenCalledTimes(0);
    send('c1');
    send('c1');
    act(() => void vi.advanceTimersByTime(1000));
    expect(reload).toHaveBeenCalledTimes(1);
    unmount();
    send('c1');
    act(() => void vi.advanceTimersByTime(1000));
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
