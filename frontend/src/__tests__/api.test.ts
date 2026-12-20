import { describe, expect, it, vi } from 'vitest';
import { apiFetch, clearSession, formatKST, getSavedUser, getToken, saveSession } from '../lib/api';

describe('T-FE-01 API & Session helpers', () => {
  it('saves and clears JWT session in localStorage', () => {
    saveSession('tok-123', {
      id: 'u1',
      email: 'safety@local',
      name: '박안전',
      site_id: 's1',
      roles: ['SAFETY_OFFICER'],
    });
    expect(getToken()).toBe('tok-123');
    expect(getSavedUser()?.email).toBe('safety@local');
    clearSession();
    expect(getToken()).toBeNull();
    expect(getSavedUser()).toBeNull();
  });

  it('formats UTC timestamp into KST string', () => {
    const out = formatKST('2026-12-20T00:00:00Z');
    expect(out).toContain('09:00');
    expect(formatKST(null)).toBe('-');
  });

  it('throws server detail message on non-OK response', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        json: async () => ({ detail: '권한이 없습니다.' }),
      }),
    );
    await expect(apiFetch('/audit-logs')).rejects.toThrow('권한이 없습니다.');
    vi.unstubAllGlobals();
  });
});
